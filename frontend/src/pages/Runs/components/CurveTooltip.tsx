import { memo } from 'react'
import { fmtNum, fmtSpend } from '../utils'

export const CurveTooltip = memo(function CurveTooltip({ active, payload, currentSpend }: {
  active?: boolean; payload?: any[]; currentSpend?: number
}) {
  if (!active || !payload?.length) return null
  const spend = payload[0]?.payload?.spend ?? 0
  const response = payload[0]?.value ?? 0
  const marginal = payload[0]?.payload?.marginal_response ?? 0
  return (
    <div className="rounded border border-line bg-surface-sunken px-3 py-2.5 shadow-xl">
      <p data-numeric className="mb-1 text-xs font-medium text-text-secondary">Spend: {fmtSpend(spend)}</p>
      <p className="text-xs text-text-muted">Response: <span data-numeric className="text-text">{fmtNum(response)}</span></p>
      <p className="text-xs text-text-muted">Marginal: <span data-numeric className="text-text">{marginal.toFixed(4)}</span></p>
      {currentSpend != null && Math.abs(spend - currentSpend) < (currentSpend * 0.05) && (
        <p className="mt-1 text-xs text-accent">← current spend</p>
      )}
    </div>
  )
})
