import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { ChevronDown, ChevronRight, TriangleAlert } from 'lucide-react'
import type { ViewNode } from './buildView'
import { NODE_HEIGHT, NODE_WIDTH } from './layout'
import { nodeColors } from './style'

export type GraphNodeData = ViewNode & { selected: boolean; onToggle: (id: string) => void }
export type GraphFlowNode = Node<GraphNodeData, 'graphNode'>

/** One box on the map. Folders and files can be expanded with the chevron. */
export function GraphNodeCard({ data }: NodeProps<GraphFlowNode>) {
  const { node, childCount, expanded, highlighted, findingCount, selected, onToggle } = data
  const colors = nodeColors(node)
  const expandable = childCount > 0 && node.id !== 'folder:.'
  const sublabel =
    node.type === 'folder'
      ? `${childCount} item${childCount === 1 ? '' : 's'}`
      : node.type === 'file'
        ? node.role
        : node.type.replace('_', ' ')

  return (
    <div
      style={{
        width: NODE_WIDTH,
        height: NODE_HEIGHT,
        background: colors.bg,
        borderColor: colors.border,
        borderStyle: node.type === 'unresolved' ? 'dashed' : 'solid',
        boxShadow: highlighted
          ? '0 0 0 3px #f59e0b'
          : selected
            ? '0 0 0 3px #4f46e5'
            : undefined,
      }}
      className="flex items-center gap-1.5 rounded-md border-2 px-2 text-left"
      title={node.path ?? node.label}
    >
      <Handle type="target" position={Position.Left} className="!h-1.5 !w-1.5 !min-w-0 !border-0 !bg-slate-400" />
      {expandable && (
        <button
          className="nodrag rounded p-0.5 hover:bg-black/10"
          onClick={(e) => {
            e.stopPropagation()
            onToggle(node.id)
          }}
          aria-label={expanded ? 'Collapse' : 'Expand'}
        >
          {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        </button>
      )}
      <div className="min-w-0 flex-1">
        <div className="truncate text-xs font-semibold">{node.label}</div>
        <div className="truncate text-[10px] text-slate-500">{sublabel}</div>
      </div>
      {findingCount > 0 && (
        <span className="flex items-center gap-0.5 rounded bg-amber-500 px-1 text-[10px] font-bold text-white">
          <TriangleAlert size={10} />
          {findingCount}
        </span>
      )}
      <Handle type="source" position={Position.Right} className="!h-1.5 !w-1.5 !min-w-0 !border-0 !bg-slate-400" />
    </div>
  )
}
