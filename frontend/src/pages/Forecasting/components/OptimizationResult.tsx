import { useState, useMemo } from 'react'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid, Cell, Legend, ReferenceLine,
} from 'recharts'
import { Target, TrendingUp, DollarSign, CheckCircle, XCircle, Save, Search } from 'lucide-react'
import { Card, CardHeader, CardTitle, StatCard } from '@/components/ui/Card'
import { Table, type TableColumn } from '@/components/ui/Table'
import { Button } from '@/components/ui/Button'
import { formatCurrency, formatNumber, formatPct } from '@/lib/utils'
import { tooltipProps } from './chartTooltipStyle'
import { ChartPanel } from '@/components/charts/ChartPanel'
import { PredictionIntervalBars } from './PredictionIntervalBars'
import type { OptimizeResultData } from '../types'
import { CategoryTick, categoryAxisWidth } from '@/components/charts/CategoryTick'
import { numericTooltip } from '@/components/charts/tooltipFormatter'

const CHART_PAGE = 10

type Allocation = OptimizeResultData['optimal_allocations'][number]

type EnrichedAllocation = Allocation & {
  current_contribution: number
  optimal_contribution: number
  contribution_delta: number
  current_roi: number
}

type MergedMetric = 'spend' | 'kpi' | 'roi' | 'marginal'

const METRIC_TABS: { key: MergedMetric; label: string }[] = [
  { key: 'spend',    label: 'Spend' },
  { key: 'kpi',      label: 'KPI Contribution' },
  { key: 'roi',      label: 'ROI' },
  { key: 'marginal', label: 'Marginal ROI' },
]

function logDomain(values: number[]): [number, number] {
  const pos = values.filter((v) => v > 0)
  if (pos.length === 0) return [1, 10]
  return [Math.max(1, Math.min(...pos) * 0.5), Math.max(...pos) * 1.2]
}

