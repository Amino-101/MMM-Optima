import { useState, useMemo } from 'react'
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell,
  ScatterChart, Scatter,
} from 'recharts'
import { useQuery } from '@tanstack/react-query'
import { TrendingUp, Search, Loader2 } from 'lucide-react'
import { forecastingApi } from '@/lib/api'
import { formatCurrency } from '@/lib/utils'
import { ChartPanel } from '@/components/charts/ChartPanel'
import { Table, type TableColumn } from '@/components/ui/Table'
import { EmptyState } from '@/components/ui/EmptyState'
import { PageLoader } from '@/components/ui/Spinner'
import { ScenarioDetailModal } from '@/pages/Forecasting/modals/ScenarioDetailModal'
import { CH_COLORS } from '@/pages/Runs/constants'
import type { Scenario, ScenarioDetail } from '@/pages/Forecasting/types'
import { CategoryTick } from '@/components/charts/CategoryTick'
import { numericTooltip } from '@/components/charts/tooltipFormatter'

const TS = {
  backgroundColor: 'var(--surface-3)',
  border: '1px solid var(--line)',
  borderRadius: 8,
  color: 'var(--text)',
  fontSize: 12,
}
const ITEM_STYLE = { color: 'var(--text)' }
const LABEL_STYLE = { color: 'var(--text-secondary)' }

const SECTION = 'rounded-md border border-line bg-surface-1 p-5'

interface ScenarioBarItem {
  name: string
  fullName: string
  kpi: number
  roi: number
  spend: number
  color: string
  id: string
}

// Custom scatter dot: renders a labeled circle per scenario
function ScenarioDot(props: any) {
  const { cx, cy, payload } = props
  if (!cx || !cy) return null
  return (
    <g>
      <circle cx={cx} cy={cy} r={7} fill={payload.color} fillOpacity={0.9} />
      <text x={cx} y={cy - 13} textAnchor="middle" fontSize={11} fill="var(--text-secondary)">
        {payload.name}
      </text>
    </g>
  )
}

