import { memo } from 'react'
import { fmtNum } from '../utils'

export const StackedTooltip = memo(function StackedTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null
  const total = payload.reduce((s: number, p: any) => s + (p.value ?? 0), 0)
  return (
    <div className="rounded border border-line bg-surface-sunken px-3 py-2.5 shadow-xl max-w-[220px]">
      <p className="mb-1.5 text-xs text-text-muted">{label}</p>
      {[...payload].reverse().map((p: any, i: number) => (
        <div key={i} className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-1.5 min-w-0">
            <div className="h-2 w-2 shrink-0 rounded-full" style={{ background: p.fill }} />
            <span className="truncate text-xs text-text-secondary">{p.name}</span>
          </div>
          <span data-numeric className="shrink-0 text-xs font-semibold text-text">{fmtNum(p.value)}</span>
        </div>
      ))}
      <div className="mt-1.5 flex items-center justify-between border-t border-line pt-1.5">
        <span className="text-xs text-text-muted">Total</span>
        <span data-numeric className="text-xs font-semibold text-text">{fmtNum(total)}</span>
      </div>
    </div>
  )
})
