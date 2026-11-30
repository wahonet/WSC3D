import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { reconstructionFile, type ReconstructionCase, type ReconstructionCompletion } from '../../lib/reconstruction'

export type ReconstructionView = 'iso' | 'front' | 'east' | 'plan' | 'focus' | 'inside'
/** photo 扫描实拍贴图；rubbing 配准后的馆藏拓片投影到画像面；colored 构件分色 */
export type ReconstructionSurface = 'photo' | 'rubbing' | 'colored'
type Props = {
  data: ReconstructionCase; visible: string[]; exploded: number; surface: ReconstructionSurface;
  selected: string; cut: number | null; grid: boolean;
  view: { name: ReconstructionView; revision: number }; onSelect: (id: string) => void;
  transforms?: Record<string, number[]>;
  /** 补全构件 GLB；complete 为真时叠加显示 */
  completion?: ReconstructionCompletion; complete?: boolean;
}
type Controls = { update: (props: Props) => void; view: (name: ReconstructionView, selected: string) => void }

function disposeTree(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>(), materials = new Set<THREE.Material>(), textures = new Set<THREE.Texture>()
  root.traverse(object => {
    if (!(object instanceof THREE.Mesh || object instanceof THREE.LineSegments)) return
    geometries.add(object.geometry)
    for (const mat of Array.isArray(object.material) ? object.material : [object.material]) {
      materials.add(mat)
      Object.values(mat).forEach(value => { if (value instanceof THREE.Texture) textures.add(value) })
    }
  })
  textures.forEach(t => { t.dispose(); if (typeof ImageBitmap !== 'undefined' && t.image instanceof ImageBitmap) t.image.close() })
  materials.forEach(m => m.dispose()); geometries.forEach(g => g.dispose())
}

const STONE = new THREE.Color(0x8c877d)
/** 补全件统一着橙色并描深橙边，与实存扫描石件（灰褐）一眼可分；带贴图的环境补全（封土、墓垣）保留纹理、整体染橙 */
export const FILL_HEX = '#e8912e'
const FILL_MATERIAL = (map: THREE.Texture | null = null) => new THREE.MeshStandardMaterial({ color: map ? 0xffb066 : FILL_HEX, map, roughness: .9, metalness: 0, side: THREE.DoubleSide, emissive: 0x7a3300, emissiveIntensity: map ? .12 : .22 })
const FILL_EDGES = () => new THREE.LineBasicMaterial({ color: 0xb34700, transparent: true, opacity: .85 })
/** 只按实存网格（不含挂在石件下的补全件）求世界包围盒 */
function meshBounds(root: THREE.Object3D) {
  const box = new THREE.Box3(), part = new THREE.Box3()
  root.traverse(o => {
    if (!(o instanceof THREE.Mesh) || o.userData.fillId) return
    if (!o.geometry.boundingBox) o.geometry.computeBoundingBox()
    box.union(part.copy(o.geometry.boundingBox!).applyMatrix4(o.matrixWorld))
  })
  return box
}
/** 遗址场景天空：顶部蓝、地平线泛白 */
function skyTexture() {
  const canvas = document.createElement('canvas'); canvas.width = 2; canvas.height = 256
  const ctx = canvas.getContext('2d')!, g = ctx.createLinearGradient(0, 0, 0, 256)
  g.addColorStop(0, '#6f97c4'); g.addColorStop(.45, '#a9c2da'); g.addColorStop(.5, '#d9dfe0'); g.addColorStop(1, '#c9cdbf')
  ctx.fillStyle = g; ctx.fillRect(0, 0, 2, 256)
  const texture = new THREE.CanvasTexture(canvas); texture.colorSpace = THREE.SRGBColorSpace
  return texture
}
const HORIZON = 0xd3d9d9
/**
 * 拓片投影材质：第二套 UV 由石件原网格坐标的画像面外框（XY）生成；
 * 画像面以外（侧面、背面）以 rubbingMask 过渡为素石色，避免拓片被拉伸。
 */
