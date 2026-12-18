import { memo, useMemo, type ReactNode } from 'react'
import {
  ComposedChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from 'recharts'
import { AlertTriangle, Info } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Spinner } from '@/components/ui/Spinner'
import { ChartPanel } from '@/components/charts/ChartPanel'
import { numericTooltip } from '@/components/charts/tooltipFormatter'
import { SERIES } from '@/components/charts/series'
import type { ModelFit, TransformPreview } from '../types'

/** How each classification is presented. `duplicates_model` is a warning rather
 *  than an error: it is still worth *looking* at adstock against the raw series,
 *  which is exactly what this panel is for — it just should not be stored and
 *  fed back into a model that already fits its own carry-over. */
const FIT_STYLE: Record<ModelFit, { tone: string; label: string }> = {
  control_ready:         { tone: 'text-good',    label: 'Usable as a control variable' },
  duplicates_model:      { tone: 'text-warning', label: 'Duplicates what the model fits' },
  collinear_with_source: { tone: 'text-warning', label: 'Near-copy of its source' },
}

interface Row {
  date: string
  source: number
  transformed: number
}

function fmt(n: number): string {
  if (!Number.isFinite(n)) return '—'
  const abs = Math.abs(n)
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (abs >= 1_000) return `${(n / 1_000).toFixed(1)}k`
  if (abs >= 10) return n.toFixed(0)
  return n.toFixed(2)
}

// --------------------------------------------------------------------------
// The three pieces are exported separately so the modal can order them —
// numbers above the chart, prose below it — without either knowing about the
// other's placement.
// --------------------------------------------------------------------------

/** The three numbers worth reading before committing. Always rendered, so the
 *  row does not appear and disappear as a preview loads and shift everything
 *  under it. */
export const TransformStats = memo(function TransformStats({
  preview, sourceName,
}: {
  preview?: TransformPreview
  sourceName: string
}) {
  const ratio = preview?.total_ratio ?? null
  const corr = preview?.correlation_with_source ?? null

  return (
    <div className="grid w-full grid-cols-3 gap-3">
      <Stat
        label="Level"
        value={ratio == null ? '—' : `${ratio.toFixed(2)}×`}
        hint={`Total after the transform relative to ${sourceName}. 1.00× keeps the series in its original units.`}
        tone={ratio != null && (ratio < 0.95 || ratio > 1.05) ? 'text-warning' : 'text-text'}
      />
      <Stat
        label="Correlation"
        value={corr == null ? '—' : corr.toFixed(3)}
        hint="Measured on this channel's own data. Above 0.99 the new series carries almost nothing the source does not."
        tone={corr != null && Math.abs(corr) > 0.99 ? 'text-warning' : 'text-text'}
      />
      <Stat
        label="Periods"
        value={preview ? String(preview.dates.length) : '—'}
        hint="Number of periods in the previewed series."
        tone="text-text"
      />
    </div>
  )
})

/** A time series, so `ChartPanel`'s channel filter and pagination do not apply —
 *  but its right-click PNG/CSV/Excel export and its log toggle both do, and a
 *  before/after pair is exactly the kind of thing people want out as a file.
 *  Going through the shared panel means those arrive for free and behave
 *  identically to every other chart in the app. */
