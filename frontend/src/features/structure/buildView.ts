import type { EdgeType, Finding, Graph, GraphEdge, GraphNode } from '@/lib/api'

/**
 * The backend graph can have thousands of nodes. We only draw the part the user has
 * expanded: a collapsed folder stands in for everything inside it, and edges between
 * hidden nodes are re-attached to their nearest visible ancestor and bundled together.
 */

export interface GraphIndex {
  nodes: Map<string, GraphNode>
  parent: Map<string, string>
  children: Map<string, string[]>
  edges: GraphEdge[]
  roots: string[]
}

// A `type` (not an `interface`) so React Flow accepts it as node data (Record<string, unknown>).
export type ViewNode = {
  id: string
  node: GraphNode
  childCount: number
  expanded: boolean
  highlighted: boolean
  findingCount: number
}

export interface ViewEdge {
  id: string
  source: string
  target: string
  type: EdgeType
  count: number
  confidence: 'confirmed' | 'inferred'
}

export const ROOT_ID = 'folder:.'

export function indexGraph(graph: Graph): GraphIndex {
  const nodes = new Map(graph.nodes.map((n) => [n.id, n]))
  const parent = new Map<string, string>()
  const children = new Map<string, string[]>()
  for (const e of graph.edges) {
    if (e.type !== 'contains') continue
    parent.set(e.target, e.source)
    const list = children.get(e.source) ?? []
    list.push(e.target)
    children.set(e.source, list)
  }
  // folders first, then files, then symbols; alphabetical inside each group
  const rank = (id: string) => (id.startsWith('folder:') ? 0 : id.startsWith('file:') ? 1 : 2)
  for (const list of children.values()) {
    list.sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))
  }
  const roots = graph.nodes.filter((n) => !parent.has(n.id)).map((n) => n.id)
  return { nodes, parent, children, edges: graph.edges, roots }
}

/** Ancestors of a node, from the root down (not including the node). */
export function ancestorsOf(index: GraphIndex, id: string): string[] {
  const chain: string[] = []
  let current = index.parent.get(id)
  while (current) {
    chain.unshift(current)
    current = index.parent.get(current)
  }
  return chain
}

/** The node that represents `id` on screen: itself, or its highest collapsed ancestor. */
export function representative(index: GraphIndex, id: string, expanded: Set<string>): string {
  for (const ancestor of ancestorsOf(index, id)) {
    if (ancestor !== ROOT_ID && !expanded.has(ancestor)) return ancestor
  }
  return id
}

/** Folders to expand at the start: the root and its direct sub-folders. */
export function initialExpanded(index: GraphIndex): Set<string> {
  const expanded = new Set<string>([ROOT_ID])
  for (const child of index.children.get(ROOT_ID) ?? []) {
    if (child.startsWith('folder:')) expanded.add(child)
  }
  return expanded
}

export function buildView(
  index: GraphIndex,
  expanded: Set<string>,
  edgeTypes: Set<EdgeType>,
  highlight: Set<string>,
  findings: Finding[],
): { nodes: ViewNode[]; edges: ViewEdge[] } {
  const visible: string[] = []
  const walk = (id: string) => {
    visible.push(id)
    if (id === ROOT_ID || expanded.has(id)) {
      for (const child of index.children.get(id) ?? []) walk(child)
    }
  }
  for (const root of index.roots) walk(root)
  const visibleSet = new Set(visible)

  const highlightedReps = new Set([...highlight].map((id) => representative(index, id, expanded)))
  const findingCounts = new Map<string, number>()
  for (const finding of findings) {
    const reps = new Set(finding.node_ids.map((id) => representative(index, id, expanded)))
    for (const rep of reps) findingCounts.set(rep, (findingCounts.get(rep) ?? 0) + 1)
  }

  const nodes: ViewNode[] = visible.map((id) => ({
    id,
    node: index.nodes.get(id)!,
    childCount: index.children.get(id)?.length ?? 0,
    expanded: id === ROOT_ID || expanded.has(id),
    highlighted: highlightedReps.has(id),
    findingCount: findingCounts.get(id) ?? 0,
  }))

  const bundled = new Map<string, ViewEdge>()
  for (const e of index.edges) {
    if (!edgeTypes.has(e.type)) continue
    let source = e.source
    let target = e.target
    if (e.type === 'contains') {
      if (!visibleSet.has(source) || !visibleSet.has(target)) continue
    } else {
      source = representative(index, source, expanded)
      target = representative(index, target, expanded)
      if (source === target) continue // both ends are inside the same collapsed folder
    }
    const key = `${e.type}|${source}|${target}`
    const existing = bundled.get(key)
    if (existing) {
      existing.count += 1
      if (e.confidence === 'confirmed') existing.confidence = 'confirmed'
    } else {
      bundled.set(key, { id: key, source, target, type: e.type, count: 1, confidence: e.confidence })
    }
  }
  return { nodes, edges: [...bundled.values()] }
}
