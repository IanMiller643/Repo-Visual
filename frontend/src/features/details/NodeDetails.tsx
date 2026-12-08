import { useMemo } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { tableShape, type Graph, type GraphEdge, type GraphNode } from '@/lib/api'
import { LAYERS, layerOfNode } from '@/features/structure/buildView'
import { EDGE_STYLES, LAYER_STYLES, nodeColors } from '@/features/structure/style'
import { indexFlow, traceFlow, type Flow } from '@/features/structure/trace'

interface Props {
  graph: Graph
  nodeId: string
  onSelectNode: (id: string) => void
  onViewCode: (node: GraphNode) => void
  /** Show only this node's request flow on the map. */
  onShowFlow: (id: string) => void
}

/** Everything we know about one node, plus its incoming and outgoing edges. */
export function NodeDetails({ graph, nodeId, onSelectNode, onViewCode, onShowFlow }: Props) {
  const nodes = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph])
  const flowIndex = useMemo(() => indexFlow(graph), [graph])
  const flow = useMemo(() => traceFlow(flowIndex, nodeId), [flowIndex, nodeId])
  const node = nodes.get(nodeId)
  if (!node) return null

  const outgoing = graph.edges.filter((e) => e.source === nodeId && e.type !== 'contains')
  const incoming = graph.edges.filter((e) => e.target === nodeId && e.type !== 'contains')
  const meta = node.meta as Record<string, unknown>
  const colors = nodeColors(node)

  return (
    <div className="space-y-3 p-3 text-sm">
      <div>
        <div className="flex items-center gap-2">
          <span className="h-3 w-3 rounded-sm border" style={{ background: colors.bg, borderColor: colors.border }} />
          <h3 className="font-semibold break-all">{node.label}</h3>
        </div>
        <div className="mt-1 flex flex-wrap gap-1">
          <Badge>{node.type}</Badge>
          {node.role !== node.type && <Badge variant="outline">{node.role}</Badge>}
        </div>
        {node.path && (
          <p className="mt-1 text-xs break-all text-muted-foreground">
            {node.path}
            {node.line ? `:${node.line}` : ''}
          </p>
        )}
        {((node.path && node.type !== 'folder') || node.type === 'table') && (
          <Button size="sm" variant="outline" className="mt-2" onClick={() => onViewCode(node)}>
            {node.type === 'table' ? 'View model code' : 'View code'}
          </Button>
        )}
      </div>

      <MetaSection meta={meta} />

      {(node.type === 'table' || node.type === 'orm_model') && (
        <TableSection node={node} nodes={nodes} onSelect={onSelectNode} />
      )}

      {flow && (
        <FlowSection
          flow={flow}
          nodeId={nodeId}
          nodes={nodes}
          onSelect={onSelectNode}
          onReveal={() => onShowFlow(nodeId)}
        />
      )}

      <EdgeList title="Outgoing" edges={outgoing} other={(e) => nodes.get(e.target)} onSelect={onSelectNode} />
      <EdgeList title="Incoming" edges={incoming} other={(e) => nodes.get(e.source)} onSelect={onSelectNode} />
    </div>
  )
}

function MetaSection({ meta }: { meta: Record<string, unknown> }) {
  const rows: [string, string][] = []
  if (meta.methods) rows.push(['HTTP', `${(meta.methods as string[]).join(', ')} ${meta.path ?? meta.local_path}`])
  if (meta.mounted === false) rows.push(['Mounted', 'not found in an app (path may be partial)'])
  if (meta.table) rows.push(['Table', String(meta.table)])
  const errors = (meta.errors as string[] | undefined) ?? []
  const httpCalls = (meta.http_calls as { method: string; url: string | null; line: number; unmatched?: boolean }[]) ?? []
  const externals = (meta.external_imports as string[] | undefined) ?? []

  if (!rows.length && !errors.length && !httpCalls.length && !externals.length) return null
  return (
    <div className="space-y-1 text-xs">
      {rows.map(([k, v]) => (
        <div key={k}>
          <span className="font-medium">{k}: </span>
          <span className="break-all">{v}</span>
        </div>
      ))}
      {httpCalls.map((c, i) => (
        <div key={i}>
          <span className="font-medium">Calls </span>
          {c.method} {c.url ?? '(dynamic URL)'} <span className="text-muted-foreground">line {c.line}</span>
          {c.unmatched && <Badge variant="warning" className="ml-1">no matching route</Badge>}
        </div>
      ))}
      {errors.map((e) => (
        <div key={e} className="text-destructive">
          {e}
        </div>
      ))}
      {externals.length > 0 && (
        <div>
          <span className="font-medium">Packages: </span>
          <span className="text-muted-foreground">{externals.join(', ')}</span>
        </div>
      )}
    </div>
  )
}

