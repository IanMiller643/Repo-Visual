import { DiffEditor } from '@monaco-editor/react'
import { useQuery } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { api, type Finding } from '@/lib/api'
import { extractRefactor, languageFor } from '@/lib/display'

type Status = 'idle' | 'streaming' | 'done' | 'error'

/** Render with `key={finding.id}` so each finding starts with fresh state. */
export function ExplainPanel({ jobId, finding }: { jobId: string; finding: Finding }) {
  const [status, setStatus] = useState<Status>('idle')
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [redacted, setRedacted] = useState<string[]>([])
  const sourceRef = useRef<EventSource | null>(null)

  // Stop streaming if the panel goes away
  useEffect(() => () => sourceRef.current?.close(), [])

  const start = () => {
    sourceRef.current?.close()
    setText('')
    setError(null)
    setStatus('streaming')
    const source = new EventSource(api.explainUrl(jobId, finding.id))
    sourceRef.current = source
    source.addEventListener('delta', (e) => {
      const chunk = JSON.parse((e as MessageEvent<string>).data) as string
      setText((prev) => prev + chunk)
    })
    source.addEventListener('redacted', (e) => {
      setRedacted(JSON.parse((e as MessageEvent<string>).data) as string[])
    })
    source.addEventListener('done', () => {
      source.close() // important: otherwise EventSource reconnects and asks the AI again
      setStatus((s) => (s === 'error' ? s : 'done'))
    })
    source.addEventListener('error', (e) => {
      source.close()
      const data = (e as MessageEvent<string>).data
      setError(data || 'Connection to the server was lost.')
      setStatus('error')
    })
  }

  const refactor = status === 'done' ? extractRefactor(text) : null
  // Show the explanation without the long refactor block; that goes in the diff view.
  const prose = text.replace(/```refactor:[\s\S]*?(```|$)/, '_(suggested refactor shown below)_')

  return (
    <div className="space-y-2 p-3">
      <div className="flex items-center gap-2">
        <Button size="sm" onClick={start} disabled={status === 'streaming'}>
          <Sparkles size={14} />
          {status === 'idle' ? 'Explain with AI' : status === 'streaming' ? 'Thinking…' : 'Ask again'}
        </Button>
        {redacted.length > 0 && (
          <Badge variant="warning" title={redacted.join(', ')}>
            {redacted.length} secret(s) redacted before sending
          </Badge>
        )}
      </div>
      {status === 'idle' && (
        <p className="text-xs text-muted-foreground">
          The rules engine found this problem. The AI explains it in plain language and proposes a
          refactor. Relevant files are sent to the model after secrets are removed.
        </p>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {text && (
        <div className="prose-ai text-sm">
          <Markdown>{prose}</Markdown>
        </div>
      )}
      {refactor && <RefactorDiff jobId={jobId} path={refactor.path} proposed={refactor.code} />}
    </div>
  )
}

function RefactorDiff({ jobId, path, proposed }: { jobId: string; path: string; proposed: string }) {
  const original = useQuery({
    queryKey: ['file', jobId, path],
    queryFn: () => api.getFile(jobId, path),
    retry: false,
  })
  return (
    <div className="rounded-md border border-border">
      <div className="border-b border-border px-2 py-1 text-xs font-medium">
        Suggested refactor: {path} <span className="text-muted-foreground">(before → after)</span>
      </div>
      <div className="h-96">
        <DiffEditor
          height="100%"
          language={languageFor(path)}
          original={original.data?.content ?? ''}
          modified={proposed}
          options={{ readOnly: true, renderSideBySide: false, minimap: { enabled: false }, fontSize: 12 }}
        />
      </div>
    </div>
  )
}
