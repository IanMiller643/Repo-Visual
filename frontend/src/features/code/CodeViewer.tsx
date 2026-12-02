import Editor, { type OnMount } from '@monaco-editor/react'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { api } from '@/lib/api'
import { languageFor } from '@/lib/display'

type EditorInstance = Parameters<OnMount>[0]

/** Read-only view of one analysed file, scrolled to (and highlighting) a line range. */
export function CodeViewer({
  jobId,
  path,
  line,
  endLine,
}: {
  jobId: string
  path: string
  line?: number | null
  endLine?: number | null
}) {
  const file = useQuery({ queryKey: ['file', jobId, path], queryFn: () => api.getFile(jobId, path) })
  const editorRef = useRef<EditorInstance | null>(null)

  const reveal = () => {
    const editor = editorRef.current
    if (!editor || !line) return
    editor.revealLineInCenter(line)
    editor.setSelection({
      startLineNumber: line,
      startColumn: 1,
      endLineNumber: endLine ?? line,
      endColumn: 1000,
    })
  }
  useEffect(reveal, [line, endLine, file.data])

  if (file.isPending) return <p className="p-3 text-sm text-muted-foreground">Loading code…</p>
  if (file.isError) return <p className="p-3 text-sm text-destructive">{file.error.message}</p>

  return (
    <Editor
      height="100%"
      path={`${jobId}/${path}`}
      language={languageFor(path)}
      value={file.data.content}
      options={{ readOnly: true, minimap: { enabled: false }, fontSize: 12, scrollBeyondLastLine: false }}
      onMount={(editor) => {
        editorRef.current = editor
        reveal()
      }}
    />
  )
}
