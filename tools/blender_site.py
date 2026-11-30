"""Blender 5.2：武氏墓地整体复原场景 S02——按李安敦《武翟山遗址实景复原》v2.0（2019）的布局，改用本馆三维模型。

运行：blender -b --factory-startup --python tools/blender_site.py -- <输出工程目录>

布局（读自李安敦复原的全景机位与导览图，见 evidence/site-layout.json 的 barbieriLow 记录）：
- 入口：双阙夹门槛石，一对石狮在阙前两侧、首向外。
- 阙后约 16 米：三碑横列（“碑林前面”机位）。
- 中轴：武梁祠独立于一座无树大封土之前（“武梁祠前面”机位；封土取一号墓实测尺度）。
- 中轴左后方：左石室、前石室各自紧靠一座植柏的圆形封土，祠两侧接出带瓦顶的石砌墓垣围绕封土
  （“InFrontLS”“InFrontFS”机位；从左石室前看，前石室在正左方，大封土在右后方约 133°）。
- 草地起伏，散生阔叶树，东南远处为武翟山。
实测约束（蒋英炬、吴文祺 2014）：双阙面向 323°、相距 6.15 米；门槛石 5.70×0.55×0.20 米；
一号墓距东阙 68.5 米、封土 30×15 米、高 1.8–2.5 米。李安敦布局把大封土放在中轴上，与实测方位（偏东约 13°）不同，记录在案。

坐标：Blender X＝东、Y＝北、Z＝上，原点为两阙中点。导出 glTF 时转为 Y 向上（-Z＝北）。
输出：outputs/site.glb（实存与环境）、outputs/completion/site.glb（补全件）、outputs/*.png、evidence/site-layout.json。
"""
import json
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / 'resources/authoring/reconstruction'
STONES = ROOT / 'resources/stones'
out = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
(out / 'outputs/completion').mkdir(parents=True, exist_ok=True)
(out / 'evidence').mkdir(parents=True, exist_ok=True)
random.seed(7); rng = np.random.default_rng(7)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
FACING = math.radians(323)                                     # 方位角（北起顺时针）
F = Vector((math.sin(FACING), math.cos(FACING), 0))            # 双阙、祠堂朝向（西北）
B = -F                                                         # 进入墓地的方向（东南）
R = Vector((F.y, -F.x, 0))                                     # 东北：面向 F 时在右手，进墓地时在左手
ROT = math.radians(360 - 323)                                  # 绕 Z 逆时针 37°：北（+Y）转到 F


def H(x, y):
    """地面高程：缓坡起伏，振幅约 0.4 米。"""
    return .32 * math.sin(x * .029 + 1.3) * math.cos(y * .024 + .4) + .14 * math.sin((x + y) * .061) + .06 * math.sin(x * .17) * math.sin(y * .13)


def P(u, v, z=None):
    """布局坐标：u 沿中轴向墓地深处（东南），v 向左手（东北）；z 缺省时贴地。"""
    p = B * u + R * v
    return Vector((p.x, p.y, H(p.x, p.y) if z is None else z))


def ground(p: Vector, dz=0.):
    return Vector((p.x, p.y, H(p.x, p.y) + dz))


# 李安敦布局（米）：u／v 见上；一号墓距东阙取实测 68.5 米
QUE_E, QUE_W = P(0, 3.075), P(0, -3.075)
WL_AT, TOMB1_AT = P(56, 0), P(68.3, 0)
LS_AT, FS_AT = P(95, 32), P(95, 74)
STELES = [P(16, v) for v in (-3.0, 0, 3.0)]
layout = {'facingDeg': 323, 'origin': '两阙中点', 'axis': '中轴 u 向东南、v 向东北（米）',
          'positionsUV': {'双阙': [0, 3.075], '石狮': [-4.5, 4.8], '三碑': [16, 3.0], '武梁祠': [56, 0], '一号墓': [68.3, 0], '左石室': [95, 32], '前石室': [95, 74]},
          'check': {'tomb1ToQueE': (TOMB1_AT - QUE_E).xy.length, 'tomb1BearingFromQueE': math.degrees(math.atan2(*(TOMB1_AT - QUE_E).xy)) % 360,
                    'measuredTomb1BearingFromQueE': 129.6}}

# ---------- 程序纹理（numpy 生成可平铺噪声，打包进 .blend 与 glTF） ----------


def fbm(n, beta, seed):
    r = np.random.default_rng(seed); white = r.standard_normal((n, n))
    f = np.fft.fftfreq(n); k = np.sqrt(f[:, None] ** 2 + f[None, :] ** 2); k[0, 0] = 1
    a = np.real(np.fft.ifft2(np.fft.fft2(white) / k ** beta)); a -= a.min(); return a / a.max()


def image(name, rgb):
    n = rgb.shape[0]
    img = bpy.data.images.new(name, n, n, alpha=False)
    rgba = np.concatenate([np.clip(rgb, 0, 1), np.ones((n, n, 1))], axis=2)[::-1]
    img.pixels.foreach_set(rgba.astype(np.float32).ravel()); img.pack()
    return img


def lerp(a, b, t): return np.asarray(a)[None, None, :] * (1 - t[..., None]) + np.asarray(b)[None, None, :] * t[..., None]


