import ELK from 'elkjs/lib/elk.bundled.js'
import type { GraphNode } from '@/lib/api'
import { LAYERS, type Layer } from './buildView'

// React Flow draws nodes but doesn't decide where they go; ELK computes positions.
const elk = new ELK()

export const NODE_WIDTH = 200
export const NODE_HEIGHT = 48
/** Tables list their columns, so they are taller: a header, then one row per column. */
export const TABLE_HEADER = 34
export const TABLE_ROW = 15
export const TABLE_MAX_ROWS = 10

export function nodeHeight(node: GraphNode): number {
  if (node.type !== 'table') return NODE_HEIGHT
  const columns = (node.meta.columns as unknown[] | undefined)?.length ?? 0
  const rows = Math.min(columns, TABLE_MAX_ROWS) + (columns > TABLE_MAX_ROWS ? 1 : 0)
  return TABLE_HEADER + Math.max(rows, 1) * TABLE_ROW + 8
}

/** Space for the band's title above its boxes, padding around them, and the gap between bands. */
const BAND_HEADER = 56
const BAND_PAD_X = 32
const BAND_PAD_BOTTOM = 24
const BAND_GAP = 40
const EMPTY_BAND_WIDTH = 480
const EMPTY_BAND_HEIGHT = 40

type Position = { x: number; y: number }
type LayoutEdge = { id: string; source: string; target: string }

// A `type` (not an `interface`) so React Flow accepts it as node data.
export type Band = {
  layer: Layer
  x: number
  y: number
  width: number
  height: number
  empty: boolean
}

async function layoutOne(nodes: { id: string; height: number }[], edges: LayoutEdge[]) {
  const result = await elk.layout({
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'DOWN',
      'elk.layered.spacing.nodeNodeBetweenLayers': '60',
      'elk.spacing.nodeNode': '18',
      'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF',
      'elk.separateConnectedComponents': 'false',
      'elk.padding': '[top=0,left=0,bottom=0,right=0]',
    },
    children: nodes.map((n) => ({ id: n.id, width: NODE_WIDTH, height: n.height })),
    edges: edges.map((e) => ({ id: e.id, sources: [e.source], targets: [e.target] })),
  })
  const positions = new Map<string, Position>()
  let width = 0
  let height = 0
  for (const child of result.children ?? []) {
    const p = { x: child.x ?? 0, y: child.y ?? 0 }
    positions.set(child.id, p)
    width = Math.max(width, p.x + NODE_WIDTH)
    height = Math.max(height, p.y + (child.height ?? NODE_HEIGHT))
  }
  return { positions, width, height }
}

/**
 * Lays out each layer on its own (top-down), then stacks the layers as horizontal bands:
 * frontend on top, backend in the middle, database at the bottom. Edges between layers
 * and all other edges aren't given to ELK: only the folder tree (and, in the database band,
 * foreign keys between tables) decides positions.
 */
export async function computeLayout(
  nodes: { id: string; layer: Layer; node: GraphNode }[],
  edges: LayoutEdge[],
): Promise<{ positions: Map<string, Position>; bands: Band[] }> {
  const perLayer = await Promise.all(
    LAYERS.map(async (layer) => {
      const own = nodes.filter((n) => n.layer === layer).map((n) => ({ id: n.id, height: nodeHeight(n.node) }))
      if (own.length === 0) return { layer, positions: new Map<string, Position>(), width: 0, height: 0 }
      const inside = new Set(own.map((n) => n.id))
      const ownEdges = edges.filter((e) => inside.has(e.source) && inside.has(e.target))
      return { layer, ...(await layoutOne(own, ownEdges)) }
    }),
  )

  const innerWidth = Math.max(EMPTY_BAND_WIDTH, ...perLayer.map((l) => l.width))
  const width = innerWidth + 2 * BAND_PAD_X
  const positions = new Map<string, Position>()
  const bands: Band[] = []
  let y = 0
  for (const l of perLayer) {
    const empty = l.positions.size === 0
    const height = BAND_HEADER + (empty ? EMPTY_BAND_HEIGHT : l.height) + BAND_PAD_BOTTOM
    const offsetX = BAND_PAD_X + (innerWidth - l.width) / 2 // centre each layer in its band
    for (const [id, p] of l.positions) positions.set(id, { x: p.x + offsetX, y: p.y + y + BAND_HEADER })
    bands.push({ layer: l.layer, x: 0, y, width, height, empty })
    y += height + BAND_GAP
  }
  return { positions, bands }
}
