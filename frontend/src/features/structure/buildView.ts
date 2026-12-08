import type { EdgeType, Finding, Graph, GraphEdge, GraphNode } from '@/lib/api'

/**
 * The backend graph can have thousands of nodes. We only draw the part the user has
 * expanded: a collapsed folder stands in for everything inside it, and edges between
 * hidden nodes are re-attached to their nearest visible ancestor and bundled together.
 */

/** Which part of the stack a node belongs to. Each one is drawn in its own band. */
export type Layer = 'frontend' | 'backend' | 'database'
export const LAYERS: Layer[] = ['frontend', 'backend', 'database']

export interface GraphIndex {
  nodes: Map<string, GraphNode>
  parent: Map<string, string>
  children: Map<string, string[]>
  edges: GraphEdge[]
  roots: string[]
  layer: Map<string, Layer>
  /** Folders holding more than one layer (usually just the repo root). Not drawn, always open. */
  mixed: Set<string>
}

// A `type` (not an `interface`) so React Flow accepts it as node data (Record<string, unknown>).
export type ViewNode = {
  id: string
  node: GraphNode
  layer: Layer
  /** The text on the box: the full path for folders and files whose parent folder isn't drawn. */
  label: string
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
  /** The graph edges bundled into this one. */
  rawIds: number[]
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
  const { layer, mixed } = assignLayers(graph, children)
  return { nodes, parent, children, edges: graph.edges, roots, layer, mixed }
}

/** Python is the FastAPI backend, TS/JS the React frontend, tables the database. */
export function layerOfNode(n: GraphNode): Layer | undefined {
  if (n.type === 'table') return 'database'
  if (n.type !== 'folder' && n.path) return n.path.endsWith('.py') ? 'backend' : 'frontend'
  return undefined
}

function assignLayers(graph: Graph, children: Map<string, string[]>) {
  const layer = new Map<string, Layer>()
  for (const n of graph.nodes) {
    const l = layerOfNode(n)
    if (l) layer.set(n.id, l)
  }
  // An import that couldn't be resolved belongs with the code that tried to import it.
  for (const e of graph.edges) {
    const from = layer.get(e.source)
    if (e.target.startsWith('unresolved:') && from && !layer.has(e.target)) layer.set(e.target, from)
  }
  for (const n of graph.nodes) if (n.type === 'unresolved' && !layer.has(n.id)) layer.set(n.id, 'frontend')

  const mixed = new Set<string>()
  const folderLayers = (id: string): Set<Layer> => {
    const found = new Set<Layer>()
    for (const child of children.get(id) ?? []) {
      if (child.startsWith('folder:')) for (const l of folderLayers(child)) found.add(l)
      else if (layer.has(child)) found.add(layer.get(child)!)
    }
    if (found.size === 1) layer.set(id, [...found][0])
    else mixed.add(id)
    return found
  }
  folderLayers(ROOT_ID)
  return { layer, mixed }
}

/** Mixed folders and the root are always open; anything else only if the user expanded it. */
function isOpen(index: GraphIndex, expanded: Set<string>, id: string) {
  return id === ROOT_ID || index.mixed.has(id) || expanded.has(id)
}

/** Number of files in each layer, and tables in the database. */
export function layerCounts(index: GraphIndex): Record<Layer, number> {
  const counts: Record<Layer, number> = { frontend: 0, backend: 0, database: 0 }
  for (const n of index.nodes.values()) {
    if (n.type === 'file' || n.type === 'table') counts[index.layer.get(n.id) ?? 'frontend'] += 1
  }
  return counts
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
    if (!isOpen(index, expanded, ancestor)) return ancestor
  }
  return id
}

/** Folders to expand at the start: the top folder of each layer (e.g. frontend/ and backend/). */
export function initialExpanded(index: GraphIndex): Set<string> {
  const expanded = new Set<string>([ROOT_ID])
  const visit = (id: string) => {
    for (const child of index.children.get(id) ?? []) {
      if (!child.startsWith('folder:')) continue
      if (index.mixed.has(child)) visit(child)
      else expanded.add(child)
    }
  }
  visit(ROOT_ID)
  return expanded
}