N = 1024
g1, g2, g3 = fbm(N, .9, 1), fbm(N, .25, 2), fbm(N, .6, 3)
grass = lerp((.82, .86, .66), (1.0, .96, .80), g1) * (.70 + .40 * g2[..., None]) * (.92 + .16 * g3[..., None])
IMG_GRASS = image('tex_grass', grass)
s1, s2 = fbm(512, 1.2, 4), fbm(512, .5, 5)
stone = lerp((.42, .39, .34), (.56, .52, .45), s1) * (.85 + .25 * s2[..., None])
IMG_STONE = image('tex_stone', stone)
# 墓垣石块：横向 2 块 / 纵向 1 层的灰缝
blk = stone.copy(); u = np.arange(512)
blk[:, (u % 256) < 5] *= .55; blk[(u < 5) | (u > 506), :] *= .6
IMG_BLOCK = image('tex_block', blk)
tile = lerp((.42, .40, .37), (.55, .52, .47), s1)
tile[(np.arange(512) % 64) < 6, :] *= .62                       # 瓦垄
IMG_TILE = image('tex_tile', tile)
e1, e2 = fbm(512, 1.3, 6), fbm(512, .4, 7)
earth = lerp((.42, .34, .24), (.58, .50, .36), e1) * (.85 + .25 * e2[..., None])
IMG_EARTH = image('tex_earth', earth)
l1, l2 = fbm(256, .3, 8), fbm(256, 1.1, 9)
leaf = lerp((.62, .66, .55), (1.0, 1.0, .9), l2) * (.55 + .55 * l1[..., None])


def tinted(name, base, rgb):
    """把色调烘进纹理（glTF 只认纹理本身的颜色）。"""
    return image(name, base * np.asarray(rgb)[None, None, :])
b1 = fbm(256, .8, 10)
IMG_BARK = image('tex_bark', lerp((.20, .16, .12), (.38, .31, .24), b1 * np.linspace(.6, 1, 256)[None, :]))
r1 = fbm(512, 1.4, 11)
IMG_ROCK = image('tex_rock', lerp((.46, .40, .32), (.72, .64, .52), r1) * (.85 + .2 * s2[..., None]))


def mat(name, img=None, rgb=(1, 1, 1), rough=.92, vcol=False):
    m = bpy.data.materials.new(name)
    try: m.use_nodes = True
    except AttributeError: pass
    nt = m.node_tree; b = nt.nodes['Principled BSDF']
    b.inputs['Roughness'].default_value = rough; b.inputs['Base Color'].default_value = (*rgb, 1)
    if img:
        t = nt.nodes.new('ShaderNodeTexImage'); t.image = img
        src = t.outputs['Color']
        if vcol:   # 顶点色 × 平铺纹理（glTF 导出为 baseColorTexture + COLOR_0）
            a = nt.nodes.new('ShaderNodeVertexColor'); a.layer_name = 'Col'; mx = nt.nodes.new('ShaderNodeMix')
            mx.data_type = 'RGBA'; mx.blend_type = 'MULTIPLY'; mx.inputs['Factor'].default_value = 1
            nt.links.new(src, mx.inputs[6]); nt.links.new(a.outputs['Color'], mx.inputs[7]); src = mx.outputs[2]
        nt.links.new(src, b.inputs['Base Color'])
    return m


M_GROUND = mat('地面', IMG_GRASS, vcol=True)
M_HILL = mat('远山', IMG_ROCK, vcol=True)
M_EARTH = mat('封土', IMG_GRASS, vcol=True)
M_STONE = mat('石', IMG_STONE, rough=.85)
M_BLOCK = mat('墓垣石', IMG_BLOCK, rough=.85)
M_TILE = mat('瓦顶', IMG_TILE, rough=.8)
M_BARK = mat('树干', IMG_BARK)
M_ROCK = mat('岩石', IMG_ROCK)
M_LEAF = [mat(f'树叶{i}', tinted(f'tex_leaf{i}', leaf, c), rough=.75) for i, c in enumerate([(.34, .50, .17), (.44, .55, .19), (.31, .44, .16), (.52, .55, .22)])]
M_CYPRESS = mat('柏叶', tinted('tex_cypress', leaf, (.17, .30, .14)), rough=.8)
M_BUSH = mat('灌木', tinted('tex_bush', leaf, (.42, .45, .18)))
M_FILL_MARK = mat('补全标示', rgb=(.80, .30, .03), rough=.8)    # 仅用于“补全标示”渲染


def link(ob, parent=None):
    scene.collection.objects.link(ob)
    if parent: ob.parent = parent
    return ob


def empty(name, part=None):
    ob = link(bpy.data.objects.new(name, None))
    if part: ob['partId'] = part
    return ob


def mesh_obj(name, bm, material, parent=None, fill=None, smooth=False, tint=True):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(material)
    if smooth:
        for p in me.polygons: p.use_smooth = True
    ob = link(bpy.data.objects.new(name, me), parent)
    if fill:
        ob['fillId'] = fill
        if not tint: ob['fillTint'] = 0     # 前端不染橙（如封土上的柏树），仍随“补全”开关显隐
    return ob


def planar_uv(bm, scale, origin=(0, 0)):
    uv = bm.loops.layers.uv.new('UVMap')
    for f in bm.faces:
        for lp in f.loops: lp[uv].uv = ((lp.vert.co.x - origin[0]) / scale, (lp.vert.co.y - origin[1]) / scale)


def vcolor(bm, fn):
    layer = bm.loops.layers.color.new('Col')
    for f in bm.faces:
        for lp in f.loops: lp[layer] = (*fn(lp.vert.co), 1)


def box_uv(bm, scale):
    """按面法向选投影平面的盒式 UV（碑、墓垣、岩石）。"""
    uv = bm.loops.layers.uv.new('UVMap')
    for f in bm.faces:
        n = f.normal; ax = max(range(3), key=lambda i: abs(n[i]))
        for lp in f.loops:
            c = lp.vert.co; a, b = [(c.y, c.z), (c.x, c.z), (c.x, c.y)][ax]
            lp[uv].uv = (a / scale, b / scale)


def import_glb(path, root):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    new = [o for o in bpy.data.objects if o not in before]
    for o in new:
        for k in ('partId', 'fillId'):
            if k in o: o['src' + k] = o[k]; del o[k]
        if o.parent is None: o.parent = root
    return new