function EdgeList({
  title,
  edges,
  other,
  onSelect,
}: {
  title: string
  edges: GraphEdge[]
  other: (e: GraphEdge) => GraphNode | undefined
  onSelect: (id: string) => void
}) {
  if (edges.length === 0) return null
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold text-muted-foreground uppercase">
        {title} ({edges.length})
      </h4>
      <ul className="space-y-0.5">
        {edges.map((e) => {
          const target = other(e)
          return (
            <li key={e.id} className="flex items-center gap-1 text-xs">
              <span style={{ color: EDGE_STYLES[e.type].color }} className="shrink-0 font-medium">
                {EDGE_STYLES[e.type].label}
              </span>
              <button
                className="truncate text-left hover:underline"
                onClick={() => target && onSelect(target.id)}
                title={target?.path ?? target?.label}
              >
                {target?.label ?? '?'}
              </button>
              {e.confidence === 'inferred' && <Badge variant="outline">inferred</Badge>}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

const MAX_PER_LAYER = 15

/**
 * Everything the selected box leads to and everything that leads to it, grouped by layer.
 * Because requests flow frontend → backend → database, reading the groups top to bottom
 * reads like the path of a request.
 */
function FlowSection({
  flow,
  nodeId,
  nodes,
  onSelect,
  onReveal,
}: {
  flow: Flow
  nodeId: string
  nodes: Map<string, GraphNode>
  onSelect: (id: string) => void
  onReveal: () => void
}) {
  const entries = [...flow.nodes.entries()]
    .map(([id, step]) => ({ node: nodes.get(id), step }))
    .filter((e): e is { node: GraphNode; step: number } => e.node !== undefined)
    .sort((a, b) => a.step - b.step || a.node.label.localeCompare(b.node.label))
  return (
    <div>
      <div className="mb-1 flex items-center justify-between">
        <h4 className="text-xs font-semibold text-muted-foreground uppercase">Request flow ({entries.length})</h4>
        <Button size="sm" variant="outline" onClick={onReveal} title="Show only this flow on the map">
          Show on map
        </Button>
      </div>
      <p className="mb-2 text-xs text-muted-foreground">
        What leads here (↑) and what this leads to (↓), following renders, calls, HTTP requests and table
        access.
      </p>
      {LAYERS.map((layer) => {
        const inLayer = entries.filter((e) => layerOfNode(e.node) === layer)
        if (inLayer.length === 0) return null
        const style = LAYER_STYLES[layer]
        return (
          <div key={layer} className="mb-2 border-l-2 pl-2" style={{ borderColor: style.border }}>
            <div className="text-[11px] font-bold tracking-wide uppercase" style={{ color: style.text }}>
              {style.title}
            </div>
            <ul className="space-y-0.5">
              {inLayer.slice(0, MAX_PER_LAYER).map(({ node, step }) => (
                <li key={node.id} className="flex items-center gap-1 text-xs">
                  <span className="w-6 shrink-0 text-right text-muted-foreground tabular-nums">
                    {step < 0 ? `↑${-step}` : step > 0 ? `↓${step}` : '●'}
                  </span>
                  <span
                    className="h-2 w-2 shrink-0 rounded-sm border"
                    style={{ background: nodeColors(node).bg, borderColor: nodeColors(node).border }}
                  />
                  <button
                    className={node.id === nodeId ? 'truncate text-left font-semibold' : 'truncate text-left hover:underline'}
                    onClick={() => onSelect(node.id)}
                    title={node.path ?? node.label}
                  >
                    {node.label}
                  </button>
                  <span className="ml-auto shrink-0 text-[10px] text-muted-foreground">
                    {node.type === 'file' ? node.role : node.type.replace('_', ' ')}
                  </span>
                </li>
              ))}
              {inLayer.length > MAX_PER_LAYER && (
                <li className="pl-7 text-xs text-muted-foreground">+{inLayer.length - MAX_PER_LAYER} more</li>
              )}
            </ul>
          </div>
        )
      })}
    </div>
  )
}

/** Columns (with keys) and relationships of a table or ORM model. */
function TableSection({
  node,
  nodes,
  onSelect,
}: {
  node: GraphNode
  nodes: Map<string, GraphNode>
  onSelect: (id: string) => void
}) {
  const { columns, relationships } = tableShape(node)
  const tableFor = (model: string | null) =>
    [...nodes.values()].find((n) => n.type === 'orm_model' && n.label === model)?.meta.table as string | undefined
  if (columns.length === 0 && relationships.length === 0) return null
  return (
    <div className="space-y-2">
      {columns.length > 0 && (
        <div>
          <h4 className="mb-1 text-xs font-semibold text-muted-foreground uppercase">Columns ({columns.length})</h4>
          <table className="w-full font-mono text-xs">
            <tbody>
              {columns.map((c) => (
                <tr key={c.name} className="border-b border-border/50">
                  <td className="py-0.5 pr-2">
                    <span className={c.pk ? 'font-bold' : undefined}>{c.name}</span>
                  </td>
                  <td className="py-0.5 pr-2 text-muted-foreground">
                    {c.type}
                    {c.nullable ? ' | null' : ''}
                  </td>
                  <td className="py-0.5 text-right">
                    {c.pk && <Badge variant="warning">PK</Badge>}
                    {c.fk && (
                      <button
                        className="hover:underline"
                        onClick={() => onSelect(`table:${c.fk!.split('.')[0]}`)}
                        title="Foreign key: open the table it points at"
                      >
                        <Badge variant="outline">→ {c.fk}</Badge>
                      </button>
                    )}
                    {c.unique && !c.pk && <Badge variant="outline">unique</Badge>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {relationships.length > 0 && (
        <div>
          <h4 className="mb-1 text-xs font-semibold text-muted-foreground uppercase">Relationships</h4>
          <ul className="space-y-0.5 text-xs">
            {relationships.map((r) => {
              const table = tableFor(r.target)
              return (
                <li key={r.name}>
                  <span className="font-mono font-medium">{r.name}</span> →{' '}
                  {table ? (
                    <button className="hover:underline" onClick={() => onSelect(`table:${table}`)}>
                      {r.many ? `many ${r.target}` : `one ${r.target}`}
                    </button>
                  ) : (
                    <span>{r.many ? `many ${r.target ?? '?'}` : `one ${r.target ?? '?'}`}</span>
                  )}
                  {r.back_populates && (
                    <span className="text-muted-foreground"> (paired with {r.target}.{r.back_populates})</span>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}
