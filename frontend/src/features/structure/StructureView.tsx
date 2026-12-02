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
import { ancestorsOf, buildView, indexGraph, initialExpanded, ROOT_ID } from './buildView'
import { GraphNodeCard, type GraphFlowNode } from './GraphNodeCard'
import { computeLayout } from './layout'
import { ALL_EDGE_TYPES, EDGE_STYLES, LEGEND, nodeColors } from './style'

const nodeTypes = { graphNode: GraphNodeCard }
const MAX_VISIBLE = 600

interface Props {
  graph: Graph
  findings: Finding[]
  selectedNodeId: string | null
  focusNodeIds: string[]
  onSelectNode: (id: string | null) => void
}

export function StructureView(props: Props) {
  return (
    <ReactFlowProvider>
      <StructureCanvas {...props} />
    </ReactFlowProvider>
  )
}

function StructureCanvas({ graph, findings, selectedNodeId, focusNodeIds, onSelectNode }: Props) {
  const index = useMemo(() => indexGraph(graph), [graph])
  const [expanded, setExpanded] = useState(() => initialExpanded(index))
  const [edgeTypes, setEdgeTypes] = useState<Set<EdgeType>>(() => new Set(ALL_EDGE_TYPES))
  const { fitView } = useReactFlow()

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

  const view = useMemo(
    () => buildView(index, expanded, edgeTypes, new Set(focusNodeIds), findings),
    [index, expanded, edgeTypes, focusNodeIds, findings],
  )
  const tooBig = view.nodes.length > MAX_VISIBLE

  // ELK runs asynchronously (it's an external system), so the effect only stores its
  // result; everything else below is derived from `layout` during render.
  const [layout, setLayout] = useState<{ forView: typeof view; positions: Map<string, { x: number; y: number }> } | null>(null)
  // Positions of nodes the user dragged by hand (cleared on every new layout).
  const [moved, setMoved] = useState<Map<string, { x: number; y: number }>>(() => new Map())
  useEffect(() => {
    if (tooBig) return
    let cancelled = false
    computeLayout(
      view.nodes.map((n) => n.id),
      view.edges,
    ).then((positions) => {
      if (cancelled) return
      setLayout({ forView: view, positions })
      setMoved(new Map())
      requestAnimationFrame(() => void fitView({ padding: 0.1, duration: 300 }))
    })
    return () => {
      cancelled = true
    }
  }, [view, tooBig, fitView])
  const layingOut = !tooBig && layout?.forView !== view

  const onNodesChange = useCallback((changes: NodeChangeset<GraphFlowNode>) => {
    const drags = changes.toArray().filter((c) => c.type === 'position' && c.position)
    if (drags.length === 0) return
    setMoved((prev) => {
      const next = new Map(prev)
      for (const c of drags) if (c.type === 'position' && c.position) next.set(c.id, c.position)
      return next
    })
  }, [])

  const flowNodes = useMemo<GraphFlowNode[]>(() => {
    if (!layout) return []
    return layout.forView.nodes.map((n) => ({
      id: n.id,
      type: 'graphNode',
      position: moved.get(n.id) ?? layout.positions.get(n.id) ?? { x: 0, y: 0 },
      data: { ...n, selected: n.id === selectedNodeId, onToggle: toggle },
    }))
  }, [layout, moved, selectedNodeId, toggle])

  const flowEdges = useMemo<Edge[]>(() => {
    if (!layout) return []
    return layout.forView.edges.map((e) => {
      const style = EDGE_STYLES[e.type]
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.type === 'contains' ? undefined : e.count > 1 ? `${style.label} ×${e.count}` : style.label,
        labelStyle: { fontSize: 9, fill: style.color },
        labelBgStyle: { fill: '#f8fafc' },
        style: {
          stroke: style.color,
          strokeWidth: e.type === 'contains' ? 1 : Math.min(1 + Math.log2(e.count), 4),
          strokeDasharray: e.confidence === 'inferred' || e.type === 'contains' ? '4 3' : undefined,
        },
        markerEnd: e.type === 'contains' ? undefined : { type: MarkerType.ArrowClosed, color: style.color },
      }
    })
  }, [layout])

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
        </span>
      </div>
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
            onNodeClick={(_, node) => onSelectNode(node.id === ROOT_ID ? null : node.id)}
            onNodeDoubleClick={(_, node) => toggle(node.id)}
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
              nodeColor={(n) => nodeColors((n as unknown as GraphFlowNode).data.node).border}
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