def lighten(objs, ratio_target=6000, tex=768):
    """场景级精简：每石约 6 千面、贴图 768 像素；只影响遗址场景，不改各工程原件。"""
    for o in objs:
        if o.type != 'MESH': continue
        n = len(o.data.polygons)
        if n > ratio_target * 1.3:
            mod = o.modifiers.new('lod', 'DECIMATE'); mod.ratio = ratio_target / n
            with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o]):
                bpy.ops.object.modifier_apply(modifier=mod.name)
    for im in bpy.data.images:
        if im.name.startswith('tex_'): continue
        w, h = im.size
        if max(w, h) > tex: im.scale(max(1, round(w * tex / max(w, h))), max(1, round(h * tex / max(w, h))))


def bounds(objs):
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in objs if o.type == 'MESH' for c in o.bound_box]
    return Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])


def place(root, objs, at: Vector, scale=1.0, rot=ROT, sink=.04):
    """把成组模型的平面中心放到 at，底面落在该处地面（略下沉免悬空）。"""
    root.scale = (scale,) * 3; root.rotation_euler = (0, 0, rot); root.location = (0, 0, 0)
    lo, hi = bounds(objs)
    c = (lo + hi) / 2
    root.location = (at.x - c.x, at.y - c.y, H(at.x, at.y) - lo.z - sink)
    bpy.context.view_layer.update()


stations, parts, fills_meta = {}, [], []


def station(sid, eye: Vector, look: Vector, label):
    # Blender → glTF：(x, y, z) → (x, z, -y)
    stations[sid] = {'label': label, 'eye': [eye.x, eye.z, -eye.y], 'target': [look.x, look.z, -look.y]}


# ---------- 双阙、石狮（实存，模型为米制） ----------
def oriented_import(path, pid, name, at, outward: Vector, height_cm):
    root = empty(name, part=pid)
    objs = import_glb(path, root)
    lo, hi = bounds(objs)
    long_x = (hi.x - lo.x) >= (hi.y - lo.y)
    axis = 0 if long_x else 1
    mid = (lo[axis] + hi[axis]) / 2
    pts = [o.matrix_world @ v.co for o in objs if o.type == 'MESH' for v in o.data.vertices]
    hz = lo.z + (hi.z - lo.z) * .7                      # 高于七成高度的顶点多的一端＝母阙／狮首
    n_pos = sum(1 for p in pts if p[axis] > mid and p.z > hz); n_neg = sum(1 for p in pts if p[axis] <= mid and p.z > hz)
    high_end = 1 if n_pos > n_neg else -1
    local = Vector((high_end, 0, 0)) if long_x else Vector((0, high_end, 0))
    target = outward.normalized()
    ang = math.atan2(target.y, target.x) - math.atan2(local.y, local.x)
    place(root, objs, at, height_cm / 100 / (hi.z - lo.z), ang)
    return root, objs


que_files = {'QUE-W': STONES / '西阙__武001/models/gallery/photo-reconstruction-20260910.glb',
             'QUE-E': STONES / '东阙__武002/models/gallery/photo-reconstruction-20260910.glb'}
for pid, name, at, h in (('QUE-W', '西阙', QUE_W, 430), ('QUE-E', '东阙', QUE_E, 428)):
    oriented_import(que_files[pid], pid, name, at, Vector((-at.x, -at.y, 0)), h)   # 母阙较高，朝向两阙中线
    parts.append({'id': pid, 'name': name, 'kind': 'monument', 'status': '原地实存', 'evidence': ['jiang2014-23']})
lions = {}
for pid, name, side, h, src in (('SHI-W', '西石狮', -1, 161, '西石狮__武005'), ('SHI-E', '东石狮', 1, 159, '东石狮__武006')):
    at = P(-4.5, 4.8 * side); lions[pid] = at
    oriented_import(STONES / src / 'models/gallery/photo-reconstruction-20260910.glb', pid, name, at, F, h)
    parts.append({'id': pid, 'name': name, 'kind': 'monument', 'status': '实存；原位无记载，依李安敦复原置阙前两侧', 'evidence': ['jiang2014-29', 'barbieri-low-2019']})

# ---------- 三座祠堂（本平台复原方案 + Blender 补全） ----------
shrines = [
    ('武梁祠', 'wuliang-first-20261007', 'outputs/wuliang-r01.glb', 'outputs/completion/r01.glb', 1.0, WL_AT),
    ('左石室', 'rear-halls-r02-20261007', 'outputs/left-a.glb', 'outputs/completion/left-a.glb', .88, LS_AT),
    ('前石室', 'rear-halls-r02-20261007', 'outputs/front-a.glb', 'outputs/completion/front-a.glb', .88, FS_AT),
]
shrine_fill_objs, shrine_geo = [], {}
for name, case, glb, comp, unit, at in shrines:
    root = empty(name, part=name)
    objs = import_glb(REC / case / glb, root)
    lighten(objs)
    fill_root = empty(name + '·补全'); fill_root.parent = root
    fobjs = import_glb(REC / case / comp, fill_root)
    for o in fobjs:
        tgt = o.get('attachTo')
        if tgt:   # 残缺补形挂回所属石件（导入后石件节点名即石号）
            stone_ob = next((s for s in objs if s.name.split('.')[0] == tgt), None)
            if stone_ob: o.parent = stone_ob; o.matrix_parent_inverse.identity()
            del o['attachTo']
        if o.type == 'MESH':
            o['fillId'] = f'fill-{name}'
            for slot in o.material_slots: slot.material = M_STONE
    place(root, objs, at, unit)
    shrine_fill_objs += [o for o in fobjs if o.type == 'MESH']
    lo, hi = bounds(objs + [o for o in fobjs if o.type == 'MESH'])
    c = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 0))
    pts = [o.matrix_world @ Vector(b) for o in objs if o.type == 'MESH' for b in o.bound_box]
    reach = max((p - c).dot(F) for p in pts)          # 沿朝向的前缘（含屋檐）
    back = max((p - c).dot(B) for p in pts)
    half_w = max(abs((p - c).dot(R)) for p in pts)
    shrine_geo[name] = {'c': c, 'reach': reach, 'back': back, 'halfW': half_w, 'floor': lo.z, 'top': hi.z}
    station(name, c + F * reach * .45 + Vector((0, 0, lo.z + 1.45)), c - F * reach + Vector((0, 0, lo.z + 1.15)), f'{name} · 祠内')
    parts.append({'id': name, 'name': name, 'kind': 'shrine', 'status': '本平台复原方案；位置依李安敦复原布局', 'evidence': ['barbieri-low-2019', 'jiang2014-78']})


