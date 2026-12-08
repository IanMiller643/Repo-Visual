import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { CodeViewer } from '@/features/code/CodeViewer'
import { NodeDetails } from '@/features/details/NodeDetails'
import { ExplainPanel } from '@/features/findings/ExplainPanel'
import { FindingsPanel } from '@/features/findings/FindingsPanel'
import { StructureView } from '@/features/structure/StructureView'
import { useJob } from '@/hooks/useJob'
import { api, type Finding, type GraphNode, type Job } from '@/lib/api'
import { STATUS_VARIANT } from '@/lib/display'
import { cn } from '@/lib/utils'

const NO_NODES: string[] = []

export function AnalysisPage() {
  const { jobId = '' } = useParams()
  const job = useJob(jobId)

  if (job.isPending) return <Centered>Loading…</Centered>
  if (job.isError) return <Centered>Couldn't load this analysis: {job.error.message}</Centered>
  if (job.data.status !== 'completed') return <Progress job={job.data} />
  return <Results job={job.data} />
}

function Centered({ children }: { children: React.ReactNode }) {
  return <div className="flex h-full items-center justify-center p-8 text-sm">{children}</div>
}

function Progress({ job }: { job: Job }) {
  const failed = job.status === 'failed'
  return (
    <div className="mx-auto max-w-xl space-y-4 px-4 py-16">
      <Link to="/" className="text-sm text-primary hover:underline">
        ← Back
      </Link>
      <h2 className="text-xl font-semibold break-all">{job.repo_url}</h2>
      <div className="flex items-center gap-2">
        <Badge variant={STATUS_VARIANT[job.status]}>{job.status}</Badge>
        <span className="text-sm text-muted-foreground">{job.message}</span>
      </div>
      {!failed && (
        <div className="h-2 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary transition-all" style={{ width: `${job.progress}%` }} />
        </div>
      )}
      {failed && (
        <pre className="rounded-md bg-red-50 p-3 text-sm whitespace-pre-wrap text-red-800">{job.error}</pre>
      )}
    </div>
  )
}

type Tab = 'findings' | 'details'

function Results({ job }: { job: Job }) {
  const graph = useQuery({ queryKey: ['graph', job.id], queryFn: () => api.getGraph(job.id) })
  const findings = useQuery({ queryKey: ['findings', job.id], queryFn: () => api.getFindings(job.id) })
  const [tab, setTab] = useState<Tab>('findings')
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [selectedFinding, setSelectedFinding] = useState<Finding | null>(null)
  // The node whose request flow the map shows on its own (instead of the folder map).
  const [flowRootId, setFlowRootId] = useState<string | null>(null)
  const [codeTarget, setCodeTarget] = useState<{ path: string; line: number | null; end: number | null } | null>(null)

  if (graph.isPending || findings.isPending) return <Centered>Loading graph…</Centered>
  if (graph.isError) return <Centered>{graph.error.message}</Centered>
  if (findings.isError) return <Centered>{findings.error.message}</Centered>

  const summary = job.summary
  const nodeById = (id: string) => graph.data.nodes.find((n) => n.id === id)
  const showCode = (node: GraphNode | undefined) => {
    // A table has no file of its own: show the ORM model class that defines it.
    if (node?.type === 'table') node = nodeById(((node.meta.models as string[] | undefined) ?? [])[0] ?? '')
    if (node?.path && node.type !== 'folder') setCodeTarget({ path: node.path, line: node.line, end: node.end_line })
  }
  const selectNode = (id: string | null) => {
    setSelectedNodeId(id)
    if (!id) return
    setTab('details')
    showCode(nodeById(id))
  }

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center gap-3 border-b border-border bg-card px-4 py-2">
        <Link to="/" className="text-muted-foreground hover:text-foreground" aria-label="Back">
          <ArrowLeft size={18} />
        </Link>
        <h1 className="font-semibold">{job.repo_url.replace('https://github.com/', '')}</h1>
        {job.commit_sha && <code className="text-xs text-muted-foreground">{job.commit_sha.slice(0, 7)}</code>}
        {summary && (
          <div className="ml-auto flex flex-wrap gap-1 text-xs">
            <Badge>{summary.files} files</Badge>
            <Badge variant={summary.findings ? 'warning' : 'success'}>{summary.findings} findings</Badge>
            {summary.unresolved_imports > 0 && (
              <Badge variant="error" title="Imports that look like project code but couldn't be found">
                {summary.unresolved_imports} unresolved imports
              </Badge>
            )}
            {summary.unmatched_http_calls > 0 && (
              <Badge variant="outline" title="Frontend HTTP calls with no matching backend route">
                {summary.unmatched_http_calls} unmatched API calls
              </Badge>
            )}
            {summary.parse_errors > 0 && (
              <Badge variant="outline" title="Files that couldn't be fully parsed">
                {summary.parse_errors} parse errors
              </Badge>
            )}
          </div>
        )}
      </header>

      <div className="flex min-h-0 flex-1">
        <main className="min-w-0 flex-1">
          <StructureView
            graph={graph.data}
            findings={findings.data}
            selectedNodeId={selectedNodeId}
            focusNodeIds={selectedFinding?.node_ids ?? NO_NODES}
            flowRootId={flowRootId}
            onExitFlow={() => setFlowRootId(null)}
            onSelectNode={selectNode}
          />
        </main>

        <aside className="flex w-[420px] shrink-0 flex-col border-l border-border bg-card">
          <div className="flex border-b border-border text-sm">
            {(['findings', 'details'] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={cn(
                  'flex-1 py-2 capitalize',
                  tab === t ? 'border-b-2 border-primary font-medium' : 'text-muted-foreground',
                )}
              >
                {t === 'findings' ? `Findings (${findings.data.length})` : 'Details'}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {tab === 'findings' &&
              (selectedFinding ? (
                <div>
                  <button
                    className="flex items-center gap-1 px-3 pt-3 text-xs text-primary hover:underline"
                    onClick={() => setSelectedFinding(null)}
                  >
                    <ArrowLeft size={12} /> All findings
                  </button>
                  <h3 className="px-3 pt-2 font-semibold">{selectedFinding.title}</h3>
                  <p className="px-3 pt-1 text-sm whitespace-pre-wrap">{selectedFinding.message}</p>
                  <ExplainPanel key={selectedFinding.id} jobId={job.id} finding={selectedFinding} />
                </div>
              ) : (
                <FindingsPanel
                  findings={findings.data}
                  selectedId={null}
                  onSelect={(f) => {
                    setFlowRootId(null) // a finding is shown on the folder map
                    setSelectedFinding(f)
                  }}
                />
              ))}
            {tab === 'details' &&
              (selectedNodeId ? (
                <NodeDetails
                  graph={graph.data}
                  nodeId={selectedNodeId}
                  onSelectNode={selectNode}
                  onViewCode={showCode}
                  onShowFlow={setFlowRootId}
                />
              ) : (
                <p className="p-3 text-sm text-muted-foreground">Click a box on the map to see its details.</p>
              ))}
          </div>
        </aside>
      </div>

      {codeTarget && (
        <div className="flex h-[40%] flex-col border-t border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-3 py-1 text-xs">
            <span className="font-medium">{codeTarget.path}</span>
            <Button variant="ghost" size="icon" onClick={() => setCodeTarget(null)} aria-label="Close code">
              <X size={14} />
            </Button>
          </div>
          <div className="min-h-0 flex-1">
            <CodeViewer jobId={job.id} path={codeTarget.path} line={codeTarget.line} endLine={codeTarget.end} />
          </div>
        </div>
      )}
    </div>
  )
}