export function ScenarioInsights({ runId }: { runId: string }) {
  const [viewScenarioId, setViewScenarioId] = useState<string | null>(null)
  const [explorerScenarioId, setExplorerScenarioId] = useState<string | null>(null)
  const [tableSearch, setTableSearch] = useState('')

  const { data: scenariosData, isLoading } = useQuery({
    queryKey: ['scenarios', runId],
    queryFn: () => forecastingApi.listScenarios(runId).then((r) => r.data),
    enabled: !!runId,
  })

  const scenarios: Scenario[] = useMemo(() => {
    const raw = scenariosData?.scenarios ?? scenariosData ?? []
    return Array.isArray(raw) ? raw : []
  }, [scenariosData])

  // Default explorer to first scenario
  const effectiveExplorerId = explorerScenarioId ?? scenarios[0]?.id ?? null

  const { data: explorerDetail, isLoading: explorerLoading } = useQuery<ScenarioDetail>({
    queryKey: ['scenario-detail', effectiveExplorerId],
    queryFn: () => forecastingApi.getScenario(effectiveExplorerId!).then((r) => r.data),
    enabled: !!effectiveExplorerId,
  })

  const barData: ScenarioBarItem[] = useMemo(() =>
    scenarios
      .filter((s) => s.total_predicted_kpi != null)
      .map((s, i) => ({
        name: s.name.length > 22 ? s.name.slice(0, 22) + '…' : s.name,
        fullName: s.name,
        kpi: s.total_predicted_kpi ?? 0,
        roi: s.roi ?? 0,
        spend: s.total_spend ?? 0,
        color: CH_COLORS[i % CH_COLORS.length],
        id: s.id,
      })),
    [scenarios]
  )

  const sortedByKpi = useMemo(() => [...barData].sort((a, b) => b.kpi - a.kpi), [barData])
  const sortedByRoi = useMemo(() => [...barData].sort((a, b) => b.roi - a.roi), [barData])
  const avgRoi = barData.length > 0 ? barData.reduce((s, d) => s + d.roi, 0) / barData.length : 0

  const bestKpi = sortedByKpi[0] as ScenarioBarItem | undefined
  const bestRoi = sortedByRoi[0] as ScenarioBarItem | undefined

  // Explorer: by-channel breakdown for selected scenario
  const byChannel = explorerDetail?.result?.by_channel ?? []
  const explorerTotalSpend = byChannel.reduce((s, c) => s + c.total_spend, 0)
  const explorerTotalContrib = byChannel.reduce((s, c) => s + c.total_contribution, 0)
  const explorerChannelData = useMemo(() =>
    [...byChannel]
      .sort((a, b) => b.total_contribution - a.total_contribution)
      .map((ch, i) => ({
        name: ch.channel_name.length > 22 ? ch.channel_name.slice(0, 22) + '…' : ch.channel_name,
        fullName: ch.channel_name,
        spend_pct: explorerTotalSpend > 0 ? (ch.total_spend / explorerTotalSpend) * 100 : 0,
        contrib_pct: explorerTotalContrib > 0 ? (ch.total_contribution / explorerTotalContrib) * 100 : 0,
        roi: ch.roi,
        color: CH_COLORS[i % CH_COLORS.length],
      })),
    [byChannel, explorerTotalSpend, explorerTotalContrib]
  )

  const filteredScenarios = useMemo(() =>
    tableSearch.trim()
      ? scenarios.filter((s) => s.name.toLowerCase().includes(tableSearch.toLowerCase()))
      : scenarios,
    [scenarios, tableSearch]
  )

  const tableColumns: TableColumn<Scenario>[] = [
    {
      key: 'name',
      header: 'Scenario',
      sortable: true,
      sortValue: (r) => r.name,
      exportValue: (r) => r.name,
      render: (r) => {
        const idx = scenarios.indexOf(r)
        return (
          <div className="flex items-center gap-2">
            <div className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: CH_COLORS[idx % CH_COLORS.length] }} />
            <span className="text-text">{r.name}</span>
          </div>
        )
      },
    },
    {
      key: 'n_periods',
      header: 'Periods',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.n_periods,
      exportValue: (r) => r.n_periods,
      render: (r) => <span className="font-mono text-text-secondary">{r.n_periods}</span>,
    },
    {
      key: 'total_predicted_kpi',
      header: 'Predicted KPI',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.total_predicted_kpi ?? 0,
      exportValue: (r) => r.total_predicted_kpi ?? '',
      render: (r) => (
        <span className="font-mono text-text">
          {r.total_predicted_kpi != null ? formatCurrency(r.total_predicted_kpi, true) : '—'}
        </span>
      ),
    },
    {
      key: 'total_spend',
      header: 'Total Spend',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.total_spend ?? 0,
      exportValue: (r) => r.total_spend ?? '',
      render: (r) => (
        <span className="font-mono text-text-secondary">
          {r.total_spend != null ? formatCurrency(r.total_spend, true) : '—'}
        </span>
      ),
    },
    {
      key: 'roi',
      header: 'ROI',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.roi ?? 0,
      exportValue: (r) => r.roi != null ? r.roi.toFixed(4) : '',
      render: (r) => (
        <span className={`font-mono ${r.roi != null && r.roi >= avgRoi ? 'text-accent' : 'text-text-secondary'}`}>
          {r.roi != null ? `${r.roi.toFixed(2)}x` : '—'}
        </span>
      ),
    },
  ]

  if (isLoading) return <PageLoader />

  if (scenarios.length === 0) {
    return (
      <EmptyState
        icon={<TrendingUp className="h-10 w-10" />}
        title="No scenarios yet"
        description="Create spend scenarios in the Forecasting tab to compare them here"
        className="mt-16"
      />
    )
  }

  const explorerScenario = scenarios.find((s) => s.id === effectiveExplorerId)

  return (
    <div className="space-y-6">

      {/* ── Summary tiles ──────────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        <div className="rounded-md border border-line bg-surface-1 px-5 py-4">
          <p className="text-[11px] font-mono font-medium uppercase tracking-wide text-text-muted">Scenarios</p>
          <p className="mt-1.5 font-mono text-2xl font-medium text-text">{scenarios.length}</p>
          <p className="mt-0.5 text-xs text-text-muted">saved for this model run</p>
        </div>
        <div className="rounded-md border border-line bg-surface-1 px-5 py-4">
          <p className="text-[11px] font-mono font-medium uppercase tracking-wide text-text-muted">Best KPI</p>
          <p className="mt-1.5 truncate text-sm font-semibold text-text">{bestKpi?.fullName ?? '—'}</p>
          {bestKpi && <p data-numeric className="mt-0.5 font-mono text-[11px] text-good">{formatCurrency(bestKpi.kpi, true)}</p>}
        </div>
        <div className="rounded-md border border-line bg-surface-1 px-5 py-4">
          <p className="text-[11px] font-mono font-medium uppercase tracking-wide text-text-muted">Best ROI</p>
          <p className="mt-1.5 truncate text-sm font-semibold text-text">{bestRoi?.fullName ?? '—'}</p>
          {bestRoi && <p data-numeric className="mt-0.5 font-mono text-[11px] text-accent">{bestRoi.roi.toFixed(2)}x</p>}
        </div>
      </div>

      {/* ── Scenario Explorer ──────────────────────────────────────────────── */}
      <div className={SECTION}>
        <div className="mb-4">
          <h3 className="text-sm font-semibold text-text">Scenario Explorer</h3>
          <p className="mt-0.5 text-xs text-text-muted">Select a scenario to inspect its channel-level spend allocation and contribution breakdown</p>
        </div>

        {/* Scenario pills */}
        <div className="mb-5 flex flex-wrap gap-2">
          {scenarios.map((s, i) => {
            const active = s.id === effectiveExplorerId
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => setExplorerScenarioId(s.id)}
                className={`flex items-center gap-1.5 rounded border px-3 py-1.5 text-xs transition-colors duration-[180ms] ease-instrument ${
                  active
                    ? 'border-accent/40 bg-accent/10 text-accent'
                    : 'border-line text-text-muted hover:border-line-strong hover:text-text'
                }`}
              >
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: CH_COLORS[i % CH_COLORS.length] }} />
                {s.name}
              </button>
            )
          })}
        </div>

        {explorerLoading && (
          <div className="flex items-center justify-center py-10">
            <Loader2 className="h-5 w-5 animate-spin text-text-muted" />
          </div>
        )}

        {explorerDetail && explorerScenario && !explorerLoading && (
          <>
            {/* KPI tiles for selected scenario */}
            <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="text-[11px] font-mono text-text-muted uppercase tracking-wide">Predicted KPI</p>
                <p className="mt-1 font-mono text-sm font-medium text-good">
                  {formatCurrency(explorerDetail.result.total_predicted_kpi, true)}
                </p>
              </div>
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="text-[11px] font-mono text-text-muted uppercase tracking-wide">Total Spend</p>
                <p className="mt-1 font-mono text-sm font-medium text-text">
                  {formatCurrency(explorerDetail.result.total_spend, true)}
                </p>
              </div>
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="text-[11px] font-mono text-text-muted uppercase tracking-wide">Blended ROI</p>
                <p className="mt-1 font-mono text-sm font-medium text-accent">
                  {explorerDetail.result.roi.toFixed(2)}x
                </p>
              </div>
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="text-[11px] font-mono text-text-muted uppercase tracking-wide">Periods</p>
                <p className="mt-1 font-mono text-sm font-medium text-text">
                  {explorerDetail.result.n_periods}
                </p>
              </div>
            </div>

            {/* Channel breakdown: spend share vs contribution share */}
            {explorerChannelData.length > 0 && (
              <ChartPanel
                title="Channel Breakdown"
                subtitle="Spend share (gray) vs contribution share (colored) — channels where contribution > spend are over-performing"
                filename={`scenario-${explorerScenario.name.toLowerCase().replace(/\s+/g, '-')}-channels`}
                items={explorerChannelData}
                filterKey={(item) => item.fullName}
                pageSize={8}
                exportData={explorerChannelData.map((c) => ({
                  channel: c.fullName,
                  spend_share_pct: c.spend_pct.toFixed(1),
                  contribution_share_pct: c.contrib_pct.toFixed(1),
                  roi: c.roi.toFixed(4),
                }))}
              >
                {(pageItems) => (
                  <ResponsiveContainer width="100%" height={Math.max(pageItems.length * 44 + 8, 80)}>
                    <BarChart data={pageItems} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                      <XAxis type="number" tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => `${v.toFixed(0)}%`} axisLine={false} tickLine={false} />
                      <YAxis type="category" dataKey="name" width={150} tick={<CategoryTick axisWidth={150} />} axisLine={false} tickLine={false} />
                      <Tooltip
                        contentStyle={TS}
                        itemStyle={ITEM_STYLE}
                        labelStyle={LABEL_STYLE}
                        cursor={{ fill: 'var(--surface-2)' }}
                        wrapperStyle={{ outline: 'none' }}
                        formatter={numericTooltip((v, name, props) => {
                          const roi = (props.payload as { roi?: number } | undefined)?.roi
                          const suffix = roi != null ? `  (ROI ${roi.toFixed(2)}x)` : ''
                          return [`${v.toFixed(1)}%${name === 'contrib_pct' ? suffix : ''}`, name === 'spend_pct' ? 'Spend Share' : 'Contribution Share']
                        })}
                      />
                      <Bar dataKey="spend_pct" name="Spend Share" fill="var(--line-strong)" radius={[0, 2, 2, 0]} barSize={10} />
                      <Bar dataKey="contrib_pct" name="Contribution Share" radius={[0, 4, 4, 0]} barSize={10}>
                        {pageItems.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </ChartPanel>
            )}
          </>
        )}
      </div>

      {/* ── KPI Comparison — horizontal bar ────────────────────────────────── */}
      {barData.length > 0 && (
        <ChartPanel
          title="Total Predicted KPI"
          subtitle="Forecasted KPI outcome across all scenarios — winner highlighted in green, sorted high to low"
          filename="scenarios-kpi"
          items={sortedByKpi}
          filterKey={(item) => item.fullName}
          pageSize={8}
          exportData={sortedByKpi.map((s) => ({ scenario: s.fullName, predicted_kpi: s.kpi, spend: s.spend, roi: s.roi }))}
        >
          {(pageItems) => (
            <ResponsiveContainer width="100%" height={Math.max(pageItems.length * 44 + 8, 80)}>
              <BarChart data={pageItems} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                <XAxis type="number" tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => formatCurrency(v, true)} axisLine={false} tickLine={false} />
                <YAxis type="category" dataKey="name" width={160} tick={<CategoryTick axisWidth={160} />} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={TS}
                  itemStyle={ITEM_STYLE}
                  labelStyle={LABEL_STYLE}
                  cursor={{ fill: 'var(--surface-2)' }}
                  wrapperStyle={{ outline: 'none' }}
                  formatter={numericTooltip((v) => [formatCurrency(v), 'Predicted KPI'])}
                />
                <Bar dataKey="kpi" radius={[0, 4, 4, 0]}>
                  {pageItems.map((entry, i) => (
                    <Cell key={i} fill={entry.id === bestKpi?.id ? 'var(--good)' : entry.color} opacity={entry.id === bestKpi?.id ? 1 : 0.65} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartPanel>
      )}

      {/* ── KPI vs Spend scatter — efficiency frontier ──────────────────────── */}
      {barData.length >= 2 && (
        <div className={SECTION}>
          <div className="mb-4">
            <h3 className="text-sm font-semibold text-text">Efficiency Frontier</h3>
            <p className="mt-0.5 text-xs text-text-muted">KPI vs total spend — top-left scenarios deliver high returns on low budget; bottom-right are expensive for their output</p>
          </div>
          <ResponsiveContainer width="100%" height={300}>
            <ScatterChart margin={{ top: 20, right: 24, bottom: 20, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
              <XAxis
                type="number"
                dataKey="spend"
                name="Total Spend"
                tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                tickFormatter={(v) => formatCurrency(v, true)}
                axisLine={false}
                tickLine={false}
                label={{ value: 'Total Spend →', position: 'insideBottomRight', offset: -8, fontSize: 11, fill: 'var(--text-muted)' }}
              />
              <YAxis
                type="number"
                dataKey="kpi"
                name="Predicted KPI"
                tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                tickFormatter={(v) => formatCurrency(v, true)}
                axisLine={false}
                tickLine={false}
                width={64}
                label={{ value: '↑ KPI', angle: -90, position: 'insideTopLeft', offset: 8, fontSize: 11, fill: 'var(--text-muted)' }}
              />
              <Tooltip
                contentStyle={TS}
                itemStyle={ITEM_STYLE}
                labelStyle={LABEL_STYLE}
                wrapperStyle={{ outline: 'none' }}
                cursor={{ strokeDasharray: '3 3', stroke: 'var(--line)' }}
                formatter={numericTooltip((v, name) => [
                  name === 'Total Spend' ? formatCurrency(v) : name === 'Predicted KPI' ? formatCurrency(v) : v,
                  name,
                ])}
              />
              <Scatter data={barData} shape={<ScenarioDot />} />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      )}

      {/* ── ROI Leaderboard — ranked progress bars ──────────────────────────── */}
      {barData.filter((s) => s.roi > 0).length > 0 && (
        <ChartPanel
          title="ROI Leaderboard"
          subtitle="Blended ROI ranked — indigo bars are above average, gray bars are below — dashed line at average"
          filename="scenarios-roi-leaderboard"
          items={sortedByRoi}
          filterKey={(item) => item.fullName}
          pageSize={8}
          exportData={sortedByRoi.map((s) => ({ scenario: s.fullName, roi: s.roi, vs_avg: (s.roi - avgRoi).toFixed(4) }))}
        >
          {(pageItems) => {
            const maxRoi = Math.max(...pageItems.map((s) => s.roi), 0.001)
            const avgPct = (avgRoi / maxRoi) * 100
            return (
              <div className="space-y-3 pt-1">
                {pageItems.map((s) => {
                  const pct = (s.roi / maxRoi) * 100
                  const isAboveAvg = s.roi >= avgRoi
                  const barColor = isAboveAvg ? 'var(--ch-1)' : 'var(--line-strong)'
                  const isWinner = s.id === bestRoi?.id
                  return (
                    <div key={s.id} className="flex items-center gap-3">
                      <span className="w-44 shrink-0 truncate text-xs text-text-secondary">{s.fullName}</span>
                      <div className="relative flex-1 overflow-visible rounded-full bg-surface-2" style={{ height: 8 }}>
                        <div
                          className="h-full rounded-full"
                          style={{ width: `${pct}%`, background: barColor }}
                        />
                        {/* Average reference tick */}
                        <div
                          className="absolute top-0 h-full border-l border-dashed border-accent/50"
                          style={{ left: `${avgPct}%` }}
                        />
                      </div>
                      <span
                        className="w-14 shrink-0 text-right font-mono text-[11px]"
                        style={{ color: isWinner ? 'var(--accent)' : isAboveAvg ? 'var(--text-secondary)' : 'var(--text-muted)' }}
                      >
                        {s.roi.toFixed(2)}x
                      </span>
                      {isWinner && (
                        <span className="w-8 shrink-0 text-xs font-medium text-accent">best</span>
                      )}
                      {!isWinner && <span className="w-8 shrink-0" />}
                    </div>
                  )
                })}
                {avgRoi > 0 && (
                  <p className="pt-1 text-xs text-text-muted">
                    Avg ROI: {avgRoi.toFixed(2)}x — dashed line marks the threshold
                  </p>
                )}
              </div>
            )
          }}
        </ChartPanel>
      )}

      {/* ── Scenarios Table ────────────────────────────────────────────────── */}
      <div className={SECTION}>
        <div className="mb-4 flex items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-text">All Scenarios</h3>
            <p className="mt-0.5 text-xs text-text-muted">Click a row to view full channel breakdown — right-click to export</p>
          </div>
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-text-muted" />
            <input data-filter
              type="text"
              placeholder="Filter scenarios…"
              value={tableSearch}
              onChange={(e) => setTableSearch(e.target.value)}
              className="w-36 rounded border border-control-border bg-surface-sunken py-1 pl-6 pr-2 text-xs text-text placeholder:text-text-muted"
            />
          </div>
        </div>
        <Table
          columns={tableColumns}
          rows={filteredScenarios}
          rowKey={(r) => r.id}
          defaultSort={{ key: 'total_predicted_kpi', dir: 'desc' }}
          onRowClick={(r) => setViewScenarioId(r.id)}
          exportFilename="insights-scenarios"
          pageSize={10}
          resetKey={tableSearch}
          dense
        />
      </div>

      <ScenarioDetailModal scenarioId={viewScenarioId} onClose={() => setViewScenarioId(null)} />

    </div>
  )
}