const ALLOC_COLUMNS: TableColumn<EnrichedAllocation>[] = [
  {
    key: 'channel_name', header: 'Channel', sortable: true,
    sortValue: (r) => r.channel_name,
    render: (r) => <span className="text-text">{r.channel_name}</span>,
  },
  {
    key: 'change_pct', header: 'Budget shift', align: 'right', sortable: true,
    sortValue: (r) => r.change_pct,
    exportValue: (r) => `${r.change_pct >= 0 ? '+' : ''}${r.change_pct.toFixed(1)}%`,
    render: (r) => (
      <span className={`font-mono ${r.change_pct >= 0 ? 'text-good' : 'text-critical'}`}>
        {r.change_pct >= 0 ? '+' : ''}{r.change_pct.toFixed(1)}%
      </span>
    ),
  },
  {
    key: 'current_spend_total', header: 'Current spend', align: 'right', sortable: true,
    sortValue: (r) => r.current_spend_total, exportValue: (r) => r.current_spend_total,
    render: (r) => <span data-numeric className="font-mono text-text-muted">{formatCurrency(r.current_spend_total, true)}</span>,
  },
  {
    key: 'optimal_spend_total', header: 'Optimal spend', align: 'right', sortable: true,
    sortValue: (r) => r.optimal_spend_total, exportValue: (r) => r.optimal_spend_total,
    render: (r) => <span data-numeric className="font-mono text-text">{formatCurrency(r.optimal_spend_total, true)}</span>,
  },
  {
    key: 'current_roi' as any, header: 'ROI now', align: 'right', sortable: true,
    sortValue: (r) => r.current_roi,
    exportValue: (r) => `${r.current_roi.toFixed(2)}x`,
    render: (r) => (
      <span data-numeric className="font-mono text-text-muted">{r.current_roi > 0 ? `${r.current_roi.toFixed(2)}x` : '—'}</span>
    ),
  },
  {
    key: 'expected_roi', header: 'ROI optimal', align: 'right', sortable: true,
    sortValue: (r) => r.expected_roi,
    exportValue: (r) => `${r.expected_roi.toFixed(2)}x`,
    render: (r) => {
      const better = r.current_roi > 0 && r.expected_roi > r.current_roi
      const worse  = r.current_roi > 0 && r.expected_roi < r.current_roi
      return (
        <span className={`font-mono ${better ? 'text-good' : worse ? 'text-critical' : 'text-text-secondary'}`}>
          {r.expected_roi.toFixed(2)}x{better ? ' ↑' : worse ? ' ↓' : ''}
        </span>
      )
    },
  },
  {
    key: 'contribution_delta' as any, header: 'KPI gain', align: 'right', sortable: true,
    sortValue: (r) => r.contribution_delta, exportValue: (r) => r.contribution_delta,
    render: (r) => {
      if (r.contribution_delta === 0 && r.current_contribution === 0) return <span className="text-text-muted">—</span>
      return (
        <span className={`font-mono ${r.contribution_delta >= 0 ? 'text-good' : 'text-critical'}`}>
          {r.contribution_delta >= 0 ? '+' : ''}{formatNumber(r.contribution_delta, true)}
        </span>
      )
    },
  },
  {
    key: 'marginal_roi_at_optimum', header: 'Marginal ROI', align: 'right', sortable: true,
    sortValue: (r) => r.marginal_roi_at_optimum ?? 0,
    exportValue: (r) => (r.marginal_roi_at_optimum ?? 0).toFixed(4),
    render: (r) => (
      <span className="font-mono text-text-muted" title="KPI per extra $1 at optimum — equal across unconstrained channels at the true optimum">
        {(r.marginal_roi_at_optimum ?? 0).toFixed(4)}
      </span>
    ),
  },
  {
    key: 'weight' as any, header: 'Weight', align: 'right', sortable: true,
    sortValue: (r) => r.weight ?? 1,
    exportValue: (r) => r.weight ?? 1,
    render: (r) => (
      <span
        className={`font-mono ${(r.weight ?? 1) !== 1 ? 'text-accent' : 'text-text-muted'}`}
        title="Strategic priority used in this optimisation — 1.0 means no tilt beyond raw ROI"
      >
        {(r.weight ?? 1).toFixed(2)}x
      </span>
    ),
  },
]

interface OptimizationResultProps {
  result: OptimizeResultData
  onSaveAsScenario?: (name: string) => Promise<void>
  saving?: boolean
}

