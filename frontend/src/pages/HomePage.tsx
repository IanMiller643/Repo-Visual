import { useMutation, useQuery } from '@tanstack/react-query'
import { GitBranch } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import { STATUS_VARIANT } from '@/lib/display'

const EXAMPLE = 'https://github.com/fastapi/full-stack-fastapi-template'

export function HomePage() {
  const [url, setUrl] = useState('')
  const navigate = useNavigate()
  const recent = useQuery({ queryKey: ['jobs'], queryFn: api.listAnalyses })
  const create = useMutation({
    mutationFn: api.createAnalysis,
    onSuccess: (job) => navigate(`/analyses/${job.id}`),
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate(url.trim())
  }

  return (
    // The home page uses green as its accent color instead of the app-wide indigo.
    <div className="mx-auto max-w-3xl space-y-6 px-4 py-12 [--color-primary:#15803d]">
      <header className="space-y-2">
        <h1 className="flex items-center gap-2 text-3xl font-bold">
          <GitBranch className="text-primary" /> Repo Visual
        </h1>
        <p className="text-muted-foreground">
          Welcome to Repo-Visual! Paste a GitHub link to a React + FastAPI + PostgreSQL project. Repo-Visual will read through the code its code, map out how it's organized, and display its overall structure so you get a better sense of what the code base is doing.
        </p>
      </header>

      <Card>
        <CardContent className="pt-4">
          <form onSubmit={submit} className="flex gap-2">
            <Input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder={EXAMPLE}
              aria-label="GitHub repository URL"
              required
            />
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? 'Starting…' : 'Analyze'}
            </Button>
          </form>
          {create.isError && <p className="mt-2 text-sm text-destructive">{create.error.message}</p>}
          <button className="mt-2 text-xs text-primary hover:underline" onClick={() => setUrl(EXAMPLE)}>
            Try the official full-stack FastAPI template
          </button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Recent analyses</CardTitle>
        </CardHeader>
        <CardContent>
          {recent.isPending && <p className="text-sm text-muted-foreground">Loading…</p>}
          {recent.isError && (
            <p className="text-sm text-destructive">
              Can't reach the backend ({recent.error.message}). Is it running on port 8000?
            </p>
          )}
          {recent.data?.length === 0 && <p className="text-sm text-muted-foreground">None yet.</p>}
          <ul className="divide-y divide-border">
            {recent.data?.map((job) => (
              <li key={job.id}>
                <Link
                  to={`/analyses/${job.id}`}
                  className="flex items-center justify-between gap-2 py-2 text-sm hover:underline"
                >
                  <span className="truncate">{job.repo_url.replace('https://github.com/', '')}</span>
                  <span className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
                    {new Date(job.created_at).toLocaleString()}
                    <Badge variant={STATUS_VARIANT[job.status]}>{job.status}</Badge>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  )
}
