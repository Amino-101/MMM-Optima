import { memo } from 'react'
import { fmtNum } from '../utils'

export const DarkTooltip = memo(function DarkTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded border border-line bg-surface-sunken px-3 py-2 shadow-xl">
      <p className="mb-1.5 text-xs text-text-muted">{label}</p>
      {payload.map((p: any, i: number) => (
        <div key={i} className="flex items-center gap-2">
          <div className="h-2 w-2 shrink-0 rounded-full" style={{ background: p.color ?? p.fill }} />
          <span className="text-xs text-text-secondary">{p.name}:</span>
          <span className="text-xs font-semibold text-text">
            {typeof p.value === 'number' ? fmtNum(p.value) : p.value}
          </span>
        </div>
      ))}
    </div>
  )
})