function rubbingMaterial(map: THREE.Texture | null) {
  const mat = new THREE.MeshStandardMaterial({ color: 0xbdbab4, roughness: .92, metalness: 0, side: THREE.DoubleSide, map })
  mat.onBeforeCompile = shader => {
    shader.uniforms.stone = { value: STONE }
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nattribute float rubbingMask;\nvarying float vRubbingMask;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvRubbingMask = rubbingMask;')
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform vec3 stone;\nvarying float vRubbingMask;')
      .replace('#include <map_fragment>', map
        ? 'vec4 rubTexel = texture2D( map, vMapUv );\ndiffuseColor.rgb *= mix( stone, rubTexel.rgb, vRubbingMask );'
        : 'diffuseColor.rgb *= stone;')
  }
  mat.customProgramCacheKey = () => map ? 'rubbing' : 'rubbing-plain'
  return mat
}

/** 为一件石件的全部网格写入 uv1 / rubbingMask（坐标取石件节点之下的原网格空间） */
function prepareRubbingGeometry(group: THREE.Object3D, rubbing?: { face: '+z' | '-z'; bboxXY: number[] }) {
  group.updateMatrixWorld(true)
  const inverse = group.matrixWorld.clone().invert(), point = new THREE.Vector3(), normal = new THREE.Vector3()
  group.traverse(object => {
    if (!(object instanceof THREE.Mesh)) return
    const geometry = object.geometry as THREE.BufferGeometry, position = geometry.getAttribute('position')
    if (geometry.getAttribute('rubbingMask')) return
    if (!geometry.getAttribute('normal')) geometry.computeVertexNormals()
    const normals = geometry.getAttribute('normal'), relative = inverse.clone().multiply(object.matrixWorld)
    const normalMatrix = new THREE.Matrix3().getNormalMatrix(relative)
    const uv = new Float32Array(position.count * 2), mask = new Float32Array(position.count)
    if (rubbing) {
      const [x0, y0, x1, y1] = rubbing.bboxXY, sign = rubbing.face === '+z' ? 1 : -1
      for (let i = 0; i < position.count; i++) {
        point.fromBufferAttribute(position, i).applyMatrix4(relative)
        normal.fromBufferAttribute(normals, i).applyMatrix3(normalMatrix).normalize()
        uv[i * 2] = sign > 0 ? (point.x - x0) / (x1 - x0) : (x1 - point.x) / (x1 - x0)
        uv[i * 2 + 1] = (point.y - y0) / (y1 - y0)
        mask[i] = THREE.MathUtils.smoothstep(normal.z * sign, .25, .6)
      }
    }
    geometry.setAttribute('uv1', new THREE.BufferAttribute(uv, 2))
    geometry.setAttribute('rubbingMask', new THREE.BufferAttribute(mask, 1))
  })
}

