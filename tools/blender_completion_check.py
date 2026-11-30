"""Blender 5.2：把方案 GLB 与补全 GLB 一起渲染，核查补全件位置（轴测、东侧、正视）。

blender -b --factory-startup --python tools/blender_completion_check.py -- <工程目录> <方案场景.glb> <补全.glb> <输出前缀>
"""
import sys
from math import radians
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index('--') + 1:]
case, scene_glb, fill_glb, prefix = Path(args[0]), args[1], args[2], args[3]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(case / scene_glb))
before = set(bpy.data.objects)
bpy.ops.import_scene.gltf(filepath=str(case / fill_glb))
fills = [o for o in bpy.data.objects if o not in before]
# 补全件挂回所属石件：attachTo 对应同名节点
for o in fills:
    target = o.get('attachTo')
    if target and target in bpy.data.objects:
        o.parent = bpy.data.objects[target]; o.matrix_parent_inverse.identity()
    for slot in getattr(o, 'material_slots', []):
        if slot.material: slot.material.diffuse_color = (.95, .55, .2, 1)
bpy.context.view_layer.update()
scene = bpy.context.scene
scene.render.engine = 'BLENDER_WORKBENCH'
scene.display.shading.light = 'STUDIO'; scene.display.shading.color_type = 'MATERIAL'
scene.render.resolution_x, scene.render.resolution_y = 900, 640
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
center, size = (lo + hi) / 2, (hi - lo).length
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); scene.collection.objects.link(cam); scene.camera = cam
cam.data.type = 'ORTHO'; cam.data.ortho_scale = size * 1.05; cam.data.clip_end = size * 20
# Blender 坐标：glTF -Z（开口）→ Blender +Y；东 = +X
for name, d in (('iso', Vector((1.2, 1.6, .9))), ('east', Vector((1, 0, 0))), ('front', Vector((0, 1, 0)))):
    cam.location = center + d.normalized() * size * 3
    cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.render.filepath = f'{prefix}-{name}.png'
    bpy.ops.render.render(write_still=True)
print('rendered', prefix)
