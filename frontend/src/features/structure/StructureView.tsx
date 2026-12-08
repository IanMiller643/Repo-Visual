import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type NodeChangeset,
} from '@xyflow/react'
import '@xyflow/react/style.css'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Button } from '@/components/ui/button'
import type { EdgeType, Finding, Graph } from '@/lib/api'
import { cn } from '@/lib/utils'
import {
  ancestorsOf,
  buildFlowView,
  buildView,
  indexGraph,
  initialExpanded,
  layerCounts,
  representative,
  ROOT_ID,
} from './buildView'
import { GraphNodeCard, type GraphFlowNode } from './GraphNodeCard'
import { computeLayout, NODE_WIDTH, nodeHeight, type Band } from './layout'
import { LayerBand, type LayerBandNode } from './LayerBand'
import { ALL_EDGE_TYPES, EDGE_STYLES, LAYER_STYLES, LEGEND, nodeColors } from './style'
import { indexFlow, traceFlow } from './trace'

const nodeTypes = { graphNode: GraphNodeCard, layerBand: LayerBand }
type FlowNode = GraphFlowNode | LayerBandNode
const BAND_PREFIX = 'band:'
const MAX_VISIBLE = 600

interface Props {
  graph: Graph
  findings: Finding[]
  selectedNodeId: string | null
  focusNodeIds: string[]
  /** When set, the map shows only the request flow through this node, without folders. */
  flowRootId: string | null
  onExitFlow: () => void
  onSelectNode: (id: string | null) => void
}

export function StructureView(props: Props) {
  return (
    <ReactFlowProvider>
      <StructureCanvas {...props} />
    </ReactFlowProvider>
  )
}

