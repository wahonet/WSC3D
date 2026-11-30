"""武氏墓地整体复原：根据 Blender 输出（evidence/site-layout.json、outputs/site.glb）写复原工程清单。

先运行 tools/blender_site.py，再运行本脚本。
"""
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / 'resources/authoring/reconstruction/wu-cemetery-site-r01-20261130'


def glb_json(path: Path) -> dict:
    b = path.read_bytes(); n = struct.unpack('<I', b[12:16])[0]
    return json.loads(b[20:20 + n])


def triangles_by_part(g: dict) -> dict[str, int]:
    counts: dict[str, int] = {}

    def walk(i, part):
        node = g['nodes'][i]
        part = node.get('extras', {}).get('partId', part)
        if 'mesh' in node and part:
            for p in g['meshes'][node['mesh']]['primitives']:
                acc = g['accessors'][p['indices']] if 'indices' in p else g['accessors'][p['attributes']['POSITION']]
                counts[part] = counts.get(part, 0) + acc['count'] // 3
        for c in node.get('children', []): walk(c, part)
    for i in g['scenes'][g.get('scene', 0)]['nodes']: walk(i, None)
    return counts


layout = json.loads((CASE / 'evidence/site-layout.json').read_text('utf-8'))
scene = CASE / 'outputs/site.glb'
tris = triangles_by_part(glb_json(scene))
colors = {'monument': '#b9925e', 'shrine': '#7ab2c8', 'tomb': '#a2876a', 'ground': '#8f9a72'}
notes = {
    'QUE-W': '原地实存。子阙在外侧；两阙相距 6.15 米、面向 323°。',
    'QUE-E': '原地实存。东阙现存通高 4.28 米。',
    'SHI-W': '实存，原位无记载；依李安敦复原置阙前外侧，首向外。',
    'SHI-E': '实存，原位无记载；依李安敦复原置阙前外侧，首向外。',
    '武梁祠': '用本平台“武梁祠 R01”方案及其补全；依李安敦复原独立于中轴、大封土之前。',
    '前石室': '用本平台 F-A 文献配置及其补全；依李安敦复原背倚植柏封土、两侧接墓垣，在左石室正左方。',
    '左石室': '用本平台 L-A 方案及其补全；依李安敦复原背倚植柏封土、两侧接墓垣。',
    'TOMB-1': '现存封土：长约 30、宽约 15、高 1.8–2.5 米；距东阙取实测 68.5 米，方位按李安敦布局置于中轴。',
    'ENV': '起伏草地、武翟山与远丘、阔叶树，仅作环境示意。',
}
parts = []
for p in layout['parts']:
    pid = p['id']
    parts.append({
        'id': pid, 'name': p['name'], 'historicalName': p['status'], 'color': colors.get(p['kind'], '#999999'),
        'kind': 'site-' + p['kind'], 'group': p['kind'], 'sourceFile': 'outputs/site.glb', 'sourceSha256': '',
        'triangles': tris.get(pid, 0), 'previewTriangles': tris.get(pid, 0), 'vertices': 0,
        'registrySizeCm': [], 'explodeGltf': [0, 0, 0], 'note': notes.get(pid, ''), 'evidence': p['evidence'],
    })