# ---------- 封土 ----------
def mound(name, at, length, width, height, rot, fill=None, power=.75, dry=.0):
    """椭圆穹形封土，外缘裙边埋入地面；顶点色在草绿与枯黄之间变化。"""
    bm = bmesh.new()
    rings, segs = 22, 72
    verts = []
    for i in range(rings + 1):
        r = 1.18 * i / rings
        row = []
        for j in range(segs):
            a = 2 * math.pi * j / segs
            x, y = math.cos(a) * r * length / 2, math.sin(a) * r * width / 2
            z = height * max(0, 1 - min(r, 1) ** 2) ** power - (max(0, r - 1) / .18) * .45
            z += .08 * noise.noise(Vector((x * .3, y * .3, 0))) * min(1, (1.18 - r) * 4)
            ca, sa = math.cos(rot), math.sin(rot)
            wx, wy = at.x + x * ca - y * sa, at.y + x * sa + y * ca
            row.append(bm.verts.new((wx, wy, H(wx, wy) + z)))
        verts.append(row)
    for i in range(rings):
        for j in range(segs):
            bm.faces.new((verts[i][j], verts[i][(j + 1) % segs], verts[i + 1][(j + 1) % segs], verts[i + 1][j]))
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=.001)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    planar_uv(bm, 5)
    vcolor(bm, lambda c: tuple(np.clip(np.array((.36, .44, .17)) * (1 - dry) + np.array((.55, .48, .26)) * dry + .06 * noise.noise(c * .15), 0, 1)))
    return mesh_obj(name, bm, M_EARTH, fill=fill, smooth=True)


t1 = mound('一号墓封土', TOMB1_AT, 30, 15, 2.5, ROT, dry=.35); t1['partId'] = 'TOMB-1'
parts.append({'id': 'TOMB-1', 'name': '一号墓封土', 'kind': 'tomb', 'status': '现存封土（长约 30、宽约 15、高 1.8–2.5 米）；依李安敦复原置武梁祠后', 'evidence': ['jiang2014-194', 'barbieri-low-2019']})


# ---------- 树木 ----------
def displace(bm, amp, freq, seed):
    off = Vector((seed * 13.1, seed * 7.7, seed * 3.3))
    bm.normal_update()
    for v in bm.verts: v.co += v.normal * amp * noise.noise(v.co * freq + off)


def blob(bm_target_name, center, radii, mat_, parent, seed, fill=None, tint=True, subdiv=2):
    bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=1)
    bmesh.ops.scale(bm, vec=radii, verts=bm.verts); displace(bm, min(radii) * .32, 1.6 / max(radii), seed)
    bmesh.ops.translate(bm, vec=center, verts=bm.verts)
    box_uv(bm, 1.2)
    return mesh_obj(bm_target_name, bm, mat_, parent, fill=fill, smooth=True, tint=tint)


def trunk(name, base: Vector, top: Vector, r0, r1, parent, fill=None, tint=True):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=False, segments=7, radius1=r0, radius2=r1, depth=(top - base).length)
    bmesh.ops.translate(bm, vec=(0, 0, (top - base).length / 2), verts=bm.verts)
    q = Vector((0, 0, 1)).rotation_difference((top - base).normalized())
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=q.to_matrix())
    bmesh.ops.translate(bm, vec=base, verts=bm.verts)
    box_uv(bm, .8)
    return mesh_obj(name, bm, M_BARK, parent, fill=fill, tint=tint)


def broadleaf(i, at: Vector, h, parent):
    """阔叶树：略弯主干、三根分枝、8–11 团交叠树冠（冠幅约为树高的六成）。"""
    s = random.random() * 100
    lean = Vector((random.uniform(-.5, .5), random.uniform(-.5, .5), h * .38))
    fork = at + lean
    trunk(f'树干{i}', at - Vector((0, 0, .3)), fork, h * .045, h * .032, parent)
    crowns = []
    for k in range(3):
        a = random.uniform(0, 2 * math.pi) + k * 2.1
        tip = fork + Vector((math.cos(a) * h * .2, math.sin(a) * h * .2, h * random.uniform(.2, .3)))
        trunk(f'枝{i}_{k}', fork, tip, h * .022, h * .012, parent); crowns.append(tip)
    m = random.choice(M_LEAF)
    centre = fork + Vector((0, 0, h * .32))
    for k in range(random.randint(8, 11)):
        a = random.uniform(0, 2 * math.pi); rad = random.uniform(.05, .26) * h
        c = centre + Vector((math.cos(a) * rad, math.sin(a) * rad, random.uniform(-.1, .14) * h))
        rr = h * random.uniform(.15, .21)
        blob(f'冠{i}_{k}', c, (rr, rr, rr * .78), m, parent, s + k)


def cypress(i, at: Vector, h, parent, fill=None):
    """柏：细高塔形，四段树冠上小下大。"""
    s = random.random() * 100
    trunk(f'柏干{i}', at - Vector((0, 0, .3)), at + Vector((0, 0, h * .3)), h * .028, h * .02, parent, fill, tint=False)
    for k in range(7):
        t = k / 6
        rr = h * (.15 - .1 * t)
        off = Vector((random.uniform(-.2, .2), random.uniform(-.2, .2), 0)) * rr
        blob(f'柏冠{i}_{k}', at + off + Vector((0, 0, h * (.22 + .12 * k))), (rr, rr * .92, h * .12), M_CYPRESS, parent, s + k, fill=fill, tint=False)