function StructureCanvas({
  graph,
  findings,
  selectedNodeId,
  focusNodeIds,
  flowRootId,
  onExitFlow,
  onSelectNode,
}: Props) {
  const index = useMemo(() => indexGraph(graph), [graph])
  const counts = useMemo(() => layerCounts(index), [index])
  const [expanded, setExpanded] = useState(() => initialExpanded(index))
  const [edgeTypes, setEdgeTypes] = useState<Set<EdgeType>>(() => new Set(ALL_EDGE_TYPES))
  const { fitView, fitBounds } = useReactFlow()

  // When a finding is selected, open every folder that contains one of its nodes.
  // (Adjusting state while rendering when a prop changes, as the React docs recommend.)
  const [prevFocus, setPrevFocus] = useState(focusNodeIds)
  if (prevFocus !== focusNodeIds) {
    setPrevFocus(focusNodeIds)
    const next = new Set(expanded)
    for (const id of focusNodeIds) for (const a of ancestorsOf(index, id)) next.add(a)
    setExpanded(next)
  }

  const toggle = useCallback((id: string) => {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const flowIndex = useMemo(() => indexFlow(graph), [graph])
  const rootFlow = useMemo(() => traceFlow(flowIndex, flowRootId), [flowIndex, flowRootId])
  const view = useMemo(
    () =>
      rootFlow
        ? buildFlowView(index, rootFlow, edgeTypes, findings)
        : buildView(index, expanded, edgeTypes, new Set(focusNodeIds), findings),
    [rootFlow, index, expanded, edgeTypes, focusNodeIds, findings],
  )
  const tooBig = view.nodes.length > MAX_VISIBLE

  // The request flow through the selected node. Everything else is dimmed; this never
  // changes the layout, only how boxes and edges are drawn.
  const [traceOn, setTraceOn] = useState(true)
  const flow = useMemo(
    () => (traceOn ? traceFlow(flowIndex, selectedNodeId) : null),
    [traceOn, flowIndex, selectedNodeId],
  )
  const flowReps = useMemo(
    () =>
      !flow
        ? null
        : rootFlow // flow view: boxes are drawn as themselves, never folded into a folder
          ? new Set(flow.nodes.keys())
          : new Set([...flow.nodes.keys()].map((id) => representative(index, id, expanded))),
    [flow, rootFlow, index, expanded],
  )

  // ELK runs asynchronously (it's an external system), so the effect only stores its
  // result; everything else below is derived from `layout` during render.
  const [layout, setLayout] = useState<{
    forView: typeof view
    positions: Map<string, { x: number; y: number }>
    bands: Band[]
  } | null>(null)
  // Positions of nodes the user dragged by hand (cleared on every new layout).
  const [moved, setMoved] = useState<Map<string, { x: number; y: number }>>(() => new Map())
  useEffect(() => {
    if (tooBig) return
    let cancelled = false
    computeLayout(view.nodes, view.tree).then(({ positions, bands }) => {
      if (cancelled) return
      setLayout({ forView: view, positions, bands })
      setMoved(new Map())
      // Zoom to what was asked for (a finding, or a request flow) rather than the whole map.
      // Bounds come from the layout itself, so they don't wait for React Flow to measure boxes.
      const focused = view.nodes.filter((n) => n.highlighted && positions.has(n.id))
      requestAnimationFrame(() => {
        if (focused.length === 0) return void fitView({ padding: 0.1, duration: 300 })
        const xs = focused.map((n) => positions.get(n.id)!.x)
        const ys = focused.map((n) => positions.get(n.id)!.y)
        const x = Math.min(...xs)
        const y = Math.min(...ys)
        const width = Math.max(...xs) + NODE_WIDTH - x
        const height = Math.max(...focused.map((n) => positions.get(n.id)!.y + nodeHeight(n.node))) - y
        void fitBounds({ x, y, width, height }, { padding: 0.15, duration: 300 })
      })
    })
    return () => {
      cancelled = true
    }
  }, [view, tooBig, fitView, fitBounds])
  const layingOut = !tooBig && layout?.forView !== view

  const onNodesChange = useCallback((changes: NodeChangeset<FlowNode>) => {
    const drags = changes.toArray().filter((c) => c.type === 'position' && c.position)
    if (drags.length === 0) return
    setMoved((prev) => {
      const next = new Map(prev)
      for (const c of drags) if (c.type === 'position' && c.position) next.set(c.id, c.position)
      return next
    })
  }, [])

  const flowNodes = useMemo<FlowNode[]>(() => {
    if (!layout) return []
    // Bands come first and sit underneath everything else.
    const bands: LayerBandNode[] = layout.bands.map((band) => ({
      id: BAND_PREFIX + band.layer,
      type: 'layerBand',
      position: { x: band.x, y: band.y },
      data: { ...band, count: counts[band.layer] },
      draggable: false,
      selectable: false,
      focusable: false,
      zIndex: -1,
    }))
    const boxes: GraphFlowNode[] = layout.forView.nodes.map((n) => ({
      id: n.id,
      type: 'graphNode',
      position: moved.get(n.id) ?? layout.positions.get(n.id) ?? { x: 0, y: 0 },
      data: {
        ...n,
        selected: n.id === selectedNodeId,
        dimmed: flowReps !== null && !flowReps.has(n.id),
        onToggle: toggle,
      },
    }))
    return [...bands, ...boxes]
  }, [layout, moved, selectedNodeId, flowReps, toggle, counts])

  const flowEdges = useMemo<Edge[]>(() => {
    if (!layout) return []
    return layout.forView.edges.map((e) => {
      const style = EDGE_STYLES[e.type]
      const inFlow = flow !== null && e.rawIds.some((id) => flow.edges.has(id))
      const dimmed = flow !== null && !inFlow
      const width = e.type === 'contains' ? 1 : Math.min(1 + Math.log2(e.count), 4)
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label:
          e.type === 'contains' || dimmed ? undefined : e.count > 1 ? `${style.label} ×${e.count}` : style.label,
        labelStyle: { fontSize: 9, fill: style.color },
        labelBgStyle: { fill: '#f8fafc' },
        animated: inFlow,
        zIndex: inFlow ? 1 : 0,
        style: {
          stroke: style.color,
          strokeWidth: inFlow ? width + 1.5 : width,
          strokeDasharray: e.confidence === 'inferred' || e.type === 'contains' ? '4 3' : undefined,
          opacity: dimmed ? 0.12 : 1,
        },
        markerEnd: e.type === 'contains' ? undefined : { type: MarkerType.ArrowClosed, color: style.color },
      }
    })
  }, [layout, flow])

  const toggleEdgeType = (type: EdgeType) =>
    setEdgeTypes((prev) => {
      const next = new Set(prev)
      if (next.has(type)) next.delete(type)
      else next.add(type)
      return next
    })

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center gap-1 border-b border-border bg-card px-3 py-2 text-xs">
        <span className="mr-1 font-medium text-muted-foreground">Edges:</span>
        {ALL_EDGE_TYPES.map((type) => (
          <button
            key={type}
            onClick={() => toggleEdgeType(type)}
            className={cn(
              'rounded-full border px-2 py-0.5',
              edgeTypes.has(type) ? 'bg-card' : 'bg-muted text-muted-foreground line-through',
            )}
            style={{ borderColor: EDGE_STYLES[type].color }}
          >
            {EDGE_STYLES[type].label}
          </button>
        ))}
        <span className="ml-auto flex gap-1">
          <Button
            variant={traceOn ? 'default' : 'outline'}
            size="sm"
            onClick={() => setTraceOn((on) => !on)}
            title="When a box is selected, highlight everything that leads to it and everything it leads to"
          >
            Trace flow
          </Button>
          {!rootFlow && (
            <>
              <Button variant="outline" size="sm" onClick={() => setExpanded(initialExpanded(index))}>
                Collapse all
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  setExpanded(new Set([...index.nodes.keys()].filter((id) => id.startsWith('folder:'))))
                }
              >
                Expand folders
              </Button>
            </>
          )}
        </span>
      </div>
      {rootFlow && (
        <div className="flex items-center gap-2 border-b border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs text-indigo-900">
          <span>
            Showing only the request flow through{' '}
            <strong>{index.nodes.get(flowRootId ?? '')?.label ?? flowRootId}</strong> ({view.nodes.length} boxes):
            what leads to it, and what it leads to.
          </span>
          <Button size="sm" variant="outline" className="ml-auto" onClick={onExitFlow}>
            Back to the folder map
          </Button>
        </div>
      )}
      <div className="relative flex-1">
        {tooBig ? (
          <div className="flex h-full items-center justify-center p-8 text-center text-sm text-muted-foreground">
            {view.nodes.length} boxes would be on screen, which is too many to read. Collapse some
            folders (or use “Collapse all”).
          </div>
        ) : (
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            nodeTypes={nodeTypes}
            onNodesChange={onNodesChange}
            onNodeClick={(_, node) =>
              onSelectNode(node.id === ROOT_ID || node.id.startsWith(BAND_PREFIX) ? null : node.id)
            }
            onNodeDoubleClick={(_, node) => !node.id.startsWith(BAND_PREFIX) && toggle(node.id)}
            onPaneClick={() => onSelectNode(null)}
            nodesConnectable={false}
            minZoom={0.05}
            proOptions={{ hideAttribution: true }}
          >
            <Background gap={24} color="#e2e8f0" />
            <Controls showInteractive={false} />
            <MiniMap
              pannable
              zoomable
              nodeColor={(n) => {
                const node = n as FlowNode
                return node.type === 'layerBand'
                  ? LAYER_STYLES[node.data.layer].bg
                  : nodeColors(node.data.node).border
              }}
            />
          </ReactFlow>
        )}
        {layingOut && (
          <div className="absolute top-2 left-1/2 -translate-x-1/2 rounded bg-card px-2 py-1 text-xs shadow">
            Laying out…
          </div>
        )}
        <Legend />
      </div>
    </div>
  )
}

function Legend() {
  return (
    <div className="pointer-events-none absolute bottom-2 left-14 flex max-w-[60%] flex-wrap gap-1 rounded-md bg-card/90 p-1.5 text-[10px] shadow">
      {LEGEND.map((item) => (
        <span key={item.key} className="flex items-center gap-1">
          <span
            className="inline-block h-2.5 w-2.5 rounded-sm border"
            style={{ background: item.bg, borderColor: item.border }}
          />
          {item.label}
        </span>
      ))}
      <span className="flex items-center gap-1 text-muted-foreground">- - - inferred</span>
    </div>
  )
}
