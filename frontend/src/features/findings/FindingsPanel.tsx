import { Badge } from '@/components/ui/badge'
import type { Finding } from '@/lib/api'
import { RULE_NAMES } from '@/lib/display'
import { cn } from '@/lib/utils'

const SEVERITY_VARIANT = { error: 'error', warning: 'warning', info: 'info' } as const

export function FindingsPanel({
  findings,
  selectedId,
  onSelect,
}: {
  findings: Finding[]
  selectedId: number | null
  onSelect: (finding: Finding | null) => void
}) {
  if (findings.length === 0) {
    return <p className="p-3 text-sm text-muted-foreground">No structural problems found. 🎉</p>
  }
  const groups = new Map<string, Finding[]>()
  for (const f of findings) groups.set(f.rule_id, [...(groups.get(f.rule_id) ?? []), f])

  return (
    <div className="divide-y divide-border">
      {[...groups.entries()].map(([rule, items]) => (
        <section key={rule} className="py-2">
          <h4 className="px-3 pb-1 text-xs font-semibold text-muted-foreground uppercase">
            {RULE_NAMES[rule] ?? rule} ({items.length})
          </h4>
          {items.map((f) => (
            <button
              key={f.id}
              onClick={() => onSelect(f.id === selectedId ? null : f)}
              className={cn(
                'block w-full px-3 py-1.5 text-left text-sm hover:bg-muted',
                f.id === selectedId && 'bg-indigo-50',
              )}
            >
              <div className="flex items-start gap-2">
                <Badge variant={SEVERITY_VARIANT[f.severity]} className="mt-0.5 shrink-0">
                  {f.severity}
                </Badge>
                <span>{f.title}</span>
              </div>
            </button>
          ))}
        </section>
      ))}
    </div>
  )
}
