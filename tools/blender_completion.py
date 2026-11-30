"""Blender 5.2：按 evidence/completion-spec.json 建补全构件并导出 GLB。

运行：blender -b --factory-startup --python tools/blender_completion.py -- <复原工程目录>
每个方案导出 outputs/completion/<方案>.glb，节点 extras 带 fillId / attachTo。
glTF(x, y, z) 与 Blender(x, -z, y) 互换；导出时 Blender 自动转回 Y 向上。
"""
import json
import sys
from pathlib import Path

import bmesh
import bpy

case = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
spec = json.loads((case / 'evidence/completion-spec.json').read_text('utf-8'))
out_dir = case / 'outputs/completion'
out_dir.mkdir(parents=True, exist_ok=True)


def b(p):  # glTF → Blender
    return (p[0], -p[2], p[1])


def material():
    mat = bpy.data.materials.get('补全') or bpy.data.materials.new('补全')
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = (.78, .74, .66, 1)
    bsdf.inputs['Roughness'].default_value = .9
    return mat


def hull(name, corners):
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    for c in corners: bm.verts.new(b(c))
    bmesh.ops.convex_hull(bm, input=bm.verts)
    bm.to_mesh(me); bm.free()
    return me


def extrude(name, polygons, z):
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    for poly in polygons:
        verts = [bm.verts.new(b((x, y, z[0]))) for x, y in poly]
        face = bm.faces.new(verts)
        ext = bmesh.ops.extrude_face_region(bm, geom=[face])
        moved = [e for e in ext['geom'] if isinstance(e, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, vec=(0, -(z[1] - z[0]), 0), verts=moved)  # glTF +z → Blender -y
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    return me


mat = material()
for scene_spec in spec:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mat = material()
    for fill in scene_spec['fills']:
        me = hull(fill['id'], fill['corners']) if fill['kind'] == 'member' else extrude(fill['id'], fill['polygons'], fill['z'])
        me.materials.append(mat)
        ob = bpy.data.objects.new(fill['id'], me)
        ob['fillId'] = fill['id']
        if fill.get('attachTo'): ob['attachTo'] = fill['attachTo']
        bpy.context.scene.collection.objects.link(ob)
    target = out_dir / f"{scene_spec['variant']}.glb"
    bpy.ops.export_scene.gltf(filepath=str(target), export_format='GLB', export_extras=True, export_yup=True,
                              export_apply=False, export_materials='EXPORT', use_selection=False)
    print('exported', target, len(scene_spec['fills']))