export function buildView(
  index: GraphIndex,
  expanded: Set<string>,
  edgeTypes: Set<EdgeType>,
  highlight: Set<string>,
  findings: Finding[],
): { nodes: ViewNode[]; edges: ViewEdge[]; tree: { id: string; source: string; target: string }[] } {
  const visible: string[] = []
  const walk = (id: string) => {
    if (!index.mixed.has(id)) visible.push(id)
    if (isOpen(index, expanded, id)) {
      for (const child of index.children.get(id) ?? []) walk(child)
    }
  }
  for (const root of index.roots) walk(root)
  const visibleSet = new Set(visible)
  // Parent → child links between drawn boxes. The layout follows only these, so the map reads
  // as a top-down folder tree whatever edge types are switched on.
  const tree = visible.flatMap((id) => {
    const p = index.parent.get(id)
    return p && visibleSet.has(p) ? [{ id: `tree|${p}|${id}`, source: p, target: id }] : []
  })
  // Tables have no folders: stack them by foreign key instead (the referencing table on top).
  for (const e of index.edges) {
    if (e.type === 'references' && visibleSet.has(e.source) && visibleSet.has(e.target)) {
      tree.push({ id: `ref|${e.source}|${e.target}`, source: e.source, target: e.target })
    }
  }

  const highlightedReps = new Set([...highlight].map((id) => representative(index, id, expanded)))
  const findingCounts = new Map<string, number>()
  for (const finding of findings) {
    const reps = new Set(finding.node_ids.map((id) => representative(index, id, expanded)))
    for (const rep of reps) findingCounts.set(rep, (findingCounts.get(rep) ?? 0) + 1)
  }

  const nodes: ViewNode[] = visible.map((id) => {
    const node = index.nodes.get(id)!
    const parentHidden = index.mixed.has(index.parent.get(id) ?? '')
    return {
      id,
      node,
      layer: index.layer.get(id) ?? 'frontend',
      label: parentHidden && node.path ? node.path : node.label,
      childCount: index.children.get(id)?.length ?? 0,
      expanded: isOpen(index, expanded, id),
      highlighted: highlightedReps.has(id),
      findingCount: findingCounts.get(id) ?? 0,
    }
  })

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
      existing.rawIds.push(e.id)
      if (e.confidence === 'confirmed') existing.confidence = 'confirmed'
    } else {
      bundled.set(key, {
        id: key,
        source,
        target,
        type: e.type,
        count: 1,
        confidence: e.confidence,
        rawIds: [e.id],
      })
    }
  }
  return { nodes, edges: [...bundled.values()], tree }
}

/**
 * Only the boxes in one request flow, with no folders. The flow's own edges drive the layout,
 * so each band reads top-down: page → component → hook → API client, route → service, table.
 */
export function buildFlowView(
  index: GraphIndex,
  flow: { nodes: Map<string, number>; edges: Set<number> },
  edgeTypes: Set<EdgeType>,
  findings: Finding[],
): ReturnType<typeof buildView> {
  const inFlow = new Set([...flow.nodes.keys()].filter((id) => index.nodes.has(id)))
  const findingCounts = new Map<string, number>()
  for (const f of findings) for (const id of new Set(f.node_ids)) findingCounts.set(id, (findingCounts.get(id) ?? 0) + 1)

  const nodes: ViewNode[] = [...inFlow].map((id) => {
    const node = index.nodes.get(id)!
    return {
      id,
      node,
      layer: index.layer.get(id) ?? 'frontend',
      label: node.label,
      childCount: 0,
      expanded: false,
      highlighted: false,
      findingCount: findingCounts.get(id) ?? 0,
    }
  })
  const edges: ViewEdge[] = []
  const tree: { id: string; source: string; target: string }[] = []
  for (const e of index.edges) {
    if (!inFlow.has(e.source) || !inFlow.has(e.target)) continue
    const flowEdge = flow.edges.has(e.id)
    if (flowEdge || e.type === 'references') tree.push({ id: `flow|${e.id}`, source: e.source, target: e.target })
    if ((flowEdge || e.type === 'references') && edgeTypes.has(e.type)) {
      const id = `${e.type}|${e.source}|${e.target}`
      edges.push({ id, source: e.source, target: e.target, type: e.type, count: 1, confidence: e.confidence, rawIds: [e.id] })
    }
  }
  return { nodes, edges, tree }
}