export const TransformPreviewChart = memo(function TransformPreviewChart({
  preview, loading, error, sourceName, transformLabel, isLog, onLogChange,
}: {
  preview?: TransformPreview
  loading: boolean
  error?: string
  sourceName: string
  transformLabel?: string
  isLog: boolean
  onLogChange: (next: boolean) => void
}) {
  const rows: Row[] = useMemo(
    () => (preview
      ? preview.dates.map((d, i) => ({
          date: d.slice(0, 10),
          source: preview.source_values[i],
          transformed: preview.transformed_values[i],
        }))
      : []),
    [preview],
  )

  // Log scale cannot show zero or negative values, and several transforms
  // legitimately produce them (`diff`, `zscore`, and `lag`'s leading zeros).
  // Offering a toggle that would silently drop points is worse than not
  // offering one, so it is hidden rather than allowed to mislead.
  const logIsMeaningful = rows.length > 0 && rows.every((r) => r.source > 0 && r.transformed > 0)

  const exportRows = useMemo(
    () => rows.map((r) => ({ date: r.date, source: r.source, transformed: r.transformed })),
    [rows],
  )

  const placeholder: ReactNode | null = (() => {
    if (loading) {
      return <div className="flex h-[240px] items-center justify-center"><Spinner /></div>
    }
    if (error) {
      return (
        <div className="flex h-[240px] items-center justify-center px-6">
          <p className="max-w-md text-center text-xs leading-relaxed text-critical">{error}</p>
        </div>
      )
    }
    if (!preview) {
      return (
        <div className="flex h-[240px] items-center justify-center px-6">
          <p className="text-center text-xs text-text-muted">
            Select a single source channel below to preview the transformation.
          </p>
        </div>
      )
    }
    return null
  })()

  // ChartPanel renders `emptyMessage` when items are empty, which would hide the
  // spinner and the error. Feed it one placeholder row in those states and draw
  // the real message in the body instead.
  const items = placeholder ? ([{ date: '', source: 0, transformed: 0 }] as Row[]) : rows

  return (
    <ChartPanel<Row>
      title="Before / after"
      subtitle={
        preview
          ? `${rows.length} periods · ${sourceName}${transformLabel ? ` → ${transformLabel}` : ''}`
          : 'Nothing is created until you press Create.'
      }
      filename={`transform-preview-${sourceName}`}
      exportData={exportRows}
      items={items}
      isLog={logIsMeaningful ? isLog : undefined}
      onLogChange={logIsMeaningful ? onLogChange : undefined}
      emptyMessage="No data for this channel and metric."
    >
      {(pageRows, log) => placeholder ?? (
        <ResponsiveContainer width="100%" height={240}>
          <ComposedChart data={pageRows} margin={{ top: 4, right: 8, bottom: 0, left: -4 }}>
            <CartesianGrid strokeDasharray="2 4" stroke="var(--line)" vertical={false} />
            <XAxis
              dataKey="date" tick={{ fontSize: 10, fill: 'var(--text-muted)' }}
              axisLine={{ stroke: 'var(--line)' }} tickLine={false} minTickGap={48}
            />
            <YAxis
              scale={log ? 'log' : 'auto'}
              domain={log ? ['auto', 'auto'] : undefined}
              tick={{ fontSize: 10, fill: 'var(--text-muted)' }}
              axisLine={false} tickLine={false} tickFormatter={fmt} width={52}
            />
            <Tooltip
              contentStyle={{
                background: 'var(--surface-1)', border: '1px solid var(--line)',
                borderRadius: 'var(--radius-sm)', fontSize: 11,
              }}
              labelStyle={{ color: 'var(--text-muted)' }}
              formatter={numericTooltip((v, name) => [fmt(v), name])}
            />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            <Line
              type="monotone" dataKey="source" name={sourceName} dot={false}
              stroke="var(--text-muted)" strokeWidth={1.5} strokeDasharray="3 3"
              isAnimationActive={false}
            />
            <Line
              type="monotone" dataKey="transformed"
              name={transformLabel ? `After ${transformLabel}` : 'After transform'}
              dot={false} stroke={SERIES[0]} strokeWidth={2}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      )}
    </ChartPanel>
  )
})

/** The prose: the registry's verdict plus any data-dependent note. Sits under
 *  the chart, full width, so long sentences wrap rather than squeeze. */
export const TransformVerdict = memo(function TransformVerdict({
  preview, transformLabel,
}: {
  preview?: TransformPreview
  transformLabel?: string
}) {
  if (!preview) return null
  const fit = FIT_STYLE[preview.model_fit]

  return (
    <div className="w-full rounded border border-line bg-surface-1 px-4 py-3">
      <p className={cn('flex items-center gap-1.5 text-xs font-medium', fit.tone)}>
        {preview.model_fit === 'control_ready'
          ? <Info className="h-3.5 w-3.5 shrink-0" />
          : <AlertTriangle className="h-3.5 w-3.5 shrink-0" />}
        <span className="min-w-0 truncate">
          {fit.label}
          {transformLabel && <span className="text-text-muted"> · {transformLabel}</span>}
        </span>
      </p>
      <p className="mt-1.5 text-xs leading-relaxed text-text-muted">{preview.model_fit_reason}</p>
      {preview.use_instead && (
        <p className="mt-1.5 break-words text-xs leading-relaxed text-text-secondary">
          Use{' '}
          <code className="rounded bg-surface-2 px-1 py-0.5 font-mono text-[11px] text-accent">
            {preview.use_instead}
          </code>{' '}
          on the model run instead.
        </p>
      )}
      {preview.notes.map((n) => (
        <p
          key={n}
          className="mt-2 flex items-start gap-1.5 rounded bg-warning/10 px-2.5 py-1.5 text-xs leading-relaxed text-warning"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span className="min-w-0">{n}</span>
        </p>
      ))}
    </div>
  )
})

function Stat({ label, value, hint, tone }: {
  label: string; value: string; hint: string; tone: string
}) {
  return (
    <div className="min-w-0 rounded border border-line bg-surface-1 px-3 py-2.5" title={hint}>
      <p className="truncate font-mono text-[11px] uppercase tracking-widest text-text-muted">
        {label}
      </p>
      <p data-numeric className={cn('mt-0.5 truncate text-base font-semibold', tone)}>{value}</p>
    </div>
  )
}
