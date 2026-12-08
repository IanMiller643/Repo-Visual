// Types mirror the backend's Pydantic schemas (backend/app/schemas/analysis.py).

export const API_URL: string = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export type JobStatus = 'queued' | 'cloning' | 'analyzing' | 'saving' | 'completed' | 'failed'

export interface Job {
  id: string
  repo_url: string
  status: JobStatus
  progress: number
  message: string
  error: string | null
  commit_sha: string | null
  summary: JobSummary | null
  created_at: string
  updated_at: string
}

export interface JobSummary {
  files: number
  languages: Record<string, number>
  node_types: Record<string, number>
  edge_types: Record<string, number>
  findings: number
  unresolved_imports: number
  unmatched_http_calls: number
  parse_errors: number
  skipped_files: { path: string; reason: string }[]
}

export type NodeType =
  | 'folder'
  | 'file'
  | 'component'
  | 'hook'
  | 'api_client'
  | 'route'
  | 'schema'
  | 'service'
  | 'orm_model'
  | 'table'
  | 'unresolved'

export type EdgeType =
  | 'contains'
  | 'imports'
  | 'renders'
  | 'calls'
  | 'http_request'
  | 'uses_schema'
  | 'reads_table'
  | 'writes_table'
  | 'references'

export interface GraphNode {
  id: string
  type: NodeType
  role: string
  label: string
  path: string | null
  line: number | null
  end_line: number | null
  meta: Record<string, unknown>
}

export interface GraphEdge {
  id: number
  source: string
  target: string
  type: EdgeType
  confidence: 'confirmed' | 'inferred'
  meta: Record<string, unknown>
}

/** A column of a table (or ORM model), from `meta.columns`. Inherited columns come first. */
export interface TableColumn {
  name: string
  type: string
  line: number
  pk?: boolean
  fk?: string // "user.id"
  unique?: boolean
  nullable?: boolean
}

/** An ORM relationship (`items = Relationship(...)`), from `meta.relationships`. */
export interface TableRelationship {
  name: string
  line: number
  target: string | null // the model class it points at
  many: boolean
  back_populates?: string
}

export function tableShape(node: GraphNode) {
  return {
    columns: (node.meta.columns as TableColumn[] | undefined) ?? [],
    relationships: (node.meta.relationships as TableRelationship[] | undefined) ?? [],
  }
}

export interface Graph {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface Finding {
  id: number
  rule_id: string
  severity: 'info' | 'warning' | 'error'
  title: string
  message: string
  node_ids: string[]
  meta: Record<string, unknown>
}

export interface SourceFile {
  path: string
  content: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') detail = body.detail
      else if (Array.isArray(body.detail)) detail = body.detail.map((d: { msg: string }) => d.msg).join('; ')
    } catch {
      /* not JSON */
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  createAnalysis: (repoUrl: string) =>
    request<Job>('/analyses', { method: 'POST', body: JSON.stringify({ repo_url: repoUrl }) }),
  listAnalyses: () => request<Job[]>('/analyses'),
  getAnalysis: (id: string) => request<Job>(`/analyses/${id}`),
  getGraph: (id: string) => request<Graph>(`/analyses/${id}/graph`),
  getFindings: (id: string) => request<Finding[]>(`/analyses/${id}/findings`),
  getFile: (id: string, path: string) =>
    request<SourceFile>(`/analyses/${id}/files?path=${encodeURIComponent(path)}`),
  eventsUrl: (id: string) => `${API_URL}/analyses/${id}/events`,
  explainUrl: (id: string, findingId: number) =>
    `${API_URL}/analyses/${id}/findings/${findingId}/explain`,
}
