import type { EdgeType, Graph, GraphEdge } from '@/lib/api'

/**
 * Following a request through the stack: page → component → hook → API client → route →
 * service → table. Downstream is everything the selected node leads to; upstream is
 * everything that leads to it. Imports are left out: they say what a file *could* use,
 * not what runs.
 */
export const FLOW_EDGES = new Set<EdgeType>([
  'renders',
  'calls',
  'http_request',
  'uses_schema',
  'reads_table',
  'writes_table',
])

const MAX_FLOW_NODES = 400

export interface FlowIndex {
  out: Map<string, GraphEdge[]>
  in: Map<string, GraphEdge[]>
  /** A file's own symbols, which stand in for it when a whole file is selected. */
  symbols: Map<string, string[]>
}

export interface Flow {
  /** Node id → steps from the selection: negative upstream, 0 for the selection, positive downstream. */
  nodes: Map<string, number>
  edges: Set<number>
}

export function indexFlow(graph: Graph): FlowIndex {
  const out = new Map<string, GraphEdge[]>()
  const into = new Map<string, GraphEdge[]>()
  const symbols = new Map<string, string[]>()
  for (const e of graph.edges) {
    if (e.type === 'contains' && e.source.startsWith('file:')) {
      symbols.set(e.source, [...(symbols.get(e.source) ?? []), e.target])
    }
    if (!FLOW_EDGES.has(e.type)) continue
    out.set(e.source, [...(out.get(e.source) ?? []), e])
    into.set(e.target, [...(into.get(e.target) ?? []), e])
  }
  return { out, in: into, symbols }
}

/** The flow through one node, or null when there is nothing to follow (e.g. a folder). */
export function traceFlow(index: FlowIndex, id: string | null): Flow | null {
  if (!id || id.startsWith('folder:')) return null
  const seeds = [id, ...(index.symbols.get(id) ?? [])]
  const nodes = new Map<string, number>(seeds.map((s) => [s, 0]))
  const edges = new Set<number>()

  const walk = (direction: 1 | -1) => {
    let frontier = seeds
    for (let step = 1; frontier.length && nodes.size < MAX_FLOW_NODES; step++) {
      const next: string[] = []
      for (const n of frontier) {
        for (const e of (direction === 1 ? index.out : index.in).get(n) ?? []) {
          const other = direction === 1 ? e.target : e.source
          edges.add(e.id)
          if (!nodes.has(other)) {
            nodes.set(other, step * direction)
            next.push(other)
          }
        }
      }
      frontier = next
    }
  }
  walk(1)
  walk(-1)
  return nodes.size > seeds.length ? { nodes, edges } : null
}