def bush(i, at, parent):
    rr = random.uniform(.6, 1.2)
    blob(f'灌{i}', at + Vector((0, 0, rr * .35)), (rr * 1.3, rr, rr * .7), M_BUSH, parent, random.random() * 100, subdiv=1)


def rock(i, at, parent):
    rr = random.uniform(.4, 1.1)
    bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1)
    bmesh.ops.scale(bm, vec=(rr * 1.4, rr, rr * .55), verts=bm.verts); displace(bm, rr * .3, 1.4 / rr, random.random() * 50)
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Vector((0, 0, 1)).rotation_difference(Vector((0, 0, 1))).to_matrix())
    bmesh.ops.translate(bm, vec=at + Vector((0, 0, rr * .1)), verts=bm.verts)
    box_uv(bm, 1.5)
    mesh_obj(f'石{i}', bm, M_ROCK, parent, smooth=True)


# ---------- 前石室、左石室的墓冢与墓垣（李安敦复原；补全） ----------
def wall_run(name, a: Vector, b: Vector, fill, objs):
    """石砌墓垣一段：1.6 米一块的墙身（灰缝）＋两坡瓦顶。a、b 为地面点。"""
    d = (b - a); d.z = 0; L = d.length; t = d.normalized(); nrm = Vector((-t.y, t.x, 0))
    n = max(1, round(L / 1.6)); seg = L / n
    for k in range(n):
        p0 = a + t * (k * seg + .01); p1 = a + t * ((k + 1) * seg - .01)
        z0 = min(H(p0.x, p0.y), H(p1.x, p1.y)) - .25
        bm = bmesh.new()
        pts = [p0 - nrm * .23, p1 - nrm * .23, p1 + nrm * .23, p0 + nrm * .23]
        lo = [bm.verts.new((p.x, p.y, z0)) for p in pts]; hi = [bm.verts.new((p.x, p.y, z0 + 1.05)) for p in pts]
        bm.faces.new(lo[::-1]); bm.faces.new(hi)
        for j in range(4): bm.faces.new((lo[j], lo[(j + 1) % 4], hi[(j + 1) % 4], hi[j]))
        uv = bm.loops.layers.uv.new('UVMap')
        for f in bm.faces:
            for lp in f.loops:
                c = lp.vert.co; along = (c - a).dot(t)
                lp[uv].uv = (along / 3.2 if abs(f.normal.z) < .5 else along / 3.2, (c.z - z0) / 1.05 if abs(f.normal.z) < .5 else (c - a).dot(nrm))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        objs.append(mesh_obj(f'{name}{k}', bm, M_BLOCK, fill=fill))
        # 瓦顶：出檐 0.12 米，脊高 0.24 米
        bm = bmesh.new(); zc = z0 + 1.05
        prof = [(-.35, 0), (-.35, .06), (0, .26), (.35, .06), (.35, 0)]
        r0 = [bm.verts.new((p0.x + nrm.x * w - t.x * .02, p0.y + nrm.y * w - t.y * .02, zc + hgt)) for w, hgt in prof]
        r1 = [bm.verts.new((p1.x + nrm.x * w + t.x * .02, p1.y + nrm.y * w + t.y * .02, zc + hgt)) for w, hgt in prof]
        bm.faces.new(r0[::-1]); bm.faces.new(r1)
        for j in range(5): bm.faces.new((r0[j], r0[(j + 1) % 5], r1[(j + 1) % 5], r1[j]))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        uv = bm.loops.layers.uv.new('UVMap')
        for f in bm.faces:
            for lp in f.loops:
                c = lp.vert.co; lp[uv].uv = ((c - a).dot(t) / 1.2, (c - p0).dot(nrm) / .7 + (c.z - zc))
        objs.append(mesh_obj(f'{name}瓦{k}', bm, M_TILE, fill=fill))


site_fill = []
for name, sid in (('左石室', 'ls'), ('前石室', 'fs')):
    g = shrine_geo[name]; c = g['c']
    fid = f'fill-{sid}-tomb'
    mc = c + B * (g['back'] + 7.6)
    site_fill.append(mound(f'{name}墓封土', mc, 18, 16.5, 4.2, ROT + math.pi / 2, fill=fid))
    # 墓垣：自祠两侧前三分之一处向外 13 米，再绕封土后转
    y0 = -g['reach'] * .35
    hw, W, D = g['halfW'] + .1, 13.0, 24.0
    corner = lambda vv, uu: ground(c + R * vv + B * uu)
    for side in (-1, 1):
        wall_run(f'{name}墓垣前{side}', corner(side * hw, y0), corner(side * W, y0), fid, site_fill)
        wall_run(f'{name}墓垣侧{side}', corner(side * W, y0), corner(side * W, y0 + D), fid, site_fill)
    wall_run(f'{name}墓垣后', corner(-W, y0 + D), corner(W, y0 + D), fid, site_fill)
    holder = empty(f'{name}柏')
    for k in range(7):
        a = math.radians(random.uniform(-150, 150)); rr = random.uniform(2.5, 7)
        p = mc + B * (math.cos(a) * rr * .55 + 2.5) + R * (math.sin(a) * rr)
        hz = 4.2 * max(0, 1 - ((p - mc).length / 8.6) ** 2) ** .75
        cypress(f'{sid}{k}', ground(p, hz - .2), random.uniform(9, 12.5), holder, fill=fid)
    for o in holder.children: site_fill.append(o)
    fills_meta.append({'id': fid, 'kind': 'member', 'name': f'{name}墓冢与墓垣',
                       'basis': f'依李安敦复原：{name}背倚圆形封土，祠两侧接出瓦顶石砌墓垣围绕封土，封土植柏。尺度为推测（封土径约 18 米、高约 4 米；墓垣高约 1.3 米）。'})

