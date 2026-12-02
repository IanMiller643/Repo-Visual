import type { JobStatus } from './api'

/** Monaco language id for a file path. */
export function languageFor(path: string) {
  if (path.endsWith('.py')) return 'python'
  if (path.endsWith('.ts') || path.endsWith('.tsx')) return 'typescript'
  return 'javascript'
}

export const STATUS_VARIANT: Record<JobStatus, 'success' | 'error' | 'info'> = {
  completed: 'success',
  failed: 'error',
  queued: 'info',
  cloning: 'info',
  analyzing: 'info',
  saving: 'info',
}

export const RULE_NAMES: Record<string, string> = {
  'circular-import': 'Circular imports',
  'route-direct-db': 'Routes using the DB directly',
  'component-direct-fetch': 'Components calling the API',
  'single-feature-util': 'Shared code used by one feature',
  'scattered-feature': 'Scattered features',
}

/** Pull out the ```refactor:<path> block the AI was asked to write. */
export function extractRefactor(text: string): { path: string; code: string } | null {
  const match = /```refactor:([^\n`]+)\n([\s\S]*?)(```|$)/.exec(text)
  return match ? { path: match[1].trim(), code: match[2] } : null
}
