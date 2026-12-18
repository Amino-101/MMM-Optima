import { useState, useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  BarChart, Bar, AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell,
} from 'recharts'
import { forecastingApi } from '@/lib/api'
import { formatCurrency, formatNumber } from '@/lib/utils'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { Table, type TableColumn } from '@/components/ui/Table'
import { ChartCard } from '@/components/charts/ChartCard'
import { tooltipProps } from '../components/chartTooltipStyle'
import { PredictionIntervalBars } from '../components/PredictionIntervalBars'
import type { ScenarioDetail } from '../types'

interface ScenarioDetailModalProps {
  scenarioId: string | null
  onClose: () => void
}
import { CategoryTick, categoryAxisWidth } from '@/components/charts/CategoryTick'
import { numericTooltip } from '@/components/charts/tooltipFormatter'

type ChannelRow = ScenarioDetail['result']['by_channel'][number]

const CHAN_PAGE_SIZE = 8

export function ScenarioDetailModal({ scenarioId, onClose }: ScenarioDetailModalProps) {
  const [search, setSearch] = useState('')

  const { data: scenarioDetail } = useQuery<ScenarioDetail>({
    queryKey: ['scenario', scenarioId],
    queryFn: () => forecastingApi.getScenario(scenarioId!).then((r) => r.data),
    enabled: !!scenarioId,
  })

  const byChannel = scenarioDetail?.result.by_channel ?? []
  const byPeriod = scenarioDetail?.result.by_period ?? []
  const xKey = byPeriod[0]?.date ? 'date' : 'period'
  const formatX = (v: string | number) =>
    xKey === 'date'
      ? new Date(v as string).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
      : `W${v}`

  const totalContrib = useMemo(
    () => byChannel.reduce((s, ch) => s + ch.total_contribution, 0),
    [byChannel],
  )

  const channelColumns = useMemo<TableColumn<ChannelRow>[]>(() => [
    {
      key: 'channel_name', header: 'Channel', width: 'w-[24%]', sortable: true,
      sortValue: (ch) => ch.channel_name,
      render: (ch) => <span className="text-text">{ch.channel_name}</span>,
    },
    {
      key: 'spend_per_period', header: 'Spend/wk', width: 'w-[11%]', sortable: true,
      sortValue: (ch) => ch.spend_per_period,
      render: (ch) => <span data-numeric className="font-mono text-text-secondary">{formatCurrency(ch.spend_per_period, true)}</span>,
    },
    {
      key: 'total_spend', header: 'Total Spend', width: 'w-[12%]', sortable: true,
      sortValue: (ch) => ch.total_spend,
      render: (ch) => <span data-numeric className="font-mono text-text-secondary">{formatCurrency(ch.total_spend, true)}</span>,
    },
    {
      key: 'total_contribution', header: 'Contribution', width: 'w-[13%]', sortable: true,
      sortValue: (ch) => ch.total_contribution,
      render: (ch) => <span data-numeric className="font-mono text-text">{formatNumber(ch.total_contribution, true)}</span>,
    },
    {
      key: 'contrib_pct', header: '% of Media KPI', width: 'w-[12%]', sortable: true,
      sortValue: (ch) => (totalContrib > 0 ? ch.total_contribution / totalContrib : 0),
      exportValue: (ch) => (totalContrib > 0 ? +((ch.total_contribution / totalContrib) * 100).toFixed(1) : 0),
      render: (ch) => {
        const pct = totalContrib > 0 ? (ch.total_contribution / totalContrib) * 100 : 0
        return (
          <span data-numeric className="font-mono text-accent">{pct.toFixed(1)}%</span>
        )
      },
    },
    {
      key: 'roi', header: 'ROI', width: 'w-[10%]', sortable: true,
      sortValue: (ch) => ch.roi ?? 0,
      exportValue: (ch) => ch.roi ?? 0,
      render: (ch) => <span data-numeric className="font-mono text-text-secondary">{(ch.roi ?? 0).toFixed(2)}x</span>,
    },
    {
      key: 'vs_current_spend_pct', header: 'vs Current', width: 'w-[9%]', sortable: true,
      sortValue: (ch) => ch.vs_current_spend_pct ?? 0,
      exportValue: (ch) => ch.vs_current_spend_pct ?? 0,
      render: (ch) => (
        <span className={`font-mono text-xs ${(ch.vs_current_spend_pct ?? 0) >= 0 ? 'text-good' : 'text-critical'}`}>
          {(ch.vs_current_spend_pct ?? 0) >= 0 ? '+' : ''}{(ch.vs_current_spend_pct ?? 0).toFixed(1)}%
        </span>
      ),
    },
  ], [totalContrib])
  const filteredChannels = search
    ? byChannel.filter((ch) => ch.channel_name.toLowerCase().includes(search.toLowerCase()))
    : byChannel

  const closeModal = () => {
    setSearch('')
    onClose()
  }

  return (
    <Modal
      open={!!scenarioId}
      onClose={closeModal}
      title={scenarioDetail?.name ?? 'Scenario'}
      className="max-w-[95vw] xl:max-w-7xl"
      footer={
        <Button variant="secondary" onClick={closeModal}>Close</Button>
      }
    >
      {!scenarioDetail ? (
        <div className="flex items-center justify-center py-10 text-sm text-text-muted">Loading…</div>
      ) : (
        <div className="space-y-5">
          {scenarioDetail.description && (
            <p className="text-sm text-text-muted">{scenarioDetail.description}</p>
          )}

          {/* Assumptions actually used — reproducibility: what this scenario tested */}
          {scenarioDetail.assumptions && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-muted">
              <span>
                Baseline: <span className="text-text-secondary">
                  {scenarioDetail.result.baseline_method === 'trend_seasonal' ? 'Trend + seasonality' : 'Flat average'}
                </span>
              </span>
              {scenarioDetail.assumptions.baseline_growth_rate !== 0 && (
                <span>Growth: <span data-numeric className="text-text-secondary">{(scenarioDetail.assumptions.baseline_growth_rate * 100).toFixed(1)}%/yr</span></span>
              )}
              {scenarioDetail.assumptions.default_cost_inflation_rate !== 0 && (
                <span>Default cost inflation: <span data-numeric className="text-text-secondary">{(scenarioDetail.assumptions.default_cost_inflation_rate * 100).toFixed(1)}%/yr</span></span>
              )}
              <span>Carry-over: <span className="text-text-secondary">{scenarioDetail.assumptions.adstock_carryover_enabled ? 'On' : 'Off'}</span></span>
            </div>
          )}

          {scenarioDetail.result.long_horizon_warning && (
            <div className="rounded border border-warning/40 bg-[var(--warning-soft)] px-3 py-2 text-xs text-warning">
              {scenarioDetail.result.long_horizon_warning}
            </div>
          )}

          {/* KPI summary */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              { label: 'Predicted KPI', value: formatNumber(scenarioDetail.result.total_predicted_kpi, true) },
              { label: 'Total Spend', value: formatCurrency(scenarioDetail.result.total_spend, true) },
              { label: 'Media ROI', value: `${(scenarioDetail.result.roi ?? 0).toFixed(2)}x` },
              { label: 'Periods', value: `${scenarioDetail.result.n_periods}w` },
            ].map(({ label, value }) => (
              <div key={label} className="rounded bg-surface-2 p-3">
                <p className="text-xs text-text-muted">{label}</p>
                <p className="mt-0.5 text-sm font-semibold text-text">{value}</p>
              </div>
            ))}
          </div>

          {/* Contribution split */}
          {(scenarioDetail.result.baseline_contribution != null || scenarioDetail.result.media_contribution != null) && (
            <div className="rounded border border-line bg-surface-sunken px-4 py-3">
              <p className="mb-2 text-xs font-medium text-text-secondary">KPI Contribution</p>
              <div className="flex gap-4 text-sm">
                <div>
                  <span className="text-xs text-text-muted">Baseline </span>
                  <span data-numeric className="font-mono font-medium text-text">{formatNumber(scenarioDetail.result.baseline_contribution, true)}</span>
                </div>
                <div>
                  <span className="text-xs text-text-muted">Media </span>
                  <span data-numeric className="font-mono font-medium text-accent">{formatNumber(scenarioDetail.result.media_contribution, true)}</span>
                </div>
              </div>
              {/* stacked bar */}
              {(() => {
                const total = (scenarioDetail.result.baseline_contribution ?? 0) + (scenarioDetail.result.media_contribution ?? 0)
                const mediaPct = total > 0 ? (scenarioDetail.result.media_contribution / total) * 100 : 0
                return (
                  <div className="mt-2 h-2 w-full rounded-full bg-surface-3 overflow-hidden">
                    <div style={{ width: `${mediaPct}%` }} className="h-full rounded-full bg-accent" />
                  </div>
                )
              })()}
              <div className="mt-1 flex justify-between text-xs text-text-muted">
                <span>Baseline</span><span>Media</span>
              </div>
            </div>
          )}

          {/* KPI over time — baseline vs media per period; this is where ramps,
              carry-over, and cost drift actually show up as real variation
              instead of a flat repeated number */}
          {byPeriod.length > 1 && (
            <ChartCard
              filename={`${scenarioDetail.name}-by-period`}
              data={byPeriod.map((p) => ({
                period: p.period, date: p.date ?? '', baseline: p.baseline,
                media_total: p.media_total, total_kpi: p.total_kpi,
              }))}
            >
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="text-xs font-medium text-text-secondary">KPI Over Time</p>
                <p className="text-xs text-text-muted mt-0.5 mb-3">
                  Baseline vs. media contribution per period.
                </p>
                <ResponsiveContainer width="100%" height={220}>
                  <AreaChart data={byPeriod} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                    <XAxis
                      dataKey={xKey}
                      tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                      axisLine={false}
                      tickLine={false}
                      tickFormatter={formatX}
                      minTickGap={28}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                      axisLine={false}
                      tickLine={false}
                      tickFormatter={(v) => formatNumber(v, true)}
                      width={44}
                    />
                    <Tooltip
                      {...tooltipProps}
                      labelFormatter={(v) => formatX(v as string | number)}
                      formatter={numericTooltip((v, name) => [
                        formatNumber(v, true),
                        name === 'baseline' ? 'Baseline' : 'Media',
                      ])}
                    />
                    <Area type="monotone" dataKey="baseline" stackId="1" stroke="var(--text-muted)" fill="var(--text-muted)" fillOpacity={0.35} name="baseline" />
                    <Area type="monotone" dataKey="media_total" stackId="1" stroke="var(--ch-1)" fill="var(--ch-1)" fillOpacity={0.5} name="media_total" />
                  </AreaChart>
                </ResponsiveContainer>
                <div className="mt-2 flex gap-4 text-xs text-text-muted">
                  <span><span className="mr-1 inline-block h-2 w-2 rounded-sm" style={{ background: 'var(--text-muted)' }} />Baseline</span>
                  <span><span className="mr-1 inline-block h-2 w-2 rounded-sm" style={{ background: 'var(--ch-1)' }} />Media</span>
                </div>
              </div>
            </ChartCard>
          )}

          {/* Prediction range — what outcome to expect, and how certain the model is */}
          {scenarioDetail.result.prediction_intervals
            && Object.keys(scenarioDetail.result.prediction_intervals).length > 0 && (
            <div className="rounded border border-line bg-surface-sunken px-4 py-3 space-y-3">
              <div>
                <p className="text-xs font-medium text-text-secondary">Prediction Range</p>
                <p className="text-xs text-text-muted mt-0.5">
                  Based on model uncertainty — how wide a range of outcomes is plausible for this spend plan.
                </p>
              </div>
              <PredictionIntervalBars
                intervals={scenarioDetail.result.prediction_intervals}
                pointEstimate={scenarioDetail.result.total_predicted_kpi}
              />
            </div>
          )}

          {/* Channel contributions chart — which channels are driving KPI in this scenario */}
          {byChannel.length > 0 && (() => {
            const chartData = [...byChannel]
              .sort((a, b) => b.total_contribution - a.total_contribution)
              .slice(0, 12)
            const totalMediaContrib = byChannel.reduce((s, ch) => s + ch.total_contribution, 0)
            const yWidth = categoryAxisWidth(chartData.map((ch) => ch.channel_name))

            return (
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="text-xs font-medium text-text-secondary">Channel Contributions</p>
                <p className="text-xs text-text-muted mt-0.5 mb-3">
                  Which channels are generating the most KPI — and how efficiently (ROI).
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
                      contentStyle={{ background: 'var(--surface-3)', border: '1px solid var(--line)', borderRadius: 6, fontSize: 11 }}
                      labelStyle={{ color: 'var(--text-secondary)' }}
                      itemStyle={{ color: 'var(--text)' }}
                      cursor={{ fill: 'var(--surface-2)' }}
                      wrapperStyle={{ outline: 'none' }}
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
                        return <Cell key={ch.channel_id} fill={color} fillOpacity={0.8} />
                      })}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
                {/* ROI colour legend */}
                <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-mono text-text-muted">
                  <span><span className="inline-block w-2 h-2 rounded-sm bg-good mr-1" />ROI ≥ 3x</span>
                  <span><span className="inline-block w-2 h-2 rounded-sm bg-[var(--ch-1)] mr-1" />ROI 1.5 – 3x</span>
                  <span><span className="inline-block w-2 h-2 rounded-sm bg-warning mr-1" />ROI 0.5 – 1.5x</span>
                  <span><span className="inline-block w-2 h-2 rounded-sm bg-critical mr-1" />ROI &lt; 0.5x</span>
                </div>
              </div>
            )
          })()}

          {/* By-channel table */}
          {byChannel.length > 0 && (
            <div>
              <div className="mb-2 flex items-center justify-between gap-3">
                <p className="text-xs font-medium text-text-secondary">Channel Breakdown</p>
                {byChannel.length > CHAN_PAGE_SIZE && (
                  <div className="relative w-48">
                    <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted">
                      <svg className="h-3 w-3" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" /></svg>
                    </span>
                    <input data-filter
                      type="text" placeholder="Filter channels…" value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      className="w-full rounded border border-control-border bg-surface-1 pl-7 pr-2.5 py-1 text-xs text-text placeholder:text-text-muted"
                    />
                  </div>
                )}
              </div>
              <Table
                columns={channelColumns}
                rows={filteredChannels}
                rowKey={(ch) => ch.channel_id}
                emptyMessage={`No channels match "${search}"`}
                pageSize={CHAN_PAGE_SIZE}
                resetKey={search}
                exportFilename={`${scenarioDetail.name}-channels`}
              />
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}
