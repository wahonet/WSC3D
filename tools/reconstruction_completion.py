"""复原补全：由已拼装的扫描石件推算缺失构件与残缺轮廓，写出补全规格（JSON）。

参照李安敦（Anthony Barbieri-Low）武氏墓地计算机复原：他用理想形体把缺失部分补齐。
这里补全件全部由本工程已拼装石件的实际几何推出，Blender（tools/blender_completion.py）
据规格建模并导出 GLB；前端“补全”勾选后叠加显示，补全件与实存石件材质不同。

两类补全：
- member：缺失构件（立柱、挑檐枋、脊石、缺失屋面、龛顶、台基、供案）。坐标为 glTF 世界坐标，
  用 8 个角点描述（凸包成体），因方案（A/B/C）不同而各自生成。
- repair：实存石件的残缺轮廓补形。坐标为该石件原网格坐标，前端挂到石件节点下，随方案与分解移动。

依据见每件的 basis 字段；凡文献未载的尺寸均标“推测”。
用法：python tools/reconstruction_completion.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from reconstruction_rubbing import load_mesh  # noqa: E402

CASES = ROOT / 'resources/authoring/reconstruction'
_mesh_cache: dict[tuple[str, str], np.ndarray] = {}


def raw_vertices(case: Path, sid: str) -> np.ndarray:
    key = (case.name, sid)
    if key not in _mesh_cache:
        _mesh_cache[key] = load_mesh(case / 'inputs' / sid / 'gallery.gltf')[0]
    return _mesh_cache[key]


def to_world(M: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return pts @ M[:3, :3].T + M[:3, 3]


def box(x0, x1, y0, y1, z0, z1) -> list[list[float]]:
    return [[float(x), float(y), float(z)] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]


def raw_box_corners(v: np.ndarray, q=(.01, .99)) -> np.ndarray:
    lo, hi = np.quantile(v, q[0], axis=0), np.quantile(v, q[1], axis=0)
    return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])


class Scene:
    def __init__(self, case: Path, parts: list[dict], matrices: dict[str, np.ndarray], unit_m: float):
        self.case, self.parts, self.M, self.k = case, {p['id']: p for p in parts}, matrices, 1 / unit_m  # k：米 → 场景单位
        self.world = {sid: to_world(matrices[sid], raw_vertices(case, sid)[::7]) for sid in matrices}

    def find(self, *words: str) -> list[str]:
        return [sid for sid in self.M if all(w in self.parts[sid]['name'] for w in words)]

    def aabb(self, ids):
        pts = np.concatenate([self.world[i] for i in ids])
        return np.quantile(pts, .005, axis=0), np.quantile(pts, .995, axis=0)

    def apex(self, sid):
        w = self.world[sid]
        top = w[w[:, 1] >= np.quantile(w[:, 1], .995)]
        return top.mean(axis=0)

    def mirrored_slab(self, sid, axis: int, plane: float) -> list[list[float]]:
        c = to_world(self.M[sid], raw_box_corners(raw_vertices(self.case, sid)))
        c[:, axis] = 2 * plane - c[:, axis]
        return c.tolist()


def gable_ids(sc: Scene) -> list[str]:
    ids = sc.find('东壁上石') + sc.find('西壁上石')
    return ids or (sc.find('东壁') + sc.find('西壁'))


def common_members(sc: Scene, walls: list[str], fills: list[dict]):
    lo, hi = sc.aabb(walls)
    k = sc.k
    floor = lo[1]
    fills.append({'id': 'fill-platform', 'kind': 'member', 'name': '台基',
                  'basis': '推测：祠堂坐于石台基上，前出作祭扫平台；尺寸按墙体外缘外放 0.3 米、前出 0.8 米。',
                  'corners': box(lo[0] - .3 * k, hi[0] + .3 * k, floor - .25 * k, floor, lo[2] - .8 * k, hi[2] + .2 * k)})
    return lo, hi, floor


def wuliang(sc: Scene) -> list[dict]:
    fills: list[dict] = []
    k = sc.k
    walls = [i for i in sc.M if sc.parts[i]['kind'] == 'wall']
    lo, hi, floor = common_members(sc, walls, fills)
    front_roof, back_roof = sc.find('前坡')[0], sc.find('后坡')[0]
    flo, fhi = sc.aabb([front_roof])
    gables = gable_ids(sc)
    # 立柱：蒋英炬、吴文祺 2014 印刷页 65 推断“两山墙前各有一竖石条立柱，上承挑檐枋石以托前檐”
    eave = flo[1]
    lintel_h, col = .3 * k, .2 * k
    zc = lo[2] - col / 2 - .02 * k
    xs = []
    for g in gables:
        glo, ghi = sc.aabb([g]); x = (glo[0] + ghi[0]) / 2; xs.append(x)
        fills.append({'id': f'fill-post-{"e" if x > 0 else "w"}', 'kind': 'member', 'name': f'前檐{"东" if x > 0 else "西"}立柱',
                      'basis': '蒋英炬、吴文祺 2014，页 65：两山墙前各立一刻花纹竖石条立柱。断面 0.2 米为推测（武008 残柱宽 19 厘米）。',
                      'corners': box(x - col / 2, x + col / 2, floor, eave - lintel_h, zc - col / 2, zc + col / 2)})
    fills.append({'id': 'fill-lintel', 'kind': 'member', 'name': '挑檐枋',
                  'basis': '同上：立柱上承挑檐枋石以托前檐；高 0.3 米为推测。',
                  'corners': box(min(xs) - .15 * k, max(xs) + .15 * k, eave - lintel_h, eave, zc - col / 2 - .02 * k, zc + col / 2 + .02 * k)})
    rlo, rhi = sc.aabb([front_roof, back_roof])
    top = np.concatenate([sc.world[front_roof], sc.world[back_roof]])
    ridge = top[top[:, 1] >= np.quantile(top[:, 1], .99)].mean(axis=0)
    fills.append({'id': 'fill-ridge', 'kind': 'member', 'name': '脊石',
                  'basis': '蒋英炬、吴文祺 2014，页 65：脊石为作者推论，原石未见；断面 0.3×0.22 米为推测。',
                  'corners': box(rlo[0], rhi[0], ridge[1] - .06 * k, ridge[1] + .16 * k, ridge[2] - .15 * k, ridge[2] + .15 * k)})
    back = sc.find('后壁')[0]; blo, _ = sc.aabb([back])
    fills.append({'id': 'fill-altar', 'kind': 'member', 'name': '供案',
                  'basis': '同书页 65：后壁下部中段留无画平面，其前放置祭祀石案；尺寸为推测。',
                  'corners': box(-.6 * k, .6 * k, floor, floor + .42 * k, blo[2] - .55 * k, blo[2] - .05 * k)})
    return fills


def front_shrine(sc: Scene) -> list[dict]:
    fills: list[dict] = []
    k = sc.k
    roofs = [i for i in sc.M if sc.parts[i]['kind'] == 'roof' or '屋顶' in sc.parts[i]['name']]
    walls = [i for i in sc.M if i not in roofs]
    lo, hi, floor = common_members(sc, walls, fills)
    apexes = [sc.apex(g) for g in gable_ids(sc)]
    ridge_z = float(np.mean([a[2] for a in apexes]))
    for r in roofs:
        fills.append({'id': f'fill-rear-{r}', 'kind': 'member', 'name': f'屋顶后坡（与{r}对称）',
                      'basis': f'清单缺项“后坡缺模”。按山墙顶点所定屋脊作 {r} 前坡的镜像；厚度、宽度同 {r}。',
                      'corners': sc.mirrored_slab(r, 2, ridge_z)})
    ridge_y = float(np.mean([a[1] for a in apexes]))
    rlo, rhi = sc.aabb(roofs)
    fills.append({'id': 'fill-ridge', 'kind': 'member', 'name': '脊石',
                  'basis': '推测：前后坡交接处覆脊石；断面 0.3×0.22 米。',
                  'corners': box(rlo[0], rhi[0], ridge_y - .04 * k, ridge_y + .18 * k, ridge_z - .15 * k, ridge_z + .15 * k)})
    niche = sc.find('小龛')
    if niche:
        nlo, nhi = sc.aabb(niche)
        fills.append({'id': 'fill-niche-cap', 'kind': 'member', 'name': '小龛顶盖石',
                      'basis': '清单缺项“龛顶缺模”；蒋英炬、吴文祺 2014，页 84：转角石顶部凿平面以覆盖小龛封顶石。厚 0.2 米为推测。',
                      'corners': box(nlo[0], nhi[0], nhi[1], nhi[1] + .2 * k, nlo[2], nhi[2])})
    lintels = sc.find('前壁')
    if lintels:
        llo, lhi = sc.aabb(lintels)
        zc, col = (llo[2] + lhi[2]) / 2, .3 * k
        fills.append({'id': 'fill-post-c', 'kind': 'member', 'name': '前檐中立柱',
                      'basis': '清单缺项“立柱缺模”。前壁东西两段承檐枋在中线交接，其下立柱承托；断面 0.3 米为推测。',
                      'corners': box((llo[0] + lhi[0]) / 2 - col / 2, (llo[0] + lhi[0]) / 2 + col / 2, floor, llo[1], zc - col / 2, zc + col / 2)})
    return fills


def left_shrine(sc: Scene) -> list[dict]:
    fills: list[dict] = []
    k = sc.k
    roofs = [i for i in sc.M if '屋顶' in sc.parts[i]['name'] or '脊石' in sc.parts[i]['name']]
    walls = [i for i in sc.M if i not in roofs]
    lo, hi, floor = common_members(sc, walls, fills)
    apexes = [sc.apex(g) for g in gable_ids(sc)]
    xc = float(np.mean([a[0] for a in apexes]))
    for src, name, why in ((sc.find('前坡西段'), '屋顶前坡东段（武027 位置）', '武027 原石存、无三维模型；以武028 前坡西段对中线镜像占位'),
                           (sc.find('后坡东段'), '屋顶后坡西段', '清单缺项“后坡西段缺模”；以武026 后坡东段对中线镜像')):
        if src:
            fills.append({'id': f'fill-roof-{src[0]}', 'kind': 'member', 'name': name, 'basis': why + '。',
                          'corners': sc.mirrored_slab(src[0], 0, xc)})
    gables = gable_ids(sc)
    front = np.concatenate([sc.world[g] for g in gables])
    front = front[front[:, 2] <= np.quantile(front[:, 2], .08)]
    eave = float(np.quantile(front[:, 1], .98))
    lintel_h, depth, col = .35 * k, .2 * k, .3 * k
    fills.append({'id': 'fill-lintel', 'kind': 'member', 'name': '前檐承檐枋',
                  'basis': '清单缺项“前檐缺模”。参照前石室前壁承檐枋，置于两山墙前端顶部；高 0.35 米为推测。',
                  'corners': box(lo[0], hi[0], eave - lintel_h, eave, lo[2], lo[2] + depth)})
    fills.append({'id': 'fill-post-c', 'kind': 'member', 'name': '前檐中立柱',
                  'basis': '清单缺项“立柱缺模”；与前石室同为两开间，中线立柱承前檐。',
                  'corners': box(xc - col / 2, xc + col / 2, floor, eave - lintel_h, lo[2], lo[2] + col)})
    return fills


def repair(case: Path, sid: str, gable: bool) -> dict | None:
    """残缺轮廓补形：理想外形（矩形或山尖五边形）减去现存轮廓，按石厚挤出。"""
    import reconstruction_rubbing as rr
    from reconstruction_rubbing import relief_map
    v, f = load_mesh(case / 'inputs' / sid / 'gallery.gltf')
    bbox = (float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 0].max()), float(v[:, 1].max()))
    old = rr.GRID; rr.GRID = 400
    try:
        _, mask, (w, h) = relief_map(v, f, bbox)
    finally:
        rr.GRID = old
    mask = cv2.morphologyEx(cv2.dilate(mask, np.ones((5, 5), np.uint8)), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    tpl = np.zeros_like(mask)
    if gable:
        cols = np.array([np.argmax(mask[:, x] > 0) if mask[:, x].any() else h for x in range(w)])
        # 山尖：两侧檐口高度取两端 10% 列的中位上缘，顶点取中间 10% 列的最高上缘
        eave = int(np.median(np.concatenate([cols[: w // 10], cols[-w // 10:]])))
        peak = int(np.min(cols[w * 45 // 100: w * 55 // 100]))
        poly = np.array([[0, h - 1], [0, eave], [w // 2, peak], [w - 1, eave], [w - 1, h - 1]], np.int32)
    else:
        poly = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.int32)
    cv2.fillPoly(tpl, [poly], 1)
    gap = cv2.morphologyEx(((tpl > 0) & (mask == 0)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(gap)
    area = tpl.sum()
    keep = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] > .015 * area]
    if not keep:
        return None
    frac = sum(stats[i, cv2.CC_STAT_AREA] for i in keep) / area
    polys = []
    for i in keep:
        comp = (labels == i).astype(np.uint8)
        contours, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            c = cv2.approxPolyDP(c, 1.5, True)[:, 0, :].astype(float)
            if len(c) < 3: continue
            x = bbox[0] + c[:, 0] / (w - 1) * (bbox[2] - bbox[0])
            y = bbox[3] - c[:, 1] / (h - 1) * (bbox[3] - bbox[1])
            polys.append(np.stack([x, y], 1).round(4).tolist())
    z0, z1 = np.quantile(v[:, 2], [.03, .97])
    return {'polygons': polys, 'z': [float(z0), float(z1)], 'fraction': round(float(frac), 4), 'template': 'gable' if gable else 'rectangle'}


REPAIR_SKIP_WORDS = ('屋顶', '隔梁', '小龛', '供案', '脊石', '残石', '菱纹')


def build_case(case_dir: str):
    case = CASES / case_dir
    m = json.loads((case / 'manifest.json').read_text('utf-8'))
    scenes = []
    if m.get('variants'):
        for v in m['variants']:
            if v['group'] == 'residual': continue
            scenes.append((v['id'], v['partIds'], {k: np.array(x).reshape(4, 4).T for k, x in v['matricesGltf'].items()}, v['group']))
    else:
        import struct
        b = (case / m['sceneFile']).read_bytes(); n = struct.unpack('<I', b[12:16])[0]; g = json.loads(b[20:20 + n])
        mats = {nd['extras']['partId']: np.array(nd['matrix']).reshape(4, 4).T for nd in g['nodes'] if nd.get('extras', {}).get('partId')}
        scenes.append(('r01', [p['id'] for p in m['parts']], mats, 'wuliang'))
    unit_m = .88 if m.get('unitLabel', '').startswith('U') else 1.0
    repairs: dict[str, dict] = {}
    out = []
    for vid, ids, mats, group in scenes:
        sc = Scene(case, m['parts'], {i: mats[i] for i in ids}, unit_m)
        fills = {'wuliang': wuliang, 'front': front_shrine, 'left': left_shrine}[group](sc)
        for sid in ids:
            name = sc.parts[sid]['name']
            if sc.parts[sid]['kind'] != 'wall' or any(w in name for w in REPAIR_SKIP_WORDS): continue
            if sid not in repairs:
                repairs[sid] = repair(case, sid, gable=('山' in name or name.endswith(('东壁', '西壁')) or '壁上石' in name)) or {}
            r = repairs[sid]
            if r and .02 <= r['fraction'] <= .45:
                fills.append({'id': f'fill-repair-{sid}', 'kind': 'repair', 'name': f'{sid} 缺损补形', 'attachTo': sid,
                              'basis': f'按{"山尖五边形" if r["template"] == "gable" else "矩形"}完整外形补出现存轮廓缺失部分（约 {r["fraction"] * 100:.0f}%），厚度取原石；不补刻画像。',
                              'polygons': r['polygons'], 'z': r['z']})
        out.append({'variant': vid, 'group': group, 'unitMeters': unit_m, 'fills': fills})
        print(case_dir, vid, len(fills), [f['name'] for f in fills], flush=True)
    (case / 'evidence/completion-spec.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), 'utf-8')
    return out


def publish(case_dir: str):
    """Blender 导出后，把补全 GLB 与构件清单写入工程清单（只写名称与依据，不含几何）。"""
    case = CASES / case_dir
    path = case / 'manifest.json'
    m = json.loads(path.read_text('utf-8'))
    spec = {s['variant']: s for s in json.loads((case / 'evidence/completion-spec.json').read_text('utf-8'))}
    files = {f for f in m['publishedFiles'] if not f.startswith('outputs/completion/')}

    def entry(vid):
        s = spec[vid]; file = f'outputs/completion/{vid}.glb'
        assert (case / file).is_file(), f'缺少 Blender 导出：{file}'
        files.add(file)
        return {'file': file, 'bytes': (case / file).stat().st_size,
                'fills': [{k: f[k] for k in ('id', 'name', 'kind', 'basis', 'attachTo') if k in f} for f in s['fills']]}
    if m.get('variants'):
        for v in m['variants']:
            v.pop('completion', None)
            if v['id'] in spec: v['completion'] = entry(v['id'])
    else:
        m['completion'] = entry('r01')
    files.add('evidence/completion-spec.json')
    m['publishedFiles'] = sorted(files)
    path.write_text(json.dumps(m, ensure_ascii=False, indent=2), 'utf-8')
    print('published completion', case_dir)


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    for c in args or ['wuliang-first-20261007', 'rear-halls-r02-20261007']:
        publish(c) if '--publish' in sys.argv else build_case(c)
