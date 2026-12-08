import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { ChevronDown, ChevronRight, KeyRound, Link2, TriangleAlert } from 'lucide-react'
import { tableShape, type GraphNode } from '@/lib/api'
import type { ViewNode } from './buildView'
import { NODE_WIDTH, nodeHeight, TABLE_HEADER, TABLE_MAX_ROWS, TABLE_ROW } from './layout'
import { nodeColors } from './style'

export type GraphNodeData = ViewNode & {
  selected: boolean
  /** Outside the traced flow of the selected box. */
  dimmed: boolean
  onToggle: (id: string) => void
}
export type GraphFlowNode = Node<GraphNodeData, 'graphNode'>

const HANDLE = '!h-1.5 !w-1.5 !min-w-0 !border-0 !bg-slate-400'

/** One box on the map. Folders and files can be expanded with the chevron; tables list their columns. */
export function GraphNodeCard({ data }: NodeProps<GraphFlowNode>) {
  const { node, label, childCount, expanded, highlighted, findingCount, selected, dimmed, onToggle } = data
  const colors = nodeColors(node)
  const expandable = childCount > 0 && node.id !== 'folder:.'
  const isTable = node.type === 'table'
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
        height: nodeHeight(node),
        background: colors.bg,
        borderColor: colors.border,
        borderStyle: node.type === 'unresolved' ? 'dashed' : 'solid',
        boxShadow: highlighted ? '0 0 0 3px #f59e0b' : selected ? '0 0 0 3px #4f46e5' : undefined,
        opacity: dimmed ? 0.25 : 1,
        transition: 'opacity 150ms',
      }}
      className="flex flex-col overflow-hidden rounded-md border-2 text-left"
      title={node.path ?? node.label}
    >
      <Handle type="target" position={Position.Top} className={HANDLE} />
      <div className="flex items-center gap-1.5 px-2" style={{ height: isTable ? TABLE_HEADER - 4 : '100%' }}>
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
          <div className="truncate text-xs font-semibold">{label}</div>
          <div className="truncate text-[10px] text-slate-500">{sublabel}</div>
        </div>
        {findingCount > 0 && (
          <span className="flex items-center gap-0.5 rounded bg-amber-500 px-1 text-[10px] font-bold text-white">
            <TriangleAlert size={10} />
            {findingCount}
          </span>
        )}
      </div>
      {isTable && <Columns node={node} />}
      <Handle type="source" position={Position.Bottom} className={HANDLE} />
    </div>
  )
}

function Columns({ node }: { node: GraphNode }) {
  const { columns } = tableShape(node)
  if (columns.length === 0) {
    return <div className="px-2 text-[10px] text-slate-500 italic">columns not detected</div>
  }
  const shown = columns.slice(0, TABLE_MAX_ROWS)
  return (
    <div className="border-t border-amber-600/30 bg-white/60 px-2 pt-0.5 font-mono text-[10px] text-slate-700">
      {shown.map((c) => (
        <div
          key={c.name}
          className="flex items-center gap-1"
          style={{ height: TABLE_ROW }}
          title={c.fk ? `${c.name} → ${c.fk}` : c.name}
        >
          <span className="w-3 shrink-0">
            {c.pk ? <KeyRound size={9} className="text-amber-600" /> : c.fk ? <Link2 size={9} className="text-amber-800" /> : null}
          </span>
          <span className={c.pk ? 'truncate font-bold' : 'truncate'}>{c.name}</span>
          <span className="ml-auto shrink-0 text-slate-400">
            {c.type}
            {c.nullable ? '?' : ''}
          </span>
        </div>
      ))}
      {columns.length > TABLE_MAX_ROWS && (
        <div className="text-slate-400" style={{ height: TABLE_ROW }}>
          +{columns.length - TABLE_MAX_ROWS} more
        </div>
      )}
    </div>
  )
}
