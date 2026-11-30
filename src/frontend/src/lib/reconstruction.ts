export type ReconstructionPart = {
  id: string; name: string; historicalName: string; color: string; kind: 'wall' | 'roof';
  sourceFile: string; sourceSha256: string; triangles: number; vertices: number;
  registrySizeCm: number[]; workingExtentsCm?: number[]; scaleMetersPerRawUnit?: number;
  translationResearchMeters?: number[]; explodeGltf: [number, number, number];
  rawExtents?: number[]; workingExtentsU?: number[]; publishedSizeCm?: (number | null)[];
  group?: string; previewTriangles?: number;
  note: string; evidence: string[];
  /** 馆藏拓片配准到扫描画像面的结果（tools/reconstruction_rubbing.py），bboxXY 为原网格坐标 */
  rubbing?: { file: string; face: '+z' | '-z'; bboxXY: number[]; ncc: number; source: string; label: string; overlay: string };
}
/** 补全：Blender 由已拼装石件推算的缺失构件（member）与残缺补形（repair，挂在 attachTo 石件下） */
export type ReconstructionFill = { id: string; name: string; kind: 'member' | 'repair'; basis: string; attachTo?: string }
export type ReconstructionCompletion = { file: string; bytes: number; fills: ReconstructionFill[] }
export type ReconstructionSummary = { id: string; title: string; version: string; date: string; status: string; description: string; sortOrder?: number }
export type ReconstructionVariant = {
  id: string; group: string; title: string; method: string; status: string; description: string;
  changes: string[]; conflicts: string[]; missing: string[]; partIds: string[];
  matricesGltf: Record<string, number[]>; sceneFile: string; fullSceneFile: string; sceneBytes: number;
  previewFile: string; downloadSceneFile?: string; views: { path: string; label: string }[];
  metrics: { label: string; value: string; unit: string }[];
  parameters: { frontPitchDegrees?: number; rearPitchDegrees?: number };
  completion?: ReconstructionCompletion;
}
export type ReconstructionDimension = {
  id: string; name: string; historicalName?: string; status: string; physicalSizeCm: number[] | null;
  rawExtents?: number[]; heightToWidth?: number; thicknessToWidth?: number; registrySizeCm?: number[];
  publishedSizeCm?: (number | null)[]; publishedNote?: string;
}
export type ReconstructionCase = ReconstructionSummary & {
  schemaVersion: number; sceneFile: string; sceneSha256: string; sceneBytes: number; blendFile: string;
  worklogFile: string; previewFile: string; directory: string; scaleNote: string; coordinateNote: string;
  parts: ReconstructionPart[];
  sources: { id: string; title: string; locator: string; claim: string; url: string; image: string }[];
  findings: { level: string; title: string; text: string }[];
  parameters: { frontPitchDegrees?: number; rearPitchDegrees?: number; ridgeUndersideReferenceMeters?: number };
  unitLabel?: string; variants?: ReconstructionVariant[]; completion?: ReconstructionCompletion;
  /** site：墓地整体场景；stations 为人视机位（glTF 坐标，参照李安敦全景复原的固定机位） */
  kind?: 'site'; grid?: { size: number; divisions: number }; views?: { path: string; label: string }[];
  stations?: Record<string, { label: string; eye: number[]; target: number[] }>; dimensionFile?: string; dimensionCsv?: string; calibrationFile?: string;
  coverage?: { requested: number; models: number; front: number; left: number; unassigned: number; missing: { id: string; name: string; reason: string }[] };
}
export function reconstructionFile(caseId: string, path: string, download = false) {
  return `/api/reconstruction/${encodeURIComponent(caseId)}/files/${path.split('/').map(encodeURIComponent).join('/')}${download ? '?download=true' : ''}`
}
