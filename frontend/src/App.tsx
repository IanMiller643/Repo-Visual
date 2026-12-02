import { lazy, Suspense } from 'react'
import { Route, Routes } from 'react-router-dom'
import { HomePage } from '@/pages/HomePage'

// The analysis page pulls in big libraries (React Flow, ELK, Monaco), so load it on demand.
const AnalysisPage = lazy(() =>
  import('@/pages/AnalysisPage').then((m) => ({ default: m.AnalysisPage })),
)

export default function App() {
  return (
    <Suspense fallback={<div className="p-8 text-sm text-muted-foreground">Loading…</div>}>
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/analyses/:jobId" element={<AnalysisPage />} />
      </Routes>
    </Suspense>
  )
}
