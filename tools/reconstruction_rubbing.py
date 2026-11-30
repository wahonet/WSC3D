"""把馆藏拓片配准贴合到复原工程中的扫描石面（数字拓片投影）。

思路来自李安敦（Anthony Barbieri-Low）的武氏祠计算机复原：他把普林斯顿藏拓片缩放后
贴到按发表尺寸建的理想墙面上。这里改用本馆 2010 年拓片和真实扫描网格：

1. 读取工程 inputs/<石号>/gallery.gltf 原网格；画像面为模型 +Z 面（gallery 约定）。
2. 在 XY 平面栅格化 +Z 面高度，减去大尺度包络，得到浮雕高差图（减地部分为低、物象为高）。
3. 拓片取反色（墨色＝凸起），以外框初始化，ECC 单应配准到浮雕高差图。
4. 用求得的单应把拓片重采样到石面 XY 外框，输出贴图；前端按顶点 XY 生成第二套 UV。

只读原网格和原拓片，不改动任何源文件。配准分数低于阈值的石件不发布贴图。

用法：python tools/reconstruction_rubbing.py <复原工程目录> [石号 ...]
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STONES = ROOT / 'resources/stones'
GRID = 640          # 高差图长边像素
OUT_LONG = 2048     # 输出贴图长边像素
MIN_NCC = 0.08      # 带通互相关下限（自动初筛）
# 人工核查通过的石件：诊断叠加图中物象轮廓、栏界与裂缝重合。其余石件扫描几何细节不足
# （高差图近乎平坦或有扫描条纹）或存在方向歧义，暂不发布贴图，待控制点人工配准。
REVIEWED = {'武009', '武010', '武011', '武015', '武017', '武018', '武020', '武028',
            '武032', '武035', '武036', '武037', '武041', '武049'}


def read_accessor(g: dict, buffers: list[bytes], index: int) -> np.ndarray:
    a = g['accessors'][index]; v = g['bufferViews'][a['bufferView']]
    dt = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}[a['componentType']]
    n = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}[a['type']]
    item = np.dtype(dt).itemsize
    return np.ndarray((a['count'], n), dtype=dt, buffer=buffers[v['buffer']],
                      offset=v.get('byteOffset', 0) + a.get('byteOffset', 0),
                      strides=(v.get('byteStride', item * n), item)).copy()


def load_mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    g = json.loads(path.read_text('utf-8'))
    assert all(not any(k in n for k in ('translation', 'rotation', 'scale', 'matrix')) for n in g['nodes']), '节点含变换'
    buffers = [base64.b64decode(b['uri'].split(',', 1)[1]) if b.get('uri', '').startswith('data:')
               else (path.parent / b['uri']).read_bytes() for b in g['buffers']]
    verts, faces, base = [], [], 0
    for m in g['meshes']:
        for p in m['primitives']:
            v = read_accessor(g, buffers, p['attributes']['POSITION']).astype(np.float64)
            f = read_accessor(g, buffers, p['indices']).reshape(-1, 3) if 'indices' in p else np.arange(len(v)).reshape(-1, 3)
            verts.append(v); faces.append(f.astype(np.int64) + base); base += len(v)
    return np.concatenate(verts), np.concatenate(faces)


def relief_map(v: np.ndarray, f: np.ndarray, bbox: tuple[float, float, float, float]):
    """+Z 面高度栅格（按三角形重心与顶点取最大值），返回高差图与有效掩膜。"""
    x0, y0, x1, y1 = bbox
    w, h = (GRID, max(8, round(GRID * (y1 - y0) / (x1 - x0)))) if x1 - x0 >= y1 - y0 else (max(8, round(GRID * (x1 - x0) / (y1 - y0))), GRID)
    tri = v[f]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    front = n[:, 2] > 0.35 * np.linalg.norm(n, axis=1)          # 朝 +Z 的面
    pts = np.concatenate([tri[front].reshape(-1, 3), tri[front].mean(axis=1)])
    px = np.clip(((pts[:, 0] - x0) / (x1 - x0) * (w - 1)).round().astype(int), 0, w - 1)
    py = np.clip(((y1 - pts[:, 1]) / (y1 - y0) * (h - 1)).round().astype(int), 0, h - 1)
    height = np.full((h, w), -np.inf)
    np.maximum.at(height, (py, px), pts[:, 2])
    mask = np.isfinite(height).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    filled = np.where(np.isfinite(height), height, np.nan)
    # 空洞用邻域填补
    for _ in range(6):
        nan = np.isnan(filled)
        if not nan.any(): break
        pad = np.where(nan, 0, filled); cnt = (~nan).astype(float)
        s = cv2.blur(pad, (3, 3)); c = cv2.blur(cnt, (3, 3))
        filled = np.where(nan & (c > 0), s / np.maximum(c, 1e-9), filled)
    valid = (~np.isnan(filled) & (mask > 0)).astype(np.float64)
    filled = np.nan_to_num(filled, nan=0.0) * valid
    # 大尺度包络（石面翘曲、倾斜）不属于刻纹；归一化卷积避免边缘被背景拉低
    sigma = max(w, h) / 25
    env = cv2.GaussianBlur(filled, (0, 0), sigma) / np.maximum(cv2.GaussianBlur(valid, (0, 0), sigma), 1e-6)
    rel = (filled - env) * valid
    # 石缘一圈受包络与崩缺影响，不参与配准
    mask = cv2.erode((valid > 0).astype(np.uint8), np.ones((9, 9), np.uint8))
    return rel.astype(np.float32), mask, (w, h)


def normalize(img: np.ndarray, mask: np.ndarray | None = None) -> np.ndarray:
    sel = img[mask > 0] if mask is not None else img.ravel()
    lo, hi = np.percentile(sel, [2, 98])
    out = np.clip((img - lo) / max(hi - lo, 1e-9), 0, 1).astype(np.float32)
    if mask is not None: out[mask == 0] = 0
    return out


def rubbing_path(stone: str) -> Path | None:
    dirs = list(STONES.glob(f'*__{stone}'))
    if not dirs: return None
    media = json.loads((dirs[0] / 'metadata/media.json').read_text('utf-8'))
    rubs = [i for i in media['items'] if i['kind'] == 'rubbing']
    rubs.sort(key=lambda i: ('2010年拓片' not in i['label'], '残' in i['label'], '背面' in i['label'], -i['preview_size'][0] * i['preview_size'][1]))
    for item in rubs:
        p = dirs[0] / 'images/previews' / Path(item['file']).name
        if p.exists(): return p
    return None


def ink_bbox(gray: np.ndarray) -> tuple[int, int, int, int]:
    """拓片墨拓区域外框（去掉纸边）。"""
    blur = cv2.GaussianBlur(gray, (0, 0), max(gray.shape) / 150)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(th)
    if n < 2: return 0, 0, gray.shape[1], gray.shape[0]
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, w, h = stats[i, :4]
    return int(x), int(y), int(w), int(h)


def _bandpass(img):
    return cv2.GaussianBlur(img, (0, 0), 3) - cv2.GaussianBlur(img, (0, 0), 14)


def peak_check(target, warped, mask) -> tuple[float, float]:
    """带通互相关及其位移尖锐度：真对准时，平移约 1% 后相关应明显下降。"""
    a, b = _bandpass(target), _bandpass(warped)
    m = (mask > 0) & (warped > 0.02)
    def ncc(bb):
        x, y = a[m], bb[m]
        x = x - x.mean(); y = y - y.mean()
        return float((x * y).sum() / max(np.sqrt((x * x).sum() * (y * y).sum()), 1e-9))
    base = ncc(b)
    d = max(3, round(max(a.shape) * .01))
    shifted = [ncc(np.roll(b, s, axis=ax)) for ax in (0, 1) for s in (d, -d)]
    return base, (base - float(np.mean(shifted))) / max(abs(base), 1e-9)


def _ecc(target, tpl, warp, motion, blur, iters=150):
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, iters, 1e-5)
    W = warp[:2].copy() if motion == cv2.MOTION_AFFINE else warp.copy()
    score, W = cv2.findTransformECC(target, tpl, W, motion, crit, None, blur)
    return float(score), (np.vstack([W, [0, 0, 1]]) if motion == cv2.MOTION_AFFINE else W).astype(np.float32)


def _scaled(warp, a, b):
    """warp: 目标(a 倍) → 模板(a 倍)；换算到目标(b 倍) → 模板(b 倍)。"""
    k = b / a
    return (np.diag([k, k, 1]) @ warp.astype(np.float64) @ np.diag([1 / k, 1 / k, 1])).astype(np.float32)


def register(stone: str, case: Path, out_dir: Path) -> dict:
    src = case / 'inputs' / stone / 'gallery.gltf'
    rub_path = rubbing_path(stone)
    record: dict = {'id': stone, 'status': 'skipped'}
    if not src.exists() or rub_path is None:
        record['reason'] = '缺扫描网格' if not src.exists() else '缺拓片'
        return record
    v0, f = load_mesh(src)
    rub_full = cv2.imdecode(np.fromfile(str(rub_path), np.uint8), cv2.IMREAD_COLOR)
    candidates = []
    for face in (1, -1):
        # 看 -Z 面等于绕 Y 轴转 180°：x 取反、z 取反（真旋转，不是镜像）
        v = v0 * np.array([face, 1, face])
        bbox = (float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 0].max()), float(v[:, 1].max()))
        rel, mask, (w, h) = relief_map(v, f, bbox)
        target = normalize(rel, mask)
        ys, xs = np.nonzero(mask)
        box = np.float32([[xs.min(), ys.min()], [xs.max(), ys.min()], [xs.max(), ys.max()], [xs.min(), ys.max()]])
        for rot in range(4):
            rub = np.ascontiguousarray(np.rot90(cv2.cvtColor(rub_full, cv2.COLOR_BGR2GRAY), rot))
            scale = GRID * 1.6 / max(rub.shape)
            small = cv2.resize(rub, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            bx, by, bw, bh = ink_bbox(small)
            tpl = normalize(1 - small.astype(np.float32) / 255)
            src_pts = np.float32([[bx, by], [bx + bw, by], [bx + bw, by + bh], [bx, by + bh]])
            warp = np.linalg.inv(cv2.getPerspectiveTransform(src_pts, box)).astype(np.float32)
            # 粗配：1/4 分辨率仿射
            q = .25
            t_s = cv2.resize(target, None, fx=q, fy=q, interpolation=cv2.INTER_AREA)
            p_s = cv2.resize(tpl, None, fx=q, fy=q, interpolation=cv2.INTER_AREA)
            try:
                score, wq = _ecc(t_s, p_s, _scaled(warp, 1, q), cv2.MOTION_AFFINE, 5)
            except cv2.error:
                continue
            candidates.append((score, face, rot, _scaled(wq, q, 1), target, tpl, scale, (w, h), bbox, mask, rel))
    if not candidates:
        record.update(reason='ECC 未收敛', rubbing=rub_path.relative_to(ROOT).as_posix())
        return record
    candidates.sort(key=lambda c: -c[0])
    best = None
    def quality(warp, target, tpl, mask, w, h):
        return peak_check(target, cv2.warpPerspective(tpl, warp.astype(np.float64), (w, h), flags=cv2.WARP_INVERSE_MAP), mask)[0]
    for score0, face, rot, warp, target, tpl, scale, (w, h), bbox, mask, rel in candidates[:3]:
        score = score0
        # 仿射精配后再试单应；单应若使带通相关变差（陷入局部极小）则保留仿射
        for motion, blur in ((cv2.MOTION_AFFINE, 7), (cv2.MOTION_HOMOGRAPHY, 5)):
            try:
                s2, w2 = _ecc(target, tpl, warp, motion, blur)
            except cv2.error:
                continue
            if motion == cv2.MOTION_AFFINE or quality(w2, target, tpl, mask, w, h) >= quality(warp, target, tpl, mask, w, h):
                score, warp = s2, w2
        q = quality(warp, target, tpl, mask, w, h)
        if best is None or q > best[0]:
            best = (q, face, rot, warp, tpl, scale, (w, h), bbox, mask, rel, score)
    _, face, rot, warp, tpl, scale, (w, h), bbox, mask, rel, score = best
    runner_up = next((c[0] for c in candidates if (c[1], c[2]) != (face, rot)), 0.0)
    warped_tpl = cv2.warpPerspective(tpl, warp.astype(np.float64), (w, h), flags=cv2.WARP_INVERSE_MAP)
    ncc, sharp = peak_check(normalize(rel, mask), warped_tpl, mask)
    ok = ncc >= MIN_NCC and stone in REVIEWED
    k = OUT_LONG / max(w, h)
    ow, oh = round(w * k), round(h * k)
    # 输出像素 → 高差图像素 → 旋转后拓片小图 → 旋转后拓片原图
    M = np.diag([1 / scale, 1 / scale, 1]) @ warp.astype(np.float64) @ np.diag([1 / k, 1 / k, 1])
    color = np.ascontiguousarray(np.rot90(rub_full, rot))
    out = cv2.warpPerspective(color, M, (ow, oh), flags=cv2.INTER_AREA | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=(226, 228, 230))
    record.update(status='published' if ok else ('unreviewed' if ncc >= MIN_NCC else 'rejected'), review='人工核查通过' if stone in REVIEWED else '未通过或待核查', score=round(score, 4), ncc=round(ncc, 4), sharpness=round(sharp, 3),
                  runnerUp=round(float(runner_up), 4), face='+z' if face > 0 else '-z', rotation=rot * 90,
                  rubbing=rub_path.relative_to(ROOT).as_posix(),
                  rubbingSha256=hashlib.sha256(rub_path.read_bytes()).hexdigest(),
                  meshSha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  bboxXY=list(bbox) if face > 0 else [-bbox[2], bbox[1], -bbox[0], bbox[3]],  # 原网格坐标
                  size=[ow, oh], method='±Z 面 × 4 向粗配（仿射），再 ECC 仿射→单应精配；目标＝浮雕高差图，模板＝拓片反色')
    if ok:
        out_dir.mkdir(parents=True, exist_ok=True)
        cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tofile(str(out_dir / f'{stone}.jpg'))
        record['file'] = f'outputs/rubbing/{stone}.jpg'
    diag = out_dir / 'diagnostics'; diag.mkdir(parents=True, exist_ok=True)
    tgt = (normalize(rel, mask) * 255).astype(np.uint8)
    reg = cv2.warpPerspective((tpl * 255).astype(np.uint8), warp.astype(np.float64), (w, h), flags=cv2.WARP_INVERSE_MAP)
    cv2.imencode('.jpg', cv2.merge([tgt, reg, tgt]))[1].tofile(str(diag / f'{stone}-overlay.jpg'))
    return record


def main():
    case = Path(sys.argv[1]).resolve()
    manifest_path = case / 'manifest.json'
    manifest = json.loads(manifest_path.read_text('utf-8'))
    stones = sys.argv[2:] or [p['id'] for p in manifest['parts']]
    out_dir = case / 'outputs/rubbing'
    records = []
    for s in stones:
        r = register(s, case, out_dir); records.append(r)
        print(json.dumps({k: r.get(k) for k in ('id', 'status', 'ncc', 'sharpness', 'face', 'rotation', 'reason')}, ensure_ascii=False), flush=True)
    if sys.argv[2:]:
        return records  # 指定石件时只做试算，不改清单
    evidence = {'tool': 'tools/reconstruction_rubbing.py', 'pythonOpenCV': cv2.__version__, 'grid': GRID, 'outputLong': OUT_LONG,
                'minNcc': MIN_NCC, 'reviewed': sorted(REVIEWED & set(stones)), 'records': records,
                'note': '拓片为 2010 年拓片预览图；单应配准不校正纸张局部伸缩，贴图仅供观察，不作测量。'}
    (case / 'evidence/rubbing-registration.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2), 'utf-8')
    by_id = {r['id']: r for r in records}
    published = set(manifest['publishedFiles'])
    published = {f for f in published if not f.startswith('outputs/rubbing/')}
    for part in manifest['parts']:
        r = by_id.get(part['id'])
        part.pop('rubbing', None)
        if r and r['status'] == 'published':
            part['rubbing'] = {'file': r['file'], 'face': r['face'], 'bboxXY': r['bboxXY'], 'ncc': r['ncc'],
                               'source': r['rubbing'].split('/images/')[0].split('/')[-1], 'label': '2010年拓片',
                               'overlay': f"outputs/rubbing/diagnostics/{part['id']}-overlay.jpg"}
            published |= {r['file'], part['rubbing']['overlay']}
    published.add('evidence/rubbing-registration.json')
    manifest['publishedFiles'] = sorted(published)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf-8')
    print('published', sum(r['status'] == 'published' for r in records), '/', len(records))
    return records


if __name__ == '__main__':
    main()
