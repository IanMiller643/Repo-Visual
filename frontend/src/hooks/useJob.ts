import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { api, type Job } from '@/lib/api'

const FINISHED = new Set(['completed', 'failed'])

/**
 * Loads a job and keeps it live: while the job is running we listen to the
 * backend's Server-Sent Events stream and write each update into the query cache.
 */
export function useJob(jobId: string) {
  const queryClient = useQueryClient()
  const query = useQuery({ queryKey: ['job', jobId], queryFn: () => api.getAnalysis(jobId) })
  const status = query.data?.status

  useEffect(() => {
    if (!status || FINISHED.has(status)) return
    const source = new EventSource(api.eventsUrl(jobId))
    source.addEventListener('progress', (event) => {
      const job = JSON.parse((event as MessageEvent<string>).data) as Job
      queryClient.setQueryData(['job', jobId], job)
      // EventSource reconnects automatically when a stream ends; stop it ourselves.
      if (FINISHED.has(job.status)) source.close()
    })
    source.onerror = () => {
      source.close()
      void queryClient.invalidateQueries({ queryKey: ['job', jobId] })
    }
    return () => source.close()
  }, [jobId, status, queryClient])

  return query
}