# ---------- 门槛石、三碑（补全） ----------
bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1); bmesh.ops.scale(bm, vec=(5.70, .55, .20), verts=bm.verts)
bmesh.ops.translate(bm, vec=(0, 0, .06), verts=bm.verts); box_uv(bm, 1.5)
o = mesh_obj('门槛石', bm, M_STONE, fill='fill-threshold'); o.rotation_euler = (0, 0, ROT); o.location = P(0, 0); site_fill.append(o)
fills_meta.append({'id': 'fill-threshold', 'kind': 'member', 'name': '门槛石（武007）', 'basis': '原石存、无三维模型；按蒋英炬、吴文祺 2014 页 24 实测 5.70×0.55×0.20 米横铺双阙之间（李安敦复原亦有）。'})


def stele(name, at: Vector, fid):
    """圭首碑，碑首下有圆穿；碑座另为一件。"""
    w, t, h, tip = .88, .25, 2.10, .35
    bm = bmesh.new()
    outline = [(-w / 2, 0), (w / 2, 0), (w / 2, h - tip), (0, h), (-w / 2, h - tip)]
    vs = [bm.verts.new((x, -t / 2, z)) for x, z in outline]
    face = bm.faces.new(vs)
    ext = bmesh.ops.extrude_face_region(bm, geom=[face])
    bmesh.ops.translate(bm, vec=(0, t, 0), verts=[e for e in ext['geom'] if isinstance(e, bmesh.types.BMVert)])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    box_uv(bm, 1.2)
    ob = mesh_obj(name, bm, M_STONE, fill=fid)
    hole = bpy.data.objects.new('穿', bpy.data.meshes.new('穿'))
    hb = bmesh.new(); bmesh.ops.create_cone(hb, cap_ends=True, segments=24, radius1=.075, radius2=.075, depth=1)
    bmesh.ops.rotate(hb, verts=hb.verts, cent=(0, 0, 0), matrix=Vector((0, 0, 1)).rotation_difference(Vector((0, 1, 0))).to_matrix())
    bmesh.ops.translate(hb, vec=(0, 0, h - tip - .18), verts=hb.verts); hb.to_mesh(hole.data); hb.free(); link(hole)
    mod = ob.modifiers.new('穿', 'BOOLEAN'); mod.object = hole; mod.operation = 'DIFFERENCE'
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
        bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(hole)
    ob.rotation_euler = (0, 0, ROT); ob.location = ground(at, .33)
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1); bmesh.ops.scale(bm, vec=(1.25, .62, .45), verts=bm.verts)
    bmesh.ops.translate(bm, vec=(0, 0, .1), verts=bm.verts); box_uv(bm, 1.2)
    base = mesh_obj(name + '座', bm, M_STONE, fill=fid); base.rotation_euler = (0, 0, ROT); base.location = ground(at)
    return [ob, base]


for nm, at in zip(('武荣碑', '武斑碑', '武开明碑'), STELES):
    site_fill += stele(nm, at, 'fill-steles')
fills_meta.append({'id': 'fill-steles', 'kind': 'member', 'name': '三碑（武斑碑等）',
                   'basis': '依李安敦复原：阙后横列三通圭首碑（“碑林前面”机位）。武斑碑（武004）原碑存、无三维模型，按登记 88×210×25 厘米补体；另两碑按同式补体，碑名（武荣碑、武开明碑）为暂拟。'})
for name, *_ in shrines:
    fills_meta.append({'id': f'fill-{name}', 'kind': 'member', 'name': f'{name}补全构件', 'basis': f'与“{name}”复原工程中的补全相同（立柱、檐枋、脊石、屋面、台基等），随祠堂一同放置。'})

# ---------- 地形、远山、树木（环境） ----------
env = empty('地形与环境', part='ENV')
CEN = P(48, 30, 0)
PLAN = (P(-8, 0, 0) + P(120, 80, 0) + P(-8, 80, 0) * 0 + P(120, 0, 0) * 0) / 2   # 俯视取景中心：入口至前石室墓垣


def grass_tone(c):
    m = noise.noise(c * .018) * .5 + .5; d = noise.noise(c * .07 + Vector((5, 5, 5))) * .5 + .5
    lush, dry = np.array((.28, .40, .14)), np.array((.60, .53, .29))
    t = min(1, max(0, (m - .3) * 1.6)) ** 1.3
    col = lush * (1 - t) + dry * t
    return tuple(np.clip(col * (.84 + .3 * d), 0, 1))


bm = bmesh.new()
bmesh.ops.create_grid(bm, x_segments=150, y_segments=150, size=190)
for v in bm.verts:
    v.co.x += CEN.x; v.co.y += CEN.y; v.co.z = H(v.co.x, v.co.y)
planar_uv(bm, 6); vcolor(bm, grass_tone)
inner = mesh_obj('地面', bm, M_GROUND, env, smooth=True).data
# 外圈地面：190–2600 米，渐低，远处与雾色衔接
bm = bmesh.new(); segs, rings = 72, 14
half = min(max(abs(v.co.x - CEN.x) for v in inner.vertices), max(abs(v.co.y - CEN.y) for v in inner.vertices))
rs = [half * .97] + [half * 1.42 * (1.3 ** k) for k in range(rings - 1)]
grid = []
for i, r in enumerate(rs):
    row = []
    for j in range(segs):
        a = 2 * math.pi * j / segs
        x, y = CEN.x + math.cos(a) * r, CEN.y + math.sin(a) * r
        z = (H(x, y) if i == 0 else -.4 - r * .0008) + (0 if i == 0 else 2.5 * noise.noise(Vector((x * .004, y * .004, 0))))
        row.append(bm.verts.new((x, y, z - (.35 if i == 0 else 0))))
    grid.append(row)
for i in range(rings - 1):
    for j in range(segs):
        bm.faces.new((grid[i][j], grid[i + 1][j], grid[i + 1][(j + 1) % segs], grid[i][(j + 1) % segs]))
planar_uv(bm, 12); vcolor(bm, grass_tone)
mesh_obj('外圈地面', bm, M_GROUND, env, smooth=True)