sources = [
    {'id': 'jiang2014-23', 'title': '蒋英炬、吴文祺《汉代武氏墓群石刻研究》（2014）', 'locator': 'PDF物理页 23–24', 'claim': '双阙面向 323°，相距 6.15 米；门槛石 5.70×0.55×0.20 米横铺两阙间。', 'url': '/#section=library&scope=core&lib=books&doc=1&pg=23', 'image': ''},
    {'id': 'jiang2014-29', 'title': '同书 石狮', 'locator': 'PDF物理页 29', 'claim': '石狮与石阙同时雕造（147 年）；出土情况无记载。', 'url': '/#section=library&scope=core&lib=books&doc=1&pg=29', 'image': ''},
    {'id': 'jiang2014-78', 'title': '同书 祠堂方向', 'locator': 'PDF物理页 78', 'claim': '双阙原地存在，祠堂方向与之一致，基本朝北（北偏西约 37°）。', 'url': '/#section=library&scope=core&lib=books&doc=1&pg=78', 'image': ''},
    {'id': 'jiang2014-194', 'title': '同书 一号墓、二号墓', 'locator': 'PDF物理页 194、199', 'claim': '一号墓距东阙 68.5 米，封土 30×15 米、高 1.8–2.5 米；二号墓在其西南 30.5 米、距东阙 68.2 米，封土已无。', 'url': '/#section=library&scope=core&lib=books&doc=1&pg=194', 'image': ''},
    {'id': 'barbieri-low-2019', 'title': '李安敦（Anthony Barbieri-Low）《武翟山遗址实景复原》v2.0（2019）', 'locator': '全景节点：遗址入口、碑林前面、武梁祠前面、InFrontFS、InFrontLS', 'claim': '布局：双阙夹门槛、石狮在阙前外侧；阙后三碑横列；武梁祠独立于大封土前；前石室、左石室各背倚植柏封土并接墓垣，位于中轴左后方。本场景按此布局搭建。', 'url': 'https://barbierilow.faculty.history.ucsb.edu/Research/WuzhaishanRemasteredChinese/index.htm', 'image': ''},
]
findings = [
    {'level': 'layout', 'title': '布局取自李安敦复原', 'text': '读其全景节点与导览图：入口双阙→阙后三碑→武梁祠与大封土在中轴；左石室、前石室在中轴左后方，各背倚植柏封土、接墓垣。距离按读图估计，再以实测尺度校正。'},
    {'level': 'measured', 'title': '有实测依据的部分', 'text': '双阙方位 323° 与间距 6.15 米、门槛石尺寸、一号墓封土尺度及其距东阙 68.5 米。'},
    {'level': 'departure', 'title': '与实测不一致处', 'text': '实测一号墓在东阙方位 129.6°，较中轴偏东约 13°；李安敦布局置于中轴，本场景从李。实测的二号墓（封土已无）李安敦未表现，本场景亦不表现。'},
    {'level': 'provisional', 'title': '推测部分', 'text': '前石室、左石室的封土与墓垣、三碑（除武斑碑外碑名暂拟）、石狮位置、树木与远山。'},
    {'level': 'scope', 'title': '场景精简', 'text': '各祠石件在本场景中减面至约 6 千面、贴图 768 像素，仅用于整体观看；细部请回到各祠复原工程。'},
]
completion_file = 'outputs/completion/site.glb'
views = layout['views']
published = ['WORKLOG.md', 'manifest.json', 'outputs/site.glb', 'outputs/site.blend', completion_file,
             'evidence/site-layout.json', 'evidence/validation.json'] + [v['path'] for v in views]
(CASE / 'evidence/validation.json').write_text(json.dumps({'distanceChecksMeters': layout['layout']['check'], 'trianglesByPart': tris}, ensure_ascii=False, indent=2), 'utf-8')
glb = scene.read_bytes()
manifest = {
    'schemaVersion': 1, 'id': CASE.name, 'kind': 'site', 'title': '武氏墓地 · 整体复原（李安敦布局）', 'version': 'S02', 'date': '2026-11-30',
    'status': '布局依李安敦复原，待审核', 'sortOrder': 30,
    'description': '按李安敦《武翟山遗址实景复原》的墓地布局，用本平台三维模型在 Blender 中重建：双阙、石狮、三碑、武梁祠与大封土、前石室与左石室墓冢墓垣、草地与武翟山。',
    'sceneFile': 'outputs/site.glb', 'sceneBytes': len(glb), 'sceneSha256': hashlib.sha256(glb).hexdigest(),
    'blendFile': 'outputs/site.blend', 'worklogFile': 'WORKLOG.md', 'previewFile': 'outputs/assembled.png',
    'directory': str(CASE.relative_to(ROOT)).replace('\\', '/'),
    'scaleNote': '米；双阙、石狮为米制实景模型，祠堂按登记尺寸换算。', 'unitLabel': '米', 'barbieriLow': layout['layout'].get('barbieriLow'),
    'coordinateNote': 'glTF：X＝东、Y＝上、-Z＝北；原点为两阙中点。未作经纬度配准。',
    'parts': parts, 'sources': sources, 'findings': findings, 'parameters': {},
    'grid': {'size': 160, 'divisions': 32}, 'stations': layout['layout']['stations'], 'views': views,
    'completion': {'file': completion_file, 'bytes': (CASE / completion_file).stat().st_size, 'fills': layout['fills']},
    'publishedFiles': sorted(published),
}
(CASE / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf-8')
print('site manifest', len(parts), 'parts', tris)
