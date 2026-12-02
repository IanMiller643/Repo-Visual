import type { EdgeType, GraphNode } from '@/lib/api'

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

export const EDGE_STYLES: Record<EdgeType, { color: string; label: string }> = {
  contains: { color: '#cbd5e1', label: 'contains' },
  imports: { color: '#64748b', label: 'imports' },
  renders: { color: '#3b82f6', label: 'renders' },
  calls: { color: '#0d9488', label: 'calls' },
  http_request: { color: '#ea580c', label: 'HTTP request' },
  uses_schema: { color: '#9333ea', label: 'uses schema' },
  reads_table: { color: '#d97706', label: 'reads table' },
  writes_table: { color: '#b91c1c', label: 'writes table' },
}

export const ALL_EDGE_TYPES = Object.keys(EDGE_STYLES) as EdgeType[]
