import { ArrowUpRight } from 'lucide-react'

/** 李安敦（Anthony Barbieri-Low）武翟山遗址实景复原 v2.0 中文版 */
export const BARBIERI_LOW_VIEWER = 'https://barbierilow.faculty.history.ucsb.edu/Research/WuzhaishanRemasteredChinese/index.htm'

type Step = { name: string; then: string; now: string; action?: { label: string; run?: () => void; href?: string } }

/**
 * 李安敦的计算机复原：逐步对照其做法与本平台的新做法。
 * 每格只放一句话，详细出处见其项目页；动作按钮直接在当前三维视图中演示对应做法。
 */
type Props = { onRubbing: () => void; onInside: () => void; rubbingCount: number; onComplete?: () => void; fillCount: number; onSite?: () => void; isSite: boolean }
export default function BarbieriLowMethod({ onRubbing, onInside, rubbingCount, onComplete, fillCount, onSite, isSite }: Props) {
  const steps: Step[] = [
    { name: '测量', then: '2002 实地测绘草图，2004 GPS 定位', now: '三维扫描原网格，顶点不改动' },
    { name: '建模', then: 'Maya 理想形体，缺失部分一并补齐', now: `Blender 拼装实存石件；缺失构件按文献推算补全（${fillCount} 件）`, action: onComplete && fillCount ? { label: '补全', run: onComplete } : undefined },
    { name: '画像', then: '普林斯顿藏拓片缩放后贴到墙面', now: `馆藏 2010 拓片自动配准到扫描石面（${rubbingCount} 件核查通过）`, action: rubbingCount ? { label: '拓片贴合', run: onRubbing } : undefined },
    { name: '观看', then: '3DVista 固定机位全景与预渲染动画', now: '实时三维；机位处原地环视，也可自由转动', action: { label: isSite ? '进入机位' : '进入祠内', run: onInside } },
    { name: '环境', then: 'Vue 景观、卫星地形与墓地布局推测', now: '按其布局用 Blender 重建：双阙、三碑、三祠、墓冢与墓垣、草地远山', action: onSite && !isSite ? { label: '墓地整体', run: onSite } : { label: '现址院落', href: '/#section=scene' } },
  ]
  return <section className="rc-li" aria-label="李安敦的计算机复原">
    <header>
      <b>李安敦的计算机复原</b>
      <small>Anthony Barbieri-Low · 武翟山遗址实景复原 v2.0（2019）</small>
      <a href={BARBIERI_LOW_VIEWER} target="_blank" rel="noreferrer">原查看器<ArrowUpRight size={12} /></a>
    </header>
    <ol>{steps.map(s => <li key={s.name}>
      <h3>{s.name}</h3>
      <p className="rc-li-then"><span>李</span>{s.then}</p>
      <p className="rc-li-now"><span>今</span>{s.now}</p>
      {s.action && (s.action.href
        ? <a className="rc-li-action" href={s.action.href}>{s.action.label}<ArrowUpRight size={11} /></a>
        : <button className="rc-li-action" onClick={s.action.run}>{s.action.label}</button>)}
    </li>)}</ol>
  </section>
}
