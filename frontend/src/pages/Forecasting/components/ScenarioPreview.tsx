import { useMemo } from 'react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell } from 'recharts'
import { formatCurrency, formatNumber } from '@/lib/utils'
import { PredictionIntervalBars } from './PredictionIntervalBars'
import { tooltipProps } from './chartTooltipStyle'
import type { ScenarioDetail } from '../types'
import { CategoryTick, categoryAxisWidth } from '@/components/charts/CategoryTick'
import { numericTooltip } from '@/components/charts/tooltipFormatter'

interface ScenarioPreviewProps {
  scenario: ScenarioDetail
}

export function ScenarioPreview({ scenario }: ScenarioPreviewProps) {
  const byChannel = scenario.result.by_channel ?? []

  const chartData = useMemo(
    () => [...byChannel].sort((a, b) => b.total_contribution - a.total_contribution).slice(0, 12),
    [byChannel],
  )

  const totalMediaContrib = useMemo(
    () => byChannel.reduce((s, ch) => s + ch.total_contribution, 0),
    [byChannel],
  )

  const yWidth = categoryAxisWidth(chartData.map((ch) => ch.channel_name))

  const mediaPct = (() => {
    const total = (scenario.result.baseline_contribution ?? 0) + (scenario.result.media_contribution ?? 0)
    return total > 0 ? (scenario.result.media_contribution / total) * 100 : 0
  })()

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="rounded border border-warning/25 bg-warning/5 px-4 py-3">
        <p className="text-[11px] font-mono font-medium uppercase tracking-wide text-warning/70">Reference scenario</p>
        <p className="mt-0.5 text-sm font-semibold text-text">{scenario.name}</p>
        {scenario.description && <p className="mt-1 text-xs text-text-muted">{scenario.description}</p>}
      </div>

      {/* Summary stats */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { label: 'Predicted KPI', value: formatNumber(scenario.result.total_predicted_kpi, true) },
          { label: 'Total Spend', value: formatCurrency(scenario.result.total_spend, true) },
          { label: 'Media ROI', value: `${(scenario.result.roi ?? 0).toFixed(2)}x` },
          { label: 'Periods', value: `${scenario.result.n_periods}w` },
        ].map(({ label, value }) => (
          <div key={label} className="rounded bg-surface-2 p-3">
            <p className="text-xs text-text-muted">{label}</p>
            <p className="mt-0.5 text-sm font-semibold text-text">{value}</p>
          </div>
        ))}
      </div>

      {/* KPI contribution split */}
      {(scenario.result.baseline_contribution != null || scenario.result.media_contribution != null) && (
        <div className="rounded border border-line bg-surface-sunken px-4 py-3">
          <p className="mb-2 text-xs font-medium text-text-secondary">KPI Contribution</p>
          <div className="mb-2 flex gap-6 text-sm">
            <div>
              <span className="text-xs text-text-muted">Baseline </span>
              <span className="font-mono font-medium text-text">
                {formatNumber(scenario.result.baseline_contribution, true)}
              </span>
            </div>
            <div>
              <span className="text-xs text-text-muted">Media </span>
              <span className="font-mono font-medium text-accent">
                {formatNumber(scenario.result.media_contribution, true)}
              </span>
            </div>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-surface-3">
            <div style={{ width: `${mediaPct}%` }} className="h-full rounded-full bg-accent" />
          </div>
          <div className="mt-1 flex justify-between text-xs text-text-muted">
            <span>Baseline</span><span>Media</span>
          </div>
        </div>
      )}

      {/* Channel contributions chart */}
      {chartData.length > 0 && (
        <div className="rounded border border-line bg-surface-sunken px-4 py-3">
          <p className="text-xs font-medium text-text-secondary">Channel Contributions</p>
          <p className="mt-0.5 mb-3 text-xs text-text-muted">
            Which channels are driving KPI in this scenario.
            {byChannel.length > 12 && ` Showing top 12 of ${byChannel.length}.`}
          </p>
          <ResponsiveContainer width="100%" height={Math.max(chartData.length * 28 + 16, 80)}>
            <BarChart
              data={chartData}
              layout="vertical"
              margin={{ top: 0, right: 60, bottom: 0, left: 0 }}
              barCategoryGap="25%"
            >
              <XAxis
                type="number"
                tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                axisLine={false}
                tickLine={false}
                tickFormatter={(v) => formatNumber(v, true)}
              />
              <YAxis
                type="category"
                dataKey="channel_name"
                tick={<CategoryTick axisWidth={yWidth} />}
                axisLine={false}
                tickLine={false}
                width={yWidth}
              />
              <Tooltip
                {...tooltipProps}
                formatter={numericTooltip((v, _name, entry) => {
                  const ch = entry.payload as typeof chartData[number]
                  const pct = totalMediaContrib > 0 ? ((ch.total_contribution / totalMediaContrib) * 100).toFixed(1) : '0'
                  return [
                    `${formatNumber(v, true)} (${pct}% of media KPI) · ROI ${(ch.roi ?? 0).toFixed(2)}x`,
                    'Contribution',
                  ]
                })}
              />
              <Bar dataKey="total_contribution" radius={[0, 3, 3, 0]}>
                {chartData.map((ch) => {
                  const roi = ch.roi ?? 0
                  const color = roi >= 3 ? 'var(--good)' : roi >= 1.5 ? 'var(--ch-1)' : roi >= 0.5 ? 'var(--warning)' : 'var(--critical)'
                  return <Cell key={ch.channel_id} fill={color} fillOpacity={0.85} />
                })}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-mono text-text-muted">
            <span><span className="mr-1 inline-block h-2 w-2 rounded-sm bg-good" />ROI ≥ 3x</span>
            <span><span className="mr-1 inline-block h-2 w-2 rounded-sm bg-[var(--ch-1)]" />ROI 1.5–3x</span>
            <span><span className="mr-1 inline-block h-2 w-2 rounded-sm bg-warning" />ROI 0.5–1.5x</span>
            <span><span className="mr-1 inline-block h-2 w-2 rounded-sm bg-critical" />ROI &lt; 0.5x</span>
          </div>
        </div>
      )}

      {/* Prediction interval */}
      {scenario.result.prediction_intervals &&
        Object.keys(scenario.result.prediction_intervals).length > 0 && (
          <div className="space-y-3 rounded border border-line bg-surface-sunken px-4 py-3">
            <div>
              <p className="text-xs font-medium text-text-secondary">Prediction Range</p>
              <p className="mt-0.5 text-xs text-text-muted">Model uncertainty around this scenario's KPI estimate.</p>
            </div>
            <PredictionIntervalBars
              intervals={scenario.result.prediction_intervals}
              pointEstimate={scenario.result.total_predicted_kpi}
            />
          </div>
        )}

      <p className="text-center text-xs text-text-muted">
        Configure constraints above and run the optimizer to improve on this scenario.
      </p>
    </div>
  )
}