def ridge(name, center: Vector, length, width, height, rot, seed, peaks=((-.25, 1.0), (.3, .8))):
    """远山：椭圆底、若干峰叠加，再加分形起伏。"""
    bm = bmesh.new(); nx, ny = 64, 36
    vs = []
    for i in range(nx + 1):
        row = []
        for j in range(ny + 1):
            x, y = (i / nx - .5) * length, (j / ny - .5) * width
            e = (x / (length / 2)) ** 2 + (y / (width / 2)) ** 2
            z = sum(hh * math.exp(-((x / length - px) ** 2) / .03 - (y / width) ** 2 / .09) for px, hh in peaks) * height
            z = z * max(0, 1 - e) ** .5 + height * .12 * noise.fractal(Vector((x * .01 + seed, y * .01, 0)), 1.0, 2.0, 5) * max(0, 1 - e)
            ca, sa = math.cos(rot), math.sin(rot)
            row.append(bm.verts.new((center.x + x * ca - y * sa, center.y + x * sa + y * ca, z - 3)))
        vs.append(row)
    for i in range(nx):
        for j in range(ny):
            bm.faces.new((vs[i][j], vs[i + 1][j], vs[i + 1][j + 1], vs[i][j + 1]))
    planar_uv(bm, 25)
    vcolor(bm, lambda c: tuple(np.clip(np.array((.62, .54, .40)) * (1 - min(1, max(0, (c.z - 5) / 40)) * .25) + np.array((.0, .05, -.04)) * (c.z < 12), 0, 1)))
    return mesh_obj(name, bm, M_HILL, env, smooth=True)


ridge('武翟山', P(560, 80, 0), 520, 260, 72, ROT + math.pi / 2 + .35, 1)
for k, (u, v, L, Wd, Hh) in enumerate([(520, -380, 600, 200, 30), (700, 300, 800, 260, 42), (-350, 820, 700, 220, 25), (-700, -500, 900, 260, 34), (200, -900, 700, 220, 22)]):
    ridge(f'远丘{k}', P(u, v, 0), L, Wd, Hh, ROT + random.uniform(-.6, .6), k + 3, peaks=((random.uniform(-.3, .3), 1.0),))


def clear(p: Vector):
    """避开建筑、封土、墓垣与中轴通道。"""
    u, v = (p - QUE_E * 0).dot(B), p.dot(R)
    if -14 < u < 62 and abs(v) < 8: return False
    if (p.xy - TOMB1_AT.xy).length < 19: return False
    for name in ('左石室', '前石室'):
        g = shrine_geo[name]; d = p - g['c']
        if -12 < d.dot(B) < 30 and abs(d.dot(R)) < 17: return False
    for pid, at in lions.items():
        if (p.xy - at.xy).length < 6: return False
    return True


placed = 0; tries = 0
while placed < 42 and tries < 4000:
    tries += 1
    p = P(random.uniform(-45, 150), random.uniform(-55, 120))
    if not clear(p) or (p.xy - P(56, 0).xy).length < 10: continue
    broadleaf(placed, p, random.uniform(6.5, 10), env); placed += 1
for k in range(30):
    p = P(random.uniform(-30, 135), random.uniform(-45, 110))
    if clear(p): bush(k, p, env)
for k in range(14):
    p = P(random.uniform(-25, 130), random.uniform(-40, 105))
    if clear(p): rock(k, p, env)
for k, (u, v) in enumerate([(-20, -14), (-24, 13), (30, -18), (40, 20), (75, -25)]):
    broadleaf(100 + k, P(u, v), random.uniform(7, 9), env)
parts.append({'id': 'ENV', 'name': '地形与环境', 'kind': 'ground', 'status': '环境示意：起伏草地、武翟山与远丘、阔叶树（参照李安敦以 Vue 做的景观）', 'evidence': ['barbieri-low-2019']})

# ---------- 机位（对应李安敦全景导览的各节点） ----------
EYE = 1.6
station('QUE-W', P(-13, 0, H(*P(-13, 0).xy) + EYE), P(20, 0, 2.6), '遗址入口 · 双阙与石狮')
station('st-stele', P(7, -1.6, H(*P(7, -1.6).xy) + 1.9), P(60, 0, 2.0), '碑林前面')
wl = shrine_geo['武梁祠']
p = wl['c'] + F * (wl['reach'] + 3.2); station('st-wl', ground(p, EYE), ground(wl['c'], 1.5), '武梁祠前面')
stations['武梁祠'] = stations.pop('武梁祠')
for name, sid, lab in (('左石室', 'st-ls', '左石室前面（墓垣）'), ('前石室', 'st-fs', '前石室前面（墓垣）')):
    g = shrine_geo[name]; p = g['c'] + F * (g['reach'] + 7.5)
    station(sid, ground(p, EYE), ground(g['c'], 1.6), lab)
    stations[name] = stations.pop(name)
station('SHI-E', lions['SHI-E'] + F * 4.5 + R * 1.5 + Vector((0, 0, EYE)), lions['SHI-E'] + Vector((0, 0, .9)), '东石狮')
station('TOMB-1', ground(TOMB1_AT + F * 26 + R * 14, EYE), ground(TOMB1_AT, 1.5), '武梁祠与一号墓')
station('ENV', P(-62, -26, 46), P(62, 34, 0), '遗址鸟瞰（李安敦导览图视角）')

# ---------- 灯光、天空与渲染 ----------
sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); link(sun)
sun.data.energy = 4.2; sun.data.angle = math.radians(1.5)
sun_pos = Vector((-math.sin(math.radians(45)) * math.cos(math.radians(36)), -math.cos(math.radians(45)) * math.cos(math.radians(36)), math.sin(math.radians(36))))
sun.rotation_euler = (-sun_pos).to_track_quat('-Z', 'Y').to_euler()
world = bpy.data.worlds.new('sky'); scene.world = world
try: world.use_nodes = True
except AttributeError: pass
nt = world.node_tree
sky = nt.nodes.new('ShaderNodeTexSky'); sky.sky_type = 'MULTIPLE_SCATTERING'
sky.sun_elevation = math.radians(36); sky.sun_rotation = math.radians(225)
try: sky.sun_disc = False
except AttributeError: pass
nt.links.new(sky.outputs['Color'], nt.nodes['Background'].inputs['Color'])
nt.nodes['Background'].inputs['Strength'].default_value = .35
scene.render.engine = 'BLENDER_EEVEE'
scene.eevee.taa_render_samples = 48
for attr, val in (('use_shadows', True), ('use_raytracing', True), ('fast_gi_method', 'GLOBAL_ILLUMINATION')):
    try: setattr(scene.eevee, attr, val)
    except (AttributeError, TypeError): pass
