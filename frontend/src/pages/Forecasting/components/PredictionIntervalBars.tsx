import { formatNumber } from '@/lib/utils'

interface PredictionIntervalBarsProps {
  intervals: Record<string, { lower: number; upper: number }>
  pointEstimate: number
}

export function PredictionIntervalBars({ intervals, pointEstimate }: PredictionIntervalBarsProps) {
  const sorted = Object.entries(intervals)
    .map(([level, v]) => ({ level: Number(level), lower: v.lower, upper: v.upper }))
    .sort((a, b) => b.level - a.level)

  if (sorted.length === 0) return null

  const outer = sorted[0]
  const inner = sorted[sorted.length - 1]
  const span = outer.upper - outer.lower || 1
  const estimatePct = Math.max(2, Math.min(98, ((pointEstimate - outer.lower) / span) * 100))

  return (
    <div className="space-y-3">
      {/* Pessimistic / Expected / Optimistic */}
      <div className="grid grid-cols-3 gap-2">
        <div className="rounded bg-surface-1 border border-critical/15 px-3 py-2.5 text-center">
          <p className="text-[11px] font-mono uppercase tracking-wide text-critical/60 mb-1">Pessimistic</p>
          <p data-numeric className="text-sm font-medium font-mono text-critical">{formatNumber(outer.lower, true)}</p>
        </div>
        <div className="rounded bg-surface-1 border border-accent/30 px-3 py-2.5 text-center ring-1 ring-accent/20">
          <p className="text-[11px] font-mono uppercase tracking-wide text-text-muted mb-1">Expected</p>
          <p data-numeric className="text-base font-medium font-mono text-text">{formatNumber(pointEstimate, true)}</p>
        </div>
        <div className="rounded bg-surface-1 border border-good/15 px-3 py-2.5 text-center">
          <p className="text-[11px] font-mono uppercase tracking-wide text-good/60 mb-1">Optimistic</p>
          <p data-numeric className="text-sm font-medium font-mono text-good">{formatNumber(outer.upper, true)}</p>
        </div>
      </div>

      {/* Gradient connector + point-estimate marker */}
      <div className="relative h-2 rounded-full overflow-hidden bg-surface-2">
        <div className="absolute inset-0 rounded-full bg-gradient-to-r from-critical/40 via-accent/50 to-good/40" />
        <div
          className="absolute top-0 bottom-0 w-0.5 bg-text/90"
          style={{ left: `${estimatePct}%` }}
        />
      </div>

      {/* Plain-language summary */}
      <p className="text-xs leading-relaxed text-text-muted">
        <span className="text-text-secondary font-medium">{outer.level}% of the time</span> the outcome will fall between{' '}
        <span data-numeric className="font-mono text-critical/80">{formatNumber(outer.lower, true)}</span> and{' '}
        <span data-numeric className="font-mono text-good/80">{formatNumber(outer.upper, true)}</span>.
        {sorted.length > 1 && outer.level !== inner.level && (
          <> A tighter {inner.level}% window is{' '}
            <span className="font-mono text-text-secondary">
              {formatNumber(inner.lower, true)} – {formatNumber(inner.upper, true)}
            </span>.
          </>
        )}
      </p>
    </div>
  )
}
