"""拓片配准工具：合成浮雕石面 + 合成拓片，必须找回画像面朝向与位置。"""
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import reconstruction_rubbing as rr  # noqa: E402


def pattern(w=240, h=160, seed=3):
    rng = np.random.default_rng(seed)
    # 与武氏祠石面一致：整面为平整凸面（拓片上墨），物象轮廓与刻线下凹（拓片留白）
    img = np.ones((h, w), np.float32)
    for _ in range(40):
        x, y = rng.integers(10, w - 30), rng.integers(10, h - 30)
        cv2.rectangle(img, (int(x), int(y)), (int(x + rng.integers(6, 24)), int(y + rng.integers(6, 24))), 0, -1)
    cv2.line(img, (8, h // 2), (w - 8, h // 2), 0, 3)
    return img


def write_mesh(path: Path, relief: np.ndarray, face: int):
    """relief 为从画像面正看的高差（行向下）；face=-1 时画像面朝 -Z。"""
    h, w = relief.shape
    ys, xs = np.mgrid[0:h, 0:w]
    x = xs.astype(np.float32) - w / 2
    y = (h / 2 - ys).astype(np.float32)
    z = 2 + relief * 1.5
    if face < 0:
        x, z = -x, -z  # 绕 Y 轴转 180°
    front = np.stack([x, y, z], -1).reshape(-1, 3)
    back = front.copy(); back[:, 2] = -2 * face
    pos = np.concatenate([front, back]).astype(np.float32)
    idx = np.arange(h * w).reshape(h, w)
    a, b, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    tris = np.concatenate([np.stack([a, c, b], -1), np.stack([b, c, d], -1)]).reshape(-1, 3)
    back_tris = tris[:, [0, 2, 1]] + h * w
    faces = np.concatenate([tris, back_tris]).astype(np.uint32)
    raw = pos.tobytes() + faces.tobytes()
    g = {'asset': {'version': '2.0'}, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0}, 'indices': 1}]}],
         'buffers': [{'byteLength': len(raw), 'uri': 'data:application/octet-stream;base64,' + base64.b64encode(raw).decode()}],
         'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': pos.nbytes}, {'buffer': 0, 'byteOffset': pos.nbytes, 'byteLength': faces.nbytes}],
         'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': len(pos), 'type': 'VEC3'},
                       {'bufferView': 1, 'componentType': 5125, 'count': faces.size, 'type': 'SCALAR'}]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(g), 'utf-8')


class RubbingRegistrationTest(unittest.TestCase):
    def run_case(self, face: int, rot: int):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            relief = pattern()
            write_mesh(case / 'inputs/武999/gallery.gltf', relief, face)
            # 拓片：墨色＝凸起，四周留纸边，再按 rot 旋转
            paper = np.full((relief.shape[0] * 4 + 120, relief.shape[1] * 4 + 160), 235, np.uint8)
            ink = (235 - cv2.resize(relief, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST) * 200).astype(np.uint8)
            paper[60:60 + ink.shape[0], 80:80 + ink.shape[1]] = ink
            paper = np.ascontiguousarray(np.rot90(paper, -rot))
            rub = case / 'rubbing.jpg'
            cv2.imencode('.jpg', cv2.cvtColor(paper, cv2.COLOR_GRAY2BGR))[1].tofile(str(rub))
            original = rr.rubbing_path, rr.REVIEWED, rr.ROOT
            rr.rubbing_path, rr.REVIEWED, rr.ROOT = (lambda s: rub), {'武999'}, case
            try:
                rec = rr.register('武999', case, case / 'outputs/rubbing')
            finally:
                rr.rubbing_path, rr.REVIEWED, rr.ROOT = original
            return rec

    def test_front_face_upright(self):
        rec = self.run_case(1, 0)
        self.assertEqual((rec['status'], rec['face'], rec['rotation']), ('published', '+z', 0))
        self.assertGreater(rec['ncc'], .5)

    def test_back_face_and_rotated_rubbing(self):
        rec = self.run_case(-1, 1)
        self.assertEqual((rec['face'], rec['rotation']), ('-z', 90))
        self.assertGreater(rec['ncc'], .5)
        # bboxXY 回到原网格坐标：-Z 面时 x 范围仍为原坐标的最小、最大值
        self.assertLess(rec['bboxXY'][0], rec['bboxXY'][2])


if __name__ == '__main__':
    unittest.main()
