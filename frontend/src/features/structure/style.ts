import type { EdgeType, GraphNode } from '@/lib/api'
import type { Layer } from './buildView'

/** Colours by role. Files use their role (routes, models...), symbols their type. */
const ROLE_COLORS: Record<string, { bg: string; border: string; label: string }> = {
  folder: { bg: '#f1f5f9', border: '#94a3b8', label: 'Folder' },
  page: { bg: '#e0e7ff', border: '#4f46e5', label: 'Page' },
  component: { bg: '#dbeafe', border: '#3b82f6', label: 'Component' },
  hook: { bg: '#cffafe', border: '#0891b2', label: 'Hook' },
  api_client: { bg: '#ffedd5', border: '#ea580c', label: 'API client' },
  routes: { bg: '#dcfce7', border: '#16a34a', label: 'Routes' },
  route: { bg: '#dcfce7', border: '#16a34a', label: 'Route' },
  schemas: { bg: '#f3e8ff', border: '#9333ea', label: 'Schemas' },
  schema: { bg: '#f3e8ff', border: '#9333ea', label: 'Schema' },
  service: { bg: '#ccfbf1', border: '#0d9488', label: 'Service' },
  models: { bg: '#fef3c7', border: '#d97706', label: 'Models' },
  orm_model: { bg: '#fef3c7', border: '#d97706', label: 'ORM model' },
  table: { bg: '#fde68a', border: '#b45309', label: 'Table' },
  util: { bg: '#f5f5f4', border: '#78716c', label: 'Utility' },
  test: { bg: '#fafafa', border: '#d4d4d4', label: 'Test' },
  types: { bg: '#fafafa', border: '#a3a3a3', label: 'Types' },
  config: { bg: '#fafafa', border: '#a3a3a3', label: 'Config' },
  module: { bg: '#ffffff', border: '#cbd5e1', label: 'Module' },
  unresolved: { bg: '#fee2e2', border: '#dc2626', label: 'Unresolved' },
}

export function nodeColors(node: Pick<GraphNode, 'type' | 'role'>) {
  return ROLE_COLORS[node.role] ?? ROLE_COLORS[node.type] ?? ROLE_COLORS.module
}

export const LEGEND = [
  'folder', 'page', 'component', 'hook', 'api_client', 'route', 'schema', 'service',
  'orm_model', 'table', 'util', 'unresolved',
].map((key) => ({ key, ...ROLE_COLORS[key] }))

/** The three bands of the map. */
export const LAYER_STYLES: Record<
  Layer,
  { title: string; tech: string; unit: string; bg: string; border: string; text: string; empty: string }
> = {
  frontend: {
    title: 'Frontend',
    tech: 'React · runs in the browser',
    unit: 'file',
    bg: 'rgba(59, 130, 246, 0.05)',
    border: '#93c5fd',
    text: '#1d4ed8',
    empty: 'No TypeScript/JavaScript files found.',
  },
  backend: {
    title: 'Backend',
    tech: 'FastAPI · runs on the server',
    unit: 'file',
    bg: 'rgba(22, 163, 74, 0.05)',
    border: '#86efac',
    text: '#15803d',
    empty: 'No Python files found.',
  },
  database: {
    title: 'Database',
    tech: 'PostgreSQL · tables defined by the ORM models',
    unit: 'table',
    bg: 'rgba(217, 119, 6, 0.06)',
    border: '#fcd34d',
    text: '#b45309',
    empty: 'No tables found: no SQLAlchemy/SQLModel models were detected.',
  },
}

export const EDGE_STYLES: Record<EdgeType, { color: string; label: string }> = {
  contains: { color: '#cbd5e1', label: 'contains' },
  imports: { color: '#64748b', label: 'imports' },
  renders: { color: '#3b82f6', label: 'renders' },
  calls: { color: '#0d9488', label: 'calls' },
  http_request: { color: '#ea580c', label: 'HTTP request' },
  uses_schema: { color: '#9333ea', label: 'uses schema' },
  reads_table: { color: '#d97706', label: 'reads table' },
  writes_table: { color: '#b91c1c', label: 'writes table' },
  references: { color: '#92400e', label: 'references' },
}

export const ALL_EDGE_TYPES = Object.keys(EDGE_STYLES) as EdgeType[]