export default function ReconstructionViewer(props: Props) {
  const hostRef = useRef<HTMLDivElement>(null), controlsRef = useRef<Controls | null>(null), latest = useRef(props)
  latest.current = props
  const [state, setState] = useState('正在载入构件…'), [error, setError] = useState(''), [retry, setRetry] = useState(0)
  const { data } = props
  useEffect(() => {
    const host = hostRef.current!
    let disposed = false, raf = 0, root: THREE.Group | null = null, lost = false
    const abort = new AbortController()
    setState('正在载入构件…'); setError('')
    let renderer: THREE.WebGLRenderer
    try { renderer = new THREE.WebGLRenderer({ antialias: true }) }
    catch { setError('当前浏览器无法创建三维画布，可先查看下方保存的视图。'); return }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5))
    renderer.outputColorSpace = THREE.SRGBColorSpace
    const site = data.kind === 'site'
    renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = site ? 1.15 : 1.3
    renderer.localClippingEnabled = true
    renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap
    renderer.domElement.setAttribute('aria-label', '复原三维画布：拖动旋转，滚轮缩放，点击选择构件')
    host.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    // 观察视图用真实透视（人眼／相机成像），不用正交投影
    const persp = new THREE.PerspectiveCamera(32, 1, .01, 100)
    // 机位／祠内视角：人眼位置原地环视（参照李安敦复原的全景机位），视角更广
    const eye = new THREE.PerspectiveCamera(68, 1, .005, site ? 6000 : 200)
    let camera: THREE.PerspectiveCamera = persp
    const orbit = new OrbitControls(camera, renderer.domElement)
    orbit.enableDamping = true; orbit.dampingFactor = .12; orbit.screenSpacePanning = true
    const draw = () => { raf = 0; if (disposed || lost) return; orbit.update(); renderer.render(scene, camera) }
    const invalidate = () => { if (!disposed && !lost && !raf) raf = requestAnimationFrame(draw) }
    orbit.addEventListener('change', invalidate)
    scene.add(site ? new THREE.HemisphereLight(0xdbe8f5, 0x7a7350, 1.8) : new THREE.HemisphereLight(0xfff3df, 0x8a969c, 2.4))
    // 主光投影：遗址为西南斜阳，单祠为前上方光；投影范围在载入后按模型包围盒设置
    const key = new THREE.DirectionalLight(0xfff1dc, site ? 3.6 : 2.8)
    const sunDir = site ? new THREE.Vector3(-.5, .62, .6).normalize() : new THREE.Vector3(3, 6, -4).normalize()
    key.position.copy(sunDir); key.castShadow = true; key.shadow.mapSize.set(4096, 4096); scene.add(key, key.target)
    const fill = new THREE.DirectionalLight(0xe3ebff, site ? .45 : 1.7); fill.position.set(-4, 3, 3); scene.add(fill)
    const fitShadow = (box: THREE.Box3) => {
      const center = box.getCenter(new THREE.Vector3()), radius = Math.max(.5, box.getSize(new THREE.Vector3()).length() / 2)
      key.target.position.copy(center); key.position.copy(center).addScaledVector(sunDir, radius * 2)
      const cam = key.shadow.camera; cam.left = cam.bottom = -radius; cam.right = cam.top = radius; cam.near = radius * .2; cam.far = radius * 4
      cam.updateProjectionMatrix(); key.shadow.bias = -.0004; key.shadow.normalBias = radius * .0015
    }
    if (site) scene.fog = new THREE.Fog(HORIZON, 380, 2800)
    const gridSize = data.grid?.size ?? (data.parts.some(p => p.group === 'residual') ? 18 : 8)
    const grid = new THREE.GridHelper(gridSize, data.grid?.divisions ?? gridSize * 2, 0x8f8171, 0x5a5750); grid.position.y = -.012; scene.add(grid)
    const cutPlane = new THREE.Plane(new THREE.Vector3(0, -1, 0), 1.2)
    const groups = new Map<string, THREE.Object3D>(), origins = new Map<string, THREE.Vector3>()
    // 构件分解：按当前方案中各石件相对整体中心的方位外推（不再用手写方向，换方案也不会相互挤压）
    let explodeCache: { transforms?: Record<string, number[]>; offsets: Map<string, THREE.Vector3> } | null = null
    const mats: { partId: string; mat: THREE.MeshStandardMaterial; map: THREE.Texture | null; color: THREE.Color; mesh: THREE.Mesh; index: number }[] = []
    // 拓片贴图与材质按需载入：首次切到“拓片”时才请求
    const rubbingMats = new Map<string, THREE.MeshStandardMaterial>()
    // 补全：按文件缓存一次载入结果；切换方案时摘下旧节点
    const fillSet = { file: '', nodes: [] as THREE.Object3D[], pending: '' }
    const fillRoot = new THREE.Group(); fillRoot.name = '补全'; scene.add(fillRoot)
    const clearFills = () => { fillSet.nodes.forEach(n => { n.removeFromParent(); disposeTree(n) }); fillSet.nodes = []; fillSet.file = '' }
    const syncCompletion = (p: Props) => {
      const file = p.completion?.file || ''
      if (file !== fillSet.file && fillSet.nodes.length) clearFills()
      fillSet.nodes.forEach(n => { n.visible = !!p.complete })
      if (!p.complete || !file || fillSet.file === file || fillSet.pending === file || !groups.size) return
      fillSet.pending = file
      void fetch(reconstructionFile(p.data.id, file), { signal: abort.signal }).then(r => { if (!r.ok) throw new Error(`补全构件读取失败（${r.status}）`); return r.arrayBuffer() })
        .then(buffer => new GLTFLoader().parseAsync(buffer, ''))
        .then(gltf => {
          if (disposed || latest.current.completion?.file !== file) { disposeTree(gltf.scene); return }
          fillSet.pending = ''; clearFills(); fillSet.file = file
          const found: THREE.Object3D[] = []
          gltf.scene.traverse(o => { if (o.userData.fillId) found.push(o) })
          for (const node of found) {
            node.traverse(o => {
              if (!(o instanceof THREE.Mesh)) return
              o.userData.fillId = node.userData.fillId; o.castShadow = o.receiveShadow = true
              // fillTint=0：随补全显隐但保留原材质（如补全封土上的柏树）
              if (node.userData.fillTint === 0) return
              const source = o.material as THREE.MeshStandardMaterial
              o.material = FILL_MATERIAL(source.map ?? null)
              o.add(new THREE.LineSegments(new THREE.EdgesGeometry(o.geometry, 25), FILL_EDGES()))
            })
            const parent = node.userData.attachTo ? groups.get(String(node.userData.attachTo)) : fillRoot
            if (!parent) continue
            node.removeFromParent(); parent.add(node); fillSet.nodes.push(node)
          }
          syncCompletion(latest.current); invalidate()
        })
        .catch(reason => { fillSet.pending = ''; if (!disposed && !(reason instanceof DOMException && reason.name === 'AbortError')) setError((reason as Error).message) })
    }
    const ensureRubbing = () => {
      if (rubbingMats.size || !groups.size) return
      const loader = new THREE.TextureLoader()
      groups.forEach((group, id) => {
        const info = latest.current.data.parts.find(p => p.id === id)?.rubbing
        prepareRubbingGeometry(group, info)
        const mat = rubbingMaterial(null); rubbingMats.set(id, mat)
        if (!info) return
        loader.load(reconstructionFile(latest.current.data.id, info.file), texture => {
          if (disposed) { texture.dispose(); return }
          texture.colorSpace = THREE.SRGBColorSpace; texture.channel = 1
          texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy())
          rubbingMats.set(id, rubbingMaterial(texture)); update(latest.current); mat.dispose()
        })
      })
    }
    const resize = () => {
      const w = Math.max(1, host.clientWidth), h = Math.max(1, host.clientHeight)
      renderer.setSize(w, h); persp.aspect = w / h; persp.updateProjectionMatrix()
      eye.aspect = w / h; eye.updateProjectionMatrix(); invalidate()
    }
    const frame = (name: ReconstructionView, selected: string) => {
      const bounds = new THREE.Box3()
      const focus = name === 'focus' && groups.get(selected)
      if (focus) bounds.setFromObject(focus)
      // 地形等环境件不参与取景，否则整体视图会被大片地面撑开
      else groups.forEach((g, id) => { if (g.visible && !latest.current.data.parts.find(p => p.id === id)?.kind.endsWith('ground')) bounds.expandByObject(g) })
      if (bounds.isEmpty()) bounds.setFromCenterAndSize(new THREE.Vector3(0, 1, 0), new THREE.Vector3(3, 2, 3))
      const target = bounds.getCenter(new THREE.Vector3()), size = bounds.getSize(new THREE.Vector3())
      const inside = name === 'inside'
      camera = inside ? eye : persp; orbit.object = camera
      orbit.enableZoom = !inside; orbit.enablePan = !inside; orbit.rotateSpeed = inside ? -.35 : 1
      // 机位环视时视点与目标仅隔 1 厘米，不能沿用观察视图的缩放下限（否则相机被推离机位）
      if (inside) { orbit.minDistance = 0; orbit.maxDistance = Infinity }
      const station = inside ? latest.current.data.stations?.[selected] : undefined
      if (station) {
        // 机位：人眼位置原地环视，视线朝机位目标
        const position = new THREE.Vector3(...station.eye), look = new THREE.Vector3(...station.target).sub(position).normalize()
        eye.up.set(0, 1, 0); eye.position.copy(position)
        orbit.target.copy(position).addScaledVector(look, .01); orbit.update(); resize()
        return
      }
      if (inside) {
        // 站在祠堂开口处、约半墙高，面向后壁，三壁同时入画；拖动即原地环视
        const position = new THREE.Vector3(target.x, bounds.min.y + size.y * .42, bounds.min.z + size.z * .04)
        eye.up.set(0, 1, 0); eye.position.copy(position)
        orbit.target.copy(position).add(new THREE.Vector3(0, -.0004, .01)); orbit.update(); resize()
        return
      }
      // 遗址轴测：取“鸟瞰”机位方向（李安敦导览图视角：自入口外侧望向墓地深处）
      const aerial = latest.current.data.stations?.ENV
      const directions: Record<Exclude<ReconstructionView, 'inside'>, THREE.Vector3> = {
        iso: aerial ? new THREE.Vector3(...aerial.eye).sub(new THREE.Vector3(...aerial.target)).normalize().add(new THREE.Vector3(0, .25, 0)) : new THREE.Vector3(3.4, 2.2, -5), front: new THREE.Vector3(0, 0, -1),
        east: new THREE.Vector3(1, 0, 0), plan: new THREE.Vector3(0, 1, .00001), focus: camera.position.clone().sub(orbit.target),
      }
      camera.up.set(0, 1, 0); if (name === 'plan') camera.up.set(0, 0, -1)
      const dir = directions[name].normalize()
      const right = new THREE.Vector3().crossVectors(camera.up, dir).normalize(), up = new THREE.Vector3().crossVectors(dir, right).normalize()
      const aspect = Math.max(1, host.clientWidth) / Math.max(1, host.clientHeight)
      const projectedWidth = Math.abs(right.x) * size.x + Math.abs(right.y) * size.y + Math.abs(right.z) * size.z
      const projectedHeight = Math.abs(up.x) * size.x + Math.abs(up.y) * size.y + Math.abs(up.z) * size.z
      const depth = Math.abs(dir.x) * size.x + Math.abs(dir.y) * size.y + Math.abs(dir.z) * size.z
      // 透视取景：按竖直视角把投影高宽装进画面，再退半个进深
      const half = Math.tan(THREE.MathUtils.degToRad(persp.fov / 2))
      const distance = Math.max(.6, projectedHeight, projectedWidth / aspect) * 1.12 / 2 / half + depth / 2
      persp.near = Math.max(.005, distance / 300); persp.far = site ? Math.max(6000, distance * 40) : distance * 40; persp.updateProjectionMatrix()
      orbit.minDistance = distance * .03; orbit.maxDistance = distance * (site ? 6 : 8)
      camera.position.copy(target).addScaledVector(dir, distance); orbit.target.copy(target); orbit.update(); resize()
    }
    const basePose = (p: Props, g: THREE.Object3D, id: string) => {
      const transform = p.transforms?.[id]
      if (transform) new THREE.Matrix4().fromArray(transform).decompose(g.position, g.quaternion, g.scale)
      else g.position.copy(origins.get(id)!)
    }
    const explodeOffsets = (p: Props) => {
      if (explodeCache && explodeCache.transforms === p.transforms) return explodeCache.offsets
      const centers = new Map<string, THREE.Vector3>(), sizes = new Map<string, THREE.Vector3>(), all = new THREE.Box3()
      groups.forEach((g, id) => { basePose(p, g, id) })
      root?.updateMatrixWorld(true)
      groups.forEach((g, id) => {
        const box = meshBounds(g); if (box.isEmpty()) return
        centers.set(id, box.getCenter(new THREE.Vector3())); sizes.set(id, box.getSize(new THREE.Vector3())); all.union(box)
      })
      const center = all.getCenter(new THREE.Vector3()), extent = all.getSize(new THREE.Vector3())
      const offsets = new Map<string, THREE.Vector3>()
      groups.forEach((g, id) => {
        const c = centers.get(id); if (!c) return
        const part = p.data.parts.find(part => part.id === id)!
        // 水平方向按相对整体中心外推（以整体尺度归一，靠中线的石件也有最小位移），屋顶石另向上抬
        const off = c.clone().sub(center); off.y = Math.max(0, off.y) * .6
        const horizontal = new THREE.Vector2(off.x / Math.max(.01, extent.x), off.z / Math.max(.01, extent.z))
        if (horizontal.length() < .08) horizontal.set(0, off.z >= 0 ? .08 : -.08)
        off.x = horizontal.x * extent.x * 1.1; off.z = horizontal.y * extent.z * 1.1
        if (part.kind === 'roof') off.y += extent.y * .55 + (sizes.get(id)?.y ?? 0)
        // 世界位移换回父节点坐标（父节点可能带缩放、旋转）
        const parent = g.parent!, a = parent.worldToLocal(c.clone()), b = parent.worldToLocal(c.clone().add(off))
        offsets.set(id, b.sub(a))
      })
      explodeCache = { transforms: p.transforms, offsets }
      return offsets
    }
    const update = (p: Props) => {
      const offsets = p.exploded > 0 ? explodeOffsets(p) : null
      groups.forEach((g, id) => {
        g.visible = p.visible.includes(id)
        basePose(p, g, id)
        const off = offsets?.get(id); if (off) g.position.addScaledVector(off, p.exploded)
        g.updateMatrixWorld(true)
      })
      if (p.surface === 'rubbing') ensureRubbing()
      for (const item of mats) {
        const part = p.data.parts.find(part => part.id === item.partId)!
        const colored = p.surface === 'colored'
        const map = colored ? null : item.map
        if (item.mat.map !== map) { item.mat.map = map; item.mat.needsUpdate = true }
        item.mat.color.copy(colored ? new THREE.Color(part.color) : item.color)
        const shown = (p.surface === 'rubbing' && rubbingMats.get(item.partId)) || item.mat
        shown.emissive.set(part.id === p.selected ? part.color : '#000000')
        shown.emissiveIntensity = part.id === p.selected ? .13 : 0
        if (item.index < 0) item.mesh.material = shown
        else (item.mesh.material as THREE.Material[])[item.index] = shown
      }
      syncCompletion(p)
      grid.visible = p.grid
      cutPlane.constant = p.cut ?? 10; renderer.clippingPlanes = p.cut === null ? [] : [cutPlane]
      invalidate()
    }
    const sky = site ? skyTexture() : null
    const updateTheme = () => {
      scene.background = sky ?? new THREE.Color(getComputedStyle(document.documentElement).getPropertyValue('--viewport').trim() || '#121110')
      invalidate()
    }
    const observer = new ResizeObserver(resize); observer.observe(host)
    const themeObserver = new MutationObserver(updateTheme); themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    updateTheme(); resize()
    const onLost = (event: Event) => { event.preventDefault(); lost = true; cancelAnimationFrame(raf); raf = 0; setError('三维画布已被浏览器回收，请重新载入。') }
    renderer.domElement.addEventListener('webglcontextlost', onLost)
    const raycaster = new THREE.Raycaster(); let pointerStart = [0, 0]
    const onDown = (event: PointerEvent) => { pointerStart = [event.clientX, event.clientY] }
    const onUp = (event: PointerEvent) => {
      if (!root || event.button !== 0 || Math.hypot(event.clientX - pointerStart[0], event.clientY - pointerStart[1]) > 5) return
      const rect = renderer.domElement.getBoundingClientRect()
      raycaster.setFromCamera(new THREE.Vector2((event.clientX - rect.left) / rect.width * 2 - 1, -(event.clientY - rect.top) / rect.height * 2 + 1), camera)
      for (const hit of raycaster.intersectObject(root, true)) {
        if (latest.current.cut !== null && hit.point.y > latest.current.cut) continue
        let obj: THREE.Object3D | null = hit.object, id = '', shown = true
        while (obj) { shown &&= obj.visible; if (obj.userData.partId) id = String(obj.userData.partId); obj = obj.parent }
        if (shown && id) { latest.current.onSelect(id); return }
      }
    }
    renderer.domElement.addEventListener('pointerdown', onDown); renderer.domElement.addEventListener('pointerup', onUp)
    controlsRef.current = { update, view: frame }
    void (async () => {
      try {
        const response = await fetch(reconstructionFile(data.id, data.sceneFile), { signal: abort.signal })
        if (!response.ok) throw new Error(response.status === 401 ? '登录已过期，请重新进入工作台。' : `模型文件读取失败（${response.status}）`)
        const reader = response.body?.getReader(), chunks: Uint8Array[] = []; let loaded = 0
        if (!reader) throw new Error('浏览器无法读取模型文件')
        while (true) {
          const { done, value } = await reader.read(); if (done) break
          chunks.push(value); loaded += value.length
          if (!disposed) setState(`载入 ${data.parts.length} 件构件 · ${Math.min(100, Math.round(loaded / data.sceneBytes * 100))}%`)
        }
        if (disposed) return
        setState('正在解析模型与贴图…')
        const buffer = new Uint8Array(loaded); let offset = 0
        for (const chunk of chunks) { buffer.set(chunk, offset); offset += chunk.length }
        const gltf = await new GLTFLoader().parseAsync(buffer.buffer, '')
        if (disposed) { disposeTree(gltf.scene); return }
        root = gltf.scene
        root.traverse(object => {
          if (object.userData.partId) { const id = String(object.userData.partId); groups.set(id, object); origins.set(id, object.position.clone()) }
        })
        if (data.parts.some(p => !groups.has(p.id))) throw new Error('模型构件与研究清单不一致')
        groups.forEach((group, partId) => group.traverse(object => {
          if (!(object instanceof THREE.Mesh)) return
          const materials = Array.isArray(object.material) ? object.material : [object.material]
          for (const mat of materials) if (mat instanceof THREE.MeshStandardMaterial) {
            mats.push({ partId, mat, map: mat.map, color: mat.color.clone(), mesh: object, index: Array.isArray(object.material) ? object.material.indexOf(mat) : -1 })
            mat.map && (mat.map.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy()))
            mat.side = THREE.DoubleSide
          }
          object.castShadow = true; object.receiveShadow = true
        }))
        root.updateMatrixWorld(true)
        const shadowBox = new THREE.Box3()
        groups.forEach((g, id) => { if (!data.parts.find(p => p.id === id)?.kind.endsWith('ground')) shadowBox.union(meshBounds(g)) })
        if (!shadowBox.isEmpty()) fitShadow(shadowBox.expandByScalar(shadowBox.getSize(new THREE.Vector3()).length() * .08))
        scene.add(root); update(latest.current); frame(latest.current.view.name, latest.current.selected); invalidate(); setState('')
      } catch (reason) {
        if (!disposed && !(reason instanceof DOMException && reason.name === 'AbortError')) setError((reason as Error).message || '模型载入失败')
      }
    })()
    return () => {
      disposed = true; abort.abort(); controlsRef.current = null; cancelAnimationFrame(raf)
      observer.disconnect(); themeObserver.disconnect(); orbit.removeEventListener('change', invalidate); orbit.dispose()
      renderer.domElement.removeEventListener('webglcontextlost', onLost)
      renderer.domElement.removeEventListener('pointerdown', onDown); renderer.domElement.removeEventListener('pointerup', onUp)
      // Map-free color mode still owns the original textures.
      clearFills()
      mats.forEach(item => { item.mat.map = item.map; if (item.index < 0) item.mesh.material = item.mat; else (item.mesh.material as THREE.Material[])[item.index] = item.mat })
      rubbingMats.forEach(mat => { mat.map?.dispose(); mat.dispose() })
      if (root && !root.parent) disposeTree(root)
      sky?.dispose(); disposeTree(scene); renderer.dispose(); renderer.forceContextLoss(); renderer.domElement.remove()
    }
  }, [data.id, data.sceneFile, data.sceneBytes, retry])
  useEffect(() => { controlsRef.current?.update(props) }, [props.visible, props.exploded, props.surface, props.selected, props.cut, props.grid, props.transforms, props.complete, props.completion])
  useEffect(() => { controlsRef.current?.view(props.view.name, props.selected) }, [props.view])
  return <div className="rc-viewer">
    <div className="rc-canvas" ref={hostRef} />
    {(state || error) && <div className="rc-loading"><img src={reconstructionFile(data.id, data.previewFile)} alt="首次配置保存视图" /><div role={error ? 'alert' : 'status'}><span>{error || state}</span>{error && <button onClick={() => setRetry(n => n + 1)}>重新载入</button>}</div></div>}
    <div className="rc-viewport-label"><span>{props.exploded > 0 ? '构件分解' : '组合查看'}</span><small>{props.view.name === 'inside' ? (data.stations?.[props.selected]?.label ?? '祠内人眼视角') : '透视视图'} · {data.parts.length} 件现存模型{props.surface === 'rubbing' ? ` · 拓片贴合 ${data.parts.filter(p => p.rubbing).length} 件` : ''}{props.complete && props.completion ? ` · 补全 ${props.completion.fills.length} 件（橙色）` : ''}</small></div>
    <div className="rc-viewport-footer"><span>{props.view.name === 'inside' ? '拖动原地环视 · 点击石件查看依据' : '拖动旋转 · 滚轮缩放 · 右键平移 · 点击石件查看依据'}</span><span>{props.cut === null ? `网格 0.5 ${data.unitLabel || '工作米'}` : `水平截取 ${props.cut.toFixed(2)} ${data.unitLabel || '工作米'} · 切口未封面`}</span></div>
  </div>
}
