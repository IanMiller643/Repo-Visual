import { useMemo } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { Graph, GraphEdge, GraphNode } from '@/lib/api'
import { EDGE_STYLES, nodeColors } from '@/features/structure/style'

interface Props {
  graph: Graph
  nodeId: string
  onSelectNode: (id: string) => void
  onViewCode: (node: GraphNode) => void
}

/** Everything we know about one node, plus its incoming and outgoing edges. */
export function NodeDetails({ graph, nodeId, onSelectNode, onViewCode }: Props) {
  const nodes = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph])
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
        {node.path && node.type !== 'folder' && (
          <Button size="sm" variant="outline" className="mt-2" onClick={() => onViewCode(node)}>
            View code
          </Button>
        )}
      </div>

      <MetaSection meta={meta} />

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
