import type { Node, NodeProps } from '@xyflow/react'
import type { Band } from './layout'
import { LAYER_STYLES } from './style'

export type LayerBandData = Band & { count: number }
export type LayerBandNode = Node<LayerBandData, 'layerBand'>

/** The labelled background behind one layer (frontend, backend or database) of the map. */
export function LayerBand({ data }: NodeProps<LayerBandNode>) {
  const style = LAYER_STYLES[data.layer]
  return (
    <div
      className="relative rounded-xl border-2 border-dashed"
      style={{ width: data.width, height: data.height, background: style.bg, borderColor: style.border }}
    >
      <div className="absolute top-3 left-4 flex items-baseline gap-2" style={{ color: style.text }}>
        <span className="text-base font-bold tracking-wide uppercase">{style.title}</span>
        <span className="text-xs opacity-80">
          {style.tech} · {data.count} {style.unit}
          {data.count === 1 ? '' : 's'}
        </span>
      </div>
      {data.empty && (
        <div className="absolute inset-x-0 bottom-6 text-center text-xs text-slate-500">{style.empty}</div>
      )}
    </div>
  )
}