export function OptimizationResult({ result, onSaveAsScenario, saving }: OptimizationResultProps) {
  const [saveName, setSaveName]     = useState('')
  const [saved, setSaved]           = useState(false)
  const [tableSearch, setTableSearch] = useState('')
  const [mergedMetric, setMergedMetric] = useState<MergedMetric>('spend')
  const [mergedLog, setMergedLog]   = useState(false)

  const currentScenario   = result.scenarios?.find((s) => s.name === 'current')
  const optimizedScenario = result.scenarios?.find((s) => s.name === 'optimized')

  const currentByChannel = useMemo(
    () => Object.fromEntries((currentScenario?.by_channel ?? []).map((c) => [c.channel_id, c])),
    [currentScenario],
  )
  const optimizedByChannel = useMemo(
    () => Object.fromEntries((optimizedScenario?.by_channel ?? []).map((c) => [c.channel_id, c])),
    [optimizedScenario],
  )

  const enrichedAllocations = useMemo<EnrichedAllocation[]>(
    () =>
      result.optimal_allocations.map((a) => ({
        ...a,
        current_roi:          currentByChannel[a.channel_id]?.roi ?? 0,
        current_contribution:  currentByChannel[a.channel_id]?.total_contribution ?? 0,
        optimal_contribution:  optimizedByChannel[a.channel_id]?.total_contribution ?? 0,
        contribution_delta:
          (optimizedByChannel[a.channel_id]?.total_contribution ?? 0) -
          (currentByChannel[a.channel_id]?.total_contribution ?? 0),
      })),
    [result.optimal_allocations, currentByChannel, optimizedByChannel],
  )

  // Chart 1 — sorted by biggest absolute budget change
  const shiftSorted = useMemo(
    () => [...enrichedAllocations].sort((a, b) => Math.abs(b.change_pct) - Math.abs(a.change_pct)),
    [enrichedAllocations],
  )

  // Chart 2 — sorted by the active metric
  const mergedSorted = useMemo(() => {
    const arr = [...enrichedAllocations]
    switch (mergedMetric) {
      case 'spend':    return arr.sort((a, b) => b.optimal_spend_total  - a.optimal_spend_total)
      case 'kpi':      return arr.sort((a, b) => b.optimal_contribution - a.optimal_contribution)
      case 'roi':      return arr.sort((a, b) => b.expected_roi         - a.expected_roi)
      case 'marginal': return arr.sort((a, b) => (b.marginal_roi_at_optimum ?? 0) - (a.marginal_roi_at_optimum ?? 0))
    }
  }, [enrichedAllocations, mergedMetric])

  // Tooltip + axis formatters keyed by active metric
  const mergedFmt = {
    tick: (v: number) => {
      switch (mergedMetric) {
        case 'spend':    return formatCurrency(v, true)
        case 'kpi':      return formatNumber(v, true)
        case 'roi':      return `${v.toFixed(1)}x`
        case 'marginal': return v.toFixed(3)
      }
    },
    tooltip: (v: number, name: string): [string, string] => {
      switch (mergedMetric) {
        case 'spend':    return [formatCurrency(v, true), name]
        case 'kpi':      return [formatNumber(v, true), name]
        case 'roi':      return [`${v.toFixed(2)}x ROI`, name]
        case 'marginal': return [`${v.toFixed(4)} KPI / $1`, name]
      }
    },
  }

  const mergedSubtitle = {
    spend:   `Total spend per channel over ${result.n_periods} weeks.`,
    kpi:     'Predicted media-driven KPI contribution at current vs optimal budget.',
    roi:     'Return on investment (contribution ÷ spend) at current vs optimal budget.',
    marginal:'KPI gained per extra $1 at optimum — equal across unconstrained channels at the true optimum.',
  }[mergedMetric]

  const mergedOptColor = { spend: 'var(--ch-1)', kpi: 'var(--ch-2)', roi: 'var(--ch-1)', marginal: 'var(--ch-1)' }[mergedMetric]
  const showMergedLog  = mergedMetric === 'spend' || mergedMetric === 'kpi'

  // Table
  const filteredAllocations = enrichedAllocations.filter((a) =>
    a.channel_name.toLowerCase().includes(tableSearch.toLowerCase()),
  )

  async function handleSave() {
    if (!saveName.trim() || !onSaveAsScenario) return
    await onSaveAsScenario(saveName.trim())
    setSaveName('')
    setSaved(true)
    setTimeout(() => setSaved(false), 3000)
  }

  // Export rows for the channel comparison chart (all items, metric-specific columns)
  const mergedExportData = useMemo(() => mergedSorted.map((a) => {
    const base = { Channel: a.channel_name }
    switch (mergedMetric) {
      case 'spend':    return { ...base, 'Current Spend': a.current_spend_total, 'Optimal Spend': a.optimal_spend_total }
      case 'kpi':      return { ...base, 'Current KPI Contribution': a.current_contribution, 'Optimal KPI Contribution': a.optimal_contribution }
      case 'roi':      return { ...base, 'Current ROI': a.current_roi, 'Optimal ROI': a.expected_roi }
      case 'marginal': return { ...base, 'Marginal ROI at Optimum': a.marginal_roi_at_optimum ?? 0 }
    }
  }), [mergedSorted, mergedMetric])

  return (
    <div className="space-y-4">

      {/* ── Save as scenario ─────────────────────────────────────────────── */}
      {onSaveAsScenario && (
        <div className="flex items-center gap-2 rounded border border-line bg-surface-sunken px-4 py-3">
          <Save className="h-4 w-4 shrink-0 text-accent" />
          <input
            type="text"
            placeholder="Name this optimized scenario…"
            value={saveName}
            onChange={(e) => setSaveName(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') handleSave() }}
            className="min-w-0 flex-1 bg-transparent text-sm text-text placeholder:text-text-muted"
          />
          {saved ? (
            <span className="flex items-center gap-1 text-xs text-good">
              <CheckCircle className="h-3.5 w-3.5" /> Saved
            </span>
          ) : (
            <Button size="sm" loading={saving} disabled={!saveName.trim()} onClick={handleSave}>
              Save to Scenarios
            </Button>
          )}
        </div>
      )}

      {/* ── Summary stats ────────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <StatCard label="Optimal KPI"   value={formatNumber(result.optimal_total_kpi, true)}    icon={<Target className="h-5 w-5" />} />
        <StatCard label="KPI Uplift"    value={formatPct(result.uplift_pct)}                     icon={<TrendingUp className="h-5 w-5" />} />
        <StatCard label="Optimal Spend" value={formatCurrency(result.optimal_total_spend, true)} icon={<DollarSign className="h-5 w-5" />} />
        <StatCard
          label="Converged"
          value={result.optimizer_converged ? 'Yes' : 'No'}
          icon={result.optimizer_converged ? <CheckCircle className="h-5 w-5" /> : <XCircle className="h-5 w-5" />}
        />
      </div>

      {/* ── Equimarginal quality banner ───────────────────────────────────── */}
      {result.equimarginal_cv !== undefined && (
        <div className={`rounded border px-4 py-3 text-xs ${
          result.equimarginal_cv < 0.05  ? 'border-good/30 bg-good/5'
          : result.equimarginal_cv < 0.15 ? 'border-warning/30 bg-warning/5'
          :                                  'border-critical/30 bg-critical/5'
        }`}>
          <div className="flex items-center justify-between">
            <span className={`font-medium ${
              result.equimarginal_cv < 0.05 ? 'text-good'
              : result.equimarginal_cv < 0.15 ? 'text-warning' : 'text-critical'
            }`}>
              {result.equimarginal_cv < 0.05
                ? 'Budget well-balanced — equimarginal condition satisfied'
                : result.equimarginal_cv < 0.15
                ? 'Marginal returns slightly unequal — some channels are at their bounds'
                : 'Significant imbalance — check if constraints are too tight'}
            </span>
            <span data-numeric className="font-mono text-text-muted">CV = {(result.equimarginal_cv * 100).toFixed(1)}%</span>
          </div>
          <p className="mt-1 text-text-muted">
            At the optimum every unconstrained channel yields the same incremental KPI per dollar (equimarginal principle). CV near 0% = globally optimal allocation.
          </p>
        </div>
      )}

      {/* ── Chart 1: Channel Budget Shifts ───────────────────────────────── */}
      <ChartPanel
        title="Channel Budget Shifts"
        subtitle="Green = more budget, red = less. Sorted by biggest absolute change — channels being most rebalanced appear first."
        filename="optimization-budget-shifts"
        exportData={shiftSorted.map((a) => ({
          Channel: a.channel_name,
          'Change %': `${a.change_pct >= 0 ? '+' : ''}${a.change_pct.toFixed(1)}%`,
          'Current Spend': a.current_spend_total,
          'Optimal Spend': a.optimal_spend_total,
        }))}
        items={shiftSorted}
        filterKey={(a) => a.channel_name}
        pageSize={CHART_PAGE}
      >
        {(pageItems) => {
          const data = pageItems.map((a) => ({ name: a.channel_name, change: parseFloat(a.change_pct.toFixed(1)) }))
          const yW   = categoryAxisWidth(data.map((d) => d.name), { min: 90, max: 140 })
          const h    = Math.max(120, data.length * 32)
          return (
            <ResponsiveContainer width="100%" height={h}>
              <BarChart data={data} layout="vertical" margin={{ top: 4, right: 64, bottom: 4, left: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                <XAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }} type="number" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} tickFormatter={(v) => `${v > 0 ? '+' : ''}${v.toFixed(0)}%`} />
                <YAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }} type="category" dataKey="name" width={yW} tick={<CategoryTick axisWidth={yW} />} />
                <ReferenceLine x={0} stroke="var(--line-strong)" />
                <Tooltip {...tooltipProps} formatter={numericTooltip((v) => [`${v >= 0 ? '+' : ''}${v.toFixed(1)}%`, 'Budget change'])} />
                <Bar dataKey="change" radius={[0, 2, 2, 0]}>
                  {data.map((d, i) => <Cell key={i} fill={d.change >= 0 ? 'var(--good)' : 'var(--critical)'} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )
        }}
      </ChartPanel>

      {/* ── Chart 2: Channel Comparison (metric-switched) ────────────────── */}
      <ChartPanel
        title="Channel Comparison"
        subtitle={mergedSubtitle}
        filename={`optimization-${mergedMetric}`}
        exportData={mergedExportData}
        items={mergedSorted}
        filterKey={(a) => a.channel_name}
        pageSize={CHART_PAGE}
        resetKey={mergedMetric}
        isLog={showMergedLog ? mergedLog : undefined}
        onLogChange={showMergedLog ? (v) => setMergedLog(v) : undefined}
        headerActions={
          <div className="flex flex-wrap gap-1">
            {METRIC_TABS.map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => { setMergedMetric(tab.key); if (tab.key !== 'spend' && tab.key !== 'kpi') setMergedLog(false) }}
                className={`rounded px-2.5 py-1 text-xs font-medium transition-colors duration-[180ms] ease-instrument ${
                  mergedMetric === tab.key
                    ? 'bg-accent/20 text-accent ring-1 ring-accent/30'
                    : 'text-text-muted hover:bg-surface-2 hover:text-text-secondary'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        }
      >
        {(pageItems, isLog) => {
          type Row = { name: string; Current?: number; Optimal?: number; 'Marginal ROI'?: number }
          const data: Row[] = pageItems.map((a) => {
            if (mergedMetric === 'marginal') return { name: a.channel_name, 'Marginal ROI': parseFloat((a.marginal_roi_at_optimum ?? 0).toFixed(4)) }
            const curr = mergedMetric === 'spend' ? Math.round(a.current_spend_total)  : mergedMetric === 'kpi' ? Math.round(a.current_contribution)  : parseFloat(a.current_roi.toFixed(3))
            const opt  = mergedMetric === 'spend' ? Math.round(a.optimal_spend_total) : mergedMetric === 'kpi' ? Math.round(a.optimal_contribution) : parseFloat(a.expected_roi.toFixed(3))
            return { name: a.channel_name, Current: curr, Optimal: opt }
          })
          const yW  = categoryAxisWidth(data.map((d) => d.name), { min: 90, max: 140 })
          const h   = Math.max(120, data.length * 32)
          const allVals = data.flatMap((d) => [d.Current ?? 0, d.Optimal ?? 0, d['Marginal ROI'] ?? 0]).filter(Boolean)
          const xDomain: any = isLog ? logDomain(allVals) : [0, 'auto']
          return (
            <ResponsiveContainer width="100%" height={h}>
              <BarChart data={data} layout="vertical" margin={{ top: 4, right: 16, bottom: 4, left: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                <XAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }}
                  type="number"
                  scale={isLog ? 'log' : 'linear'}
                  domain={xDomain}
                  tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                  tickFormatter={mergedFmt.tick}
                  allowDataOverflow
                />
                <YAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }} type="category" dataKey="name" width={yW} tick={<CategoryTick axisWidth={yW} />} />
                {mergedMetric === 'roi' && (
                  <ReferenceLine x={1} stroke="var(--line-strong)" strokeDasharray="4 2"
                    label={{ value: '1×', position: 'insideTopRight', fill: 'var(--text-muted)', fontSize: 11 }} />
                )}
                <Tooltip {...tooltipProps} formatter={numericTooltip(mergedFmt.tooltip)} />
                {mergedMetric === 'marginal' ? (
                  <Bar dataKey="Marginal ROI" name="Marginal ROI" radius={[0, 2, 2, 0]}>
                    {data.map((d, i) => {
                      const v = d['Marginal ROI'] ?? 0
                      const fill = v > 1 ? 'var(--good)' : v > 0.5 ? 'var(--ch-1)' : v > 0.1 ? 'var(--warning)' : 'var(--critical)'
                      return <Cell key={i} fill={fill} />
                    })}
                  </Bar>
                ) : (
                  <>
                    <Legend wrapperStyle={{ fontSize: 11, color: 'var(--text-secondary)', paddingTop: 4 }} />
                    <Bar dataKey="Current" name="Current" fill="var(--line-strong)" radius={[0, 2, 2, 0]} />
                    <Bar dataKey="Optimal" name="Optimal" fill={mergedOptColor} radius={[0, 2, 2, 0]} />
                  </>
                )}
              </BarChart>
            </ResponsiveContainer>
          )
        }}
      </ChartPanel>

      {/* ── KPI Forecast — Confidence Ranges ─────────────────────────────── */}
      {(currentScenario || optimizedScenario) && (
        <Card>
          <CardHeader>
            <CardTitle>KPI Forecast — Confidence Ranges</CardTitle>
          </CardHeader>
          <p className="mb-3 px-0 text-xs text-text-muted">
            Bayesian posterior uncertainty. The central estimate is the point prediction; ranges show how wide the model's uncertainty is — narrower = more confident.
          </p>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {currentScenario && Object.keys(currentScenario.prediction_intervals).length > 0 && (
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="mb-3 text-xs font-medium text-text-secondary">Current allocation</p>
                <PredictionIntervalBars intervals={currentScenario.prediction_intervals} pointEstimate={currentScenario.total_predicted_kpi} />
              </div>
            )}
            {optimizedScenario && Object.keys(optimizedScenario.prediction_intervals).length > 0 && (
              <div className="rounded border border-line bg-surface-sunken px-4 py-3">
                <p className="mb-3 text-xs font-medium text-text-secondary">Optimized allocation</p>
                <PredictionIntervalBars intervals={optimizedScenario.prediction_intervals} pointEstimate={optimizedScenario.total_predicted_kpi} />
              </div>
            )}
          </div>
        </Card>
      )}

      {/* ── Channel Reallocation table ────────────────────────────────────── */}
      <Card>
        <CardHeader>
          <CardTitle>Channel Reallocation Details</CardTitle>
          {enrichedAllocations.length > 8 && (
            <div className="relative">
              <Search className="absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-text-muted" />
              <input data-filter
                type="text"
                placeholder="Filter channels…"
                value={tableSearch}
                onChange={(e) => setTableSearch(e.target.value)}
                className="rounded border border-control-border bg-surface-sunken py-1 pl-6 pr-2 text-xs text-text placeholder:text-text-muted"
              />
            </div>
          )}
        </CardHeader>
        <p className="mb-2 text-xs text-text-muted">
          ROI ↑/↓ = better/worse than current. KPI gain = contribution delta at optimal vs current spend. Marginal ROI = KPI per extra $1 at optimum (equal across unconstrained channels at the true optimum).
        </p>
        <Table<EnrichedAllocation>
          columns={ALLOC_COLUMNS}
          rows={filteredAllocations}
          rowKey={(r) => r.channel_id}
          exportFilename="optimization-reallocation"
          defaultSort={{ key: 'change_pct', dir: 'desc' }}
          pageSize={10}
          resetKey={tableSearch}
          dense
        />
      </Card>

    </div>
  )
}