scene.render.resolution_x, scene.render.resolution_y = 1600, 1000
scene.view_settings.view_transform = 'AgX'; scene.view_settings.look = 'AgX - Medium High Contrast'
mist = world.mist_settings; mist.start, mist.depth = 150, 1400
cam = link(bpy.data.objects.new('cam', bpy.data.cameras.new('cam'))); scene.camera = cam
cam.data.clip_start = .1; cam.data.clip_end = 6000


def shot(path, eye: Vector, look: Vector, lens=28, ortho=None):
    cam.data.type = 'ORTHO' if ortho else 'PERSP'
    if ortho: cam.data.ortho_scale = ortho
    cam.data.lens = lens
    cam.location = eye
    cam.rotation_euler = (0, 0, 0) if ortho else (look - eye).to_track_quat('-Z', 'Y').to_euler()  # 俯视北向朝上
    scene.render.filepath = str(out / path); bpy.ops.render.render(write_still=True)


def st(sid):
    s = stations[sid]; e, t = s['eye'], s['target']
    return Vector((e[0], -e[2], e[1])), Vector((t[0], -t[2], t[1]))


views = []
for path, label, (eye, look), kw in (
        ('outputs/assembled.png', '遗址鸟瞰（李安敦导览图视角）', st('ENV'), {'lens': 32}),
        ('outputs/entrance.png', '遗址入口 · 双阙与石狮', st('QUE-W'), {'lens': 22}),
        ('outputs/steles.png', '碑林前面 · 远望武梁祠', st('st-stele'), {'lens': 26}),
        ('outputs/front-shrine.png', '前石室墓垣', st('st-fs'), {'lens': 22}),
        ('outputs/left-shrine.png', '左石室墓垣', st('st-ls'), {'lens': 22}),
        ('outputs/plan.png', '俯视布局（上北）', (PLAN + Vector((0, 0, 400)), PLAN), {'ortho': 185})):
    shot(path, eye, look, **kw); views.append({'path': path, 'label': label})
# 补全标示：补全件着橙色，与前端一致
fill_objs = [o for o in bpy.data.objects if o.type == 'MESH' and 'fillId' in o and o.get('fillTint', 1)]
saved = {o.name: [s.material for s in o.material_slots] for o in fill_objs}
for o in fill_objs:
    for s in o.material_slots: s.material = M_FILL_MARK
shot('outputs/completion-marked.png', *st('ENV'), lens=32); views.append({'path': 'outputs/completion-marked.png', 'label': '补全标示（橙色）'})
for o in fill_objs:
    for s, m in zip(o.material_slots, saved[o.name]): s.material = m

bpy.ops.wm.save_as_mainfile(filepath=str(out / 'outputs/site.blend'))

# ---------- 导出：实存与环境 / 补全 ----------
all_fill = set(site_fill + shrine_fill_objs)
for o in list(all_fill):   # 补全件导出前去掉父级、保留世界位置
    mw = o.matrix_world.copy(); o.parent = None; o.matrix_world = mw
for o in list(bpy.data.objects):
    if o.type == 'EMPTY' and (o.name.endswith('·补全') or o.name.endswith('柏')): bpy.data.objects.remove(o)
bpy.ops.object.select_all(action='DESELECT')
for o in bpy.data.objects:
    if o.type in ('MESH', 'EMPTY') and o not in all_fill: o.select_set(True)
common = dict(export_format='GLB', export_extras=True, export_yup=True, use_selection=True, export_image_format='JPEG', export_jpeg_quality=82, export_vertex_color='MATERIAL')
bpy.ops.export_scene.gltf(filepath=str(out / 'outputs/site.glb'), **common)
bpy.ops.object.select_all(action='DESELECT')
for o in all_fill: o.select_set(True)
bpy.ops.export_scene.gltf(filepath=str(out / 'outputs/completion/site.glb'), **common)

layout['stations'] = stations
layout['barbieriLow'] = {
    'viewer': 'https://barbierilow.faculty.history.ucsb.edu/Research/WuzhaishanRemasteredChinese/index.htm',
    'nodes': ['遗址入口', '碑林前面', '武梁祠前面', '武梁祠', '二号祠堂', '一号祠堂', 'InFrontFS', 'InFrontLS'],
    'readings': ['入口全景：双阙夹门槛，石狮在阙外侧前方；阙后远处三碑、再远为封土与柏林。',
                 '碑林前面：三碑横列于中轴，正后方远处为武梁祠及其后的大封土，左前方远处两处柏林封土。',
                 '武梁祠前面：武梁祠独立，正后方（向入口）依次为三碑、双阙。',
                 'InFrontFS／InFrontLS：祠背倚植柏圆形封土，两侧接出瓦顶石墓垣；自左石室前看，前石室在正左方，大封土在右后方。'],
    'departures': ['李安敦把大封土放在中轴上；蒋英炬、吴文祺实测一号墓在东阙方位 129.6°（较中轴偏东约 13°），本场景取李安敦布局、距离取实测 68.5 米。',
                   '前石室、左石室封土与墓垣尺度、两祠间距为读图估计，非实测。']}
(out / 'evidence/site-layout.json').write_text(json.dumps({'layout': layout, 'parts': parts, 'fills': fills_meta, 'views': views}, ensure_ascii=False, indent=1, default=list), 'utf-8')
print('SITE DONE', layout['check'])
