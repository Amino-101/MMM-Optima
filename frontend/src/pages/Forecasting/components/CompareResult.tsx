import { useMemo } from 'react'
import {
  ResponsiveContainer, BarChart, Bar, Cell, XAxis, YAxis, Tooltip, CartesianGrid, ReferenceLine,
  ScatterChart, Scatter, ZAxis, Legend,
} from 'recharts'
import { AlertTriangle, CheckCircle2, TrendingUp, Zap } from 'lucide-react'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/Badge'
import { Table, type TableColumn } from '@/components/ui/Table'
import { formatCurrency, formatNumber, formatPct } from '@/lib/utils'
import { tooltipProps } from './chartTooltipStyle'
import { ChartCard } from '@/components/charts/ChartCard'
import type { CompareResultData } from '../types'
import { CategoryTick, categoryAxisWidth } from '@/components/charts/CategoryTick'
import { numericTooltip } from '@/components/charts/tooltipFormatter'

interface CompareResultProps {
  result: CompareResultData
  loading?: boolean
  onClose: () => void
}

interface RankedRow {
  scenario_id: string
  name: string
  rank: number
  total_predicted_kpi: number
  total_spend: number
  roi: number
  incremental_kpi: number
  incremental_pct: number
  uplift_vs_best_pct: number
  is_best_kpi: boolean
  is_best_roi: boolean
}

const WIN_COLOR = 'var(--signal)'
const CHART_H = 240

// Truncate long names for chart axes
const short = (name: string, max = 20) =>
  name.length > max ? `${name.slice(0, max - 1)}…` : name

const TABLE_COLUMNS: TableColumn<RankedRow>[] = [
  {
    key: 'rank',
    header: 'Rank',
    width: 'w-[6%]',
    sortable: true,
    sortValue: (r) => r.rank,
    render: (r) => <span className="text-text-muted">#{r.rank}</span>,
  },
  {
    key: 'name',
    header: 'Scenario',
    sortable: true,
    sortValue: (r) => r.name,
    exportValue: (r) => r.name,
    render: (r) => (
      <span className="flex items-center gap-1.5 flex-wrap">
        <span className="text-text font-medium">{r.name}</span>
        {r.is_best_kpi && <Badge variant="success">Best KPI</Badge>}
        {r.is_best_roi && !r.is_best_kpi && <Badge variant="info">Best ROI</Badge>}
      </span>
    ),
  },
  {
    key: 'kpi',
    header: 'Total KPI',
    align: 'right',
    sortable: true,
    sortValue: (r) => r.total_predicted_kpi,
    exportValue: (r) => r.total_predicted_kpi,
    render: (r) => <span data-numeric className="font-mono text-text">{formatNumber(r.total_predicted_kpi, true)}</span>,
  },
  {
    key: 'incremental_kpi',
    header: 'Incremental KPI',
    align: 'right',
    sortable: true,
    sortValue: (r) => r.incremental_kpi,
    exportValue: (r) => r.incremental_kpi,
    render: (r) => (
      <span className="font-mono text-text">
        {formatNumber(r.incremental_kpi, true)}
        <span data-numeric className="ml-1 text-xs text-text-muted">({r.incremental_pct.toFixed(0)}%)</span>
      </span>
    ),
  },
  {
    key: 'spend',
    header: 'Total Spend',
    align: 'right',
    sortable: true,
    sortValue: (r) => r.total_spend,
    exportValue: (r) => r.total_spend,
    render: (r) => <span data-numeric className="font-mono text-text-secondary">{formatCurrency(r.total_spend, true)}</span>,
  },
  {
    key: 'roi',
    header: 'ROI',
    align: 'right',
    sortable: true,
    sortValue: (r) => r.roi,
    exportValue: (r) => r.roi,
    render: (r) => (
      <span data-numeric className={`font-mono ${r.roi < 1 ? 'text-critical' : 'text-text-secondary'}`}>{r.roi.toFixed(2)}x</span>
    ),
  },
  {
    key: 'uplift',
    header: 'Uplift vs Best',
    align: 'right',
    sortable: true,
    sortValue: (r) => r.uplift_vs_best_pct,
    exportValue: (r) => r.uplift_vs_best_pct,
    render: (r) => (
      <span className={`font-mono ${r.uplift_vs_best_pct === 0 ? 'text-good' : 'text-critical'}`}>
        {r.uplift_vs_best_pct === 0 ? '—' : formatPct(r.uplift_vs_best_pct)}
      </span>
    ),
  },
]

export function CompareResult({ result, loading, onClose }: CompareResultProps) {
  const ranked = result.ranked_scenarios

  const rows = useMemo<RankedRow[]>(() =>
    ranked.map((s, i) => {
      const incremental_kpi = s.roi * s.total_spend
      return {
        scenario_id: s.scenario_id,
        name: s.name,
        rank: i + 1,
        total_predicted_kpi: s.total_predicted_kpi,
        total_spend: s.total_spend,
        roi: s.roi,
        incremental_kpi,
        incremental_pct: s.total_predicted_kpi > 0 ? (incremental_kpi / s.total_predicted_kpi) * 100 : 0,
        uplift_vs_best_pct: s.uplift_vs_best_pct,
        is_best_kpi: s.scenario_id === result.best_kpi_scenario_id,
        is_best_roi: s.scenario_id === result.best_roi_scenario_id,
      }
    })
  , [ranked, result])

  // ── Derived chart datasets ──────────────────────────────────────────────────

  // Chart 1: KPI composition (stacked horizontal bar)
  const compositionData = rows.map((r) => ({
    name: short(r.name),
    id: r.scenario_id,
    baseline: Math.round(r.total_predicted_kpi - r.incremental_kpi),
    incremental: Math.round(r.incremental_kpi),
  }))

  // Chart 2: ROI vs Budget bubble (scatter)
  const bubbleData = rows.map((r) => ({
    x: Math.round(r.total_spend),
    y: parseFloat(r.roi.toFixed(3)),
    z: Math.round(r.incremental_kpi),
    name: r.name,
    id: r.scenario_id,
  }))

  // Chart 3: Incremental KPI — absolute media-driven KPI per scenario, sorted descending
  const incrementalData = [...rows]
    .map((r) => ({
      name: short(r.name),
      id: r.scenario_id,
      incremental_kpi: Math.round(r.incremental_kpi),
      pct: r.incremental_pct,
    }))
    .sort((a, b) => b.incremental_kpi - a.incremental_kpi)

  // Chart 4: Efficient Frontier scatter (spend vs total KPI)
  const frontierData = rows.map((r) => ({
    x: Math.round(r.total_spend),
    y: Math.round(r.total_predicted_kpi),
    name: r.name,
    id: r.scenario_id,
  }))

  // Pareto-optimal: no other plan has lower spend AND higher KPI simultaneously
  const paretoIds = useMemo(() => new Set(
    rows
      .filter((s) => !rows.some(
        (o) => o.scenario_id !== s.scenario_id
          && o.total_spend <= s.total_spend
          && o.total_predicted_kpi >= s.total_predicted_kpi
      ))
      .map((s) => s.scenario_id)
  ), [rows])

  // Chart 5: ROI horizontal bar (sorted descending)
  const roiData = [...rows]
    .map((r) => ({ name: short(r.name), id: r.scenario_id, roi: parseFloat(r.roi.toFixed(3)) }))
    .sort((a, b) => b.roi - a.roi)

  // Chart 6: Performance Scorecard — ratio-to-best normalization (100 = best, others % of best)
  // This keeps meaningful differentiation even when one scenario dominates all dimensions.
  const scorecard = useMemo(() => {
    if (rows.length === 0) return []
    // Higher is better: score = val / max * 100
    const normHigh = (val: number, arr: number[]) => {
      const max = Math.max(...arr.filter(isFinite))
      return max > 0 ? Math.round((val / max) * 100) : 0
    }
    // Lower is better: score = min / val * 100
    const normLow = (val: number, arr: number[]) => {
      const min = Math.min(...arr.filter(isFinite))
      return isFinite(val) && val > 0 ? Math.round((min / val) * 100) : 0
    }
    const kpis = rows.map((r) => r.total_predicted_kpi)
    const rois = rows.map((r) => r.roi)
    const cpks = rows.map((r) => r.incremental_kpi > 0 ? r.total_spend / r.incremental_kpi : Infinity)
    const shares = rows.map((r) => r.incremental_pct)
    return rows.map((r) => {
      const cpk = r.incremental_kpi > 0 ? r.total_spend / r.incremental_kpi : Infinity
      return {
        name: short(r.name),
        id: r.scenario_id,
        'Total KPI': normHigh(r.total_predicted_kpi, kpis),
        'ROI': normHigh(r.roi, rois),
        'Cost Eff.': normLow(cpk, cpks),
        'Media Share': normHigh(r.incremental_pct, shares),
      }
    })
  }, [rows])

  // ── Business insight signals ─────────────────────────────────────────────────
  const dominantWinner = result.best_kpi_scenario_id === result.best_roi_scenario_id
  const roiWarnings = rows.filter((r) => r.roi < 1)
  const kpis = rows.map((r) => r.total_predicted_kpi)
  const kpiSpreadPct = kpis.length > 1
    ? ((Math.max(...kpis) - Math.min(...kpis)) / Math.min(...kpis)) * 100
    : 0
  const negligibleSpread = kpiSpreadPct < 2
  const avgIncrementalPct = rows.reduce((s, r) => s + r.incremental_pct, 0) / Math.max(rows.length, 1)
  const bestKpiName = rows.find((r) => r.is_best_kpi)?.name ?? ''
  const bestRoiName = rows.find((r) => r.is_best_roi)?.name ?? ''

  // Shared y-axis width for horizontal bar charts
  const yLabelWidth = categoryAxisWidth(rows.map((r) => short(r.name)))

  const HBAR_MARGIN = { top: 4, right: 16, bottom: 8, left: 0 }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <CardTitle>Scenario Comparison</CardTitle>
          {loading && <span className="text-xs text-text-muted animate-pulse">Updating…</span>}
        </div>
        <Button variant="ghost" size="sm" onClick={onClose}>Dismiss</Button>
      </CardHeader>

      <div className="max-h-[80vh] overflow-y-auto space-y-6 pr-1">

        {/* ── Business insights ── */}
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
          {dominantWinner ? (
            <div className="flex items-start gap-2 rounded border border-good/20 bg-good/5 p-3">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-good" />
              <div>
                <p className="text-xs font-medium text-good">Clear winner</p>
                <p className="mt-0.5 text-xs text-text-muted">
                  <span className="text-text">{bestKpiName}</span> leads on both KPI output and ROI efficiency — no tradeoff to resolve.
                </p>
              </div>
            </div>
          ) : (
            <div className="flex items-start gap-2 rounded border border-warning/20 bg-warning/5 p-3">
              <TrendingUp className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
              <div>
                <p className="text-xs font-medium text-warning">Volume vs efficiency tradeoff</p>
                <p className="mt-0.5 text-xs text-text-muted">
                  Best KPI = <span className="text-text">{bestKpiName}</span>, Best ROI = <span className="text-text">{bestRoiName}</span>. Choose by priority.
                </p>
              </div>
            </div>
          )}

          {negligibleSpread ? (
            <div className="flex items-start gap-2 rounded border border-line bg-surface-2 p-3">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-text-muted" />
              <div>
                <p className="text-xs font-medium text-text-secondary">Negligible KPI spread</p>
                <p className="mt-0.5 text-xs text-text-muted">
                  Only {kpiSpreadPct.toFixed(1)}% between best and worst — allocation choice barely moves the needle.
                </p>
              </div>
            </div>
          ) : (
            <div className="flex items-start gap-2 rounded border border-line bg-surface-2 p-3">
              <Zap className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
              <div>
                <p data-numeric className="text-xs font-medium text-text-secondary">KPI spread: {kpiSpreadPct.toFixed(1)}%</p>
                <p className="mt-0.5 text-xs text-text-muted">
                  Meaningful difference between plans — the allocation choice has real business impact.
                </p>
              </div>
            </div>
          )}

          {roiWarnings.length > 0 ? (
            <div className="flex items-start gap-2 rounded border border-critical/20 bg-critical/5 p-3">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-critical" />
              <div>
                <p className="text-xs font-medium text-critical">ROI below 1x</p>
                <p className="mt-0.5 text-xs text-text-muted">
                  <span className="text-critical">{roiWarnings.map((r) => r.name).join(', ')}</span> cost more than they drive in incremental KPI.
                </p>
              </div>
            </div>
          ) : (
            <div className="flex items-start gap-2 rounded border border-line bg-surface-2 p-3">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-good" />
              <div>
                <p className="text-xs font-medium text-text-secondary">All ROI positive</p>
                <p className="mt-0.5 text-xs text-text-muted">
                  Every plan generates more incremental KPI than it costs — no scenario destroys value.
                </p>
              </div>
            </div>
          )}

          <div className="flex items-start gap-2 rounded border border-line bg-surface-2 p-3">
            <TrendingUp className="mt-0.5 h-4 w-4 shrink-0 text-text-muted" />
            <div>
              <p className="text-xs font-medium text-text-secondary">Media-driven KPI avg</p>
              <p className="mt-0.5 text-xs text-text-muted">
                On average <span data-numeric className="text-text">{avgIncrementalPct.toFixed(0)}%</span> of KPI across scenarios is bought by media spend — the rest is organic baseline.
              </p>
            </div>
          </div>
        </div>

        {/* ── Chart grid 2×3 ── */}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">

          {/* 1. KPI Composition — what am I buying vs getting for free? */}
          <div>
            <p className="text-xs font-semibold text-text-secondary">KPI Composition</p>
            <p className="mb-2 text-xs text-text-muted">
              Each bar = total KPI split into <span className="text-text-muted">organic baseline</span> (always there, zero spend) and{' '}
              <span className="text-accent">media-driven KPI</span> (what your budget is buying). A longer media segment = more of your KPI is purchased.
            </p>
            <ChartCard filename="compare-kpi-composition" data={compositionData}>
              <ResponsiveContainer width="100%" height={CHART_H}>
                <BarChart data={compositionData} layout="vertical" margin={HBAR_MARGIN} barCategoryGap="30%" barSize={32}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                  <XAxis type="number" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} tickFormatter={(v) => formatNumber(v, true)} axisLine={false} tickLine={false} />
                  <YAxis type="category" dataKey="name" tick={<CategoryTick axisWidth={yLabelWidth} />} width={yLabelWidth} axisLine={false} tickLine={false} />
                  <Tooltip
                    {...tooltipProps}
                    formatter={numericTooltip((v, name) => [
                      formatNumber(v, true),
                      name === 'baseline' ? 'Organic baseline (always there)' : 'Media-driven (what spend buys)',
                    ])}
                  />
                  <Bar dataKey="baseline" stackId="kpi" fill="var(--line-strong)" name="Organic baseline" />
                  <Bar dataKey="incremental" stackId="kpi" fill="var(--ch-1)" name="Media-driven KPI" radius={[0, 3, 3, 0]}>
                    {compositionData.map((d) => (
                      <Cell key={d.id} fill={d.id === result.best_kpi_scenario_id ? WIN_COLOR : 'var(--ch-1)'} />
                    ))}
                  </Bar>
                  <Legend
                    wrapperStyle={{ fontSize: 11, paddingTop: 4 }}
                    formatter={(name) => <span style={{ color: 'var(--text-muted)' }}>{name}</span>}
                  />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          {/* 2. ROI vs Budget Bubble — efficiency and volume in one view */}
          <div>
            <p className="text-xs font-semibold text-text-secondary">ROI vs Budget</p>
            <p className="mb-2 text-xs text-text-muted">
              X = total spend, Y = ROI. Bubble size = incremental KPI generated. Best position: top-left (high ROI, low spend).
              Red dashed line = 1x breakeven. <span className="text-warning">Gold</span> = best ROI.
            </p>
            <ChartCard filename="compare-roi-budget" data={bubbleData}>
              <ResponsiveContainer width="100%" height={240}>
                <ScatterChart margin={{ top: 20, right: 24, bottom: 32, left: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
                  <XAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }}
                    type="number" dataKey="x" name="Spend"
                    tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                    tickFormatter={(v) => formatCurrency(v, true)}
                    label={{ value: 'Total Spend', position: 'insideBottom', offset: -16, fill: 'var(--text-muted)', fontSize: 11 }}
                  />
                  <YAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }}
                    type="number" dataKey="y" name="ROI"
                    tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                    tickFormatter={(v) => `${v}x`}
                    label={{ value: 'ROI', angle: -90, position: 'insideLeft', offset: 10, fill: 'var(--text-muted)', fontSize: 11 }}
                  />
                  <ZAxis type="number" dataKey="z" range={[60, 220]} name="Incremental KPI" />
                  <ReferenceLine
                    y={1}
                    stroke="var(--critical)"
                    strokeDasharray="4 2"
                    label={{ value: '1x breakeven', fill: 'var(--critical)', fontSize: 11, position: 'insideTopRight' }}
                  />
                  <Tooltip
                    {...tooltipProps}
                    cursor={{ strokeDasharray: '3 3', stroke: 'var(--line)' }}
                    formatter={numericTooltip((v, name) => [
                      name === 'Spend' ? formatCurrency(v, true)
                        : name === 'ROI' ? `${v.toFixed(2)}x`
                        : formatNumber(v, true),
                      name,
                    ])}
                  />
                  <Scatter
                    data={bubbleData}
                    shape={(props: any) => {
                      const { cx, cy, r, payload } = props
                      const fill = payload.id === result.best_roi_scenario_id ? WIN_COLOR
                        : paretoIds.has(payload.id) ? 'var(--good)' : 'var(--ch-1)'
                      const label = short(payload.name, 14)
                      return (
                        <g>
                          <circle cx={cx} cy={cy} r={r ?? 8} fill={fill} fillOpacity={0.85} />
                          <text x={cx} y={cy - (r ?? 8) - 5} textAnchor="middle" fill="var(--text-secondary)" fontSize={11}>{label}</text>
                        </g>
                      )
                    }}
                  />
                </ScatterChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          {/* 3. Incremental KPI — absolute media-driven KPI each plan bought */}
          <div>
            <p className="text-xs font-semibold text-text-secondary">Incremental KPI</p>
            <p className="mb-2 text-xs text-text-muted">
              Total KPI directly attributable to media spend (= ROI × spend). This is the raw value your budget bought — excluding the organic baseline that happens regardless.{' '}
              <span className="text-warning">Gold</span> = highest media-driven output.
            </p>
            <ChartCard filename="compare-incremental-kpi" data={incrementalData}>
              <ResponsiveContainer width="100%" height={CHART_H}>
                <BarChart data={incrementalData} layout="vertical" margin={HBAR_MARGIN} barCategoryGap="30%" barSize={32}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                  <XAxis type="number" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} tickFormatter={(v) => formatNumber(v, true)} axisLine={false} tickLine={false} />
                  <YAxis type="category" dataKey="name" tick={<CategoryTick axisWidth={yLabelWidth} />} width={yLabelWidth} axisLine={false} tickLine={false} />
                  <Tooltip
                    {...tooltipProps}
                    formatter={numericTooltip((v, _name, entry) => {
                      const d = entry.payload as typeof incrementalData[number]
                      return [`${formatNumber(v, true)} (${d.pct.toFixed(0)}% of total KPI)`, 'Incremental KPI']
                    })}
                  />
                  <Bar dataKey="incremental_kpi" radius={[0, 3, 3, 0]}>
                    {incrementalData.map((d, i) => (
                      <Cell key={d.id} fill={i === 0 ? WIN_COLOR : 'var(--ch-1)'} fillOpacity={0.85} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          {/* 4. Efficient Frontier — which plans dominate on spend AND output? */}
          <div>
            <p className="text-xs font-semibold text-text-secondary">Efficient Frontier</p>
            <p className="mb-2 text-xs text-text-muted">
              Spend (X) vs total KPI (Y). Top-left = ideal (most output, least cost).{' '}
              <span className="text-warning">Gold</span> = best KPI,{' '}
              <span className="text-good">green</span> = Pareto-optimal (no other plan beats it on both axes simultaneously).
            </p>
            <ChartCard filename="compare-frontier" data={frontierData}>
              <ResponsiveContainer width="100%" height={240}>
                <ScatterChart margin={{ top: 20, right: 24, bottom: 32, left: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
                  <XAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }}
                    type="number" dataKey="x" name="Spend"
                    tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                    tickFormatter={(v) => formatCurrency(v, true)}
                    label={{ value: 'Total Spend', position: 'insideBottom', offset: -16, fill: 'var(--text-muted)', fontSize: 11 }}
                  />
                  <YAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }}
                    type="number" dataKey="y" name="KPI"
                    tick={{ fill: 'var(--text-muted)', fontSize: 11 }}
                    tickFormatter={(v) => formatNumber(v, true)}
                    label={{ value: 'Total KPI', angle: -90, position: 'insideLeft', offset: 10, fill: 'var(--text-muted)', fontSize: 11 }}
                  />
                  <ZAxis range={[80, 80]} />
                  <Tooltip
                    {...tooltipProps}
                    cursor={{ strokeDasharray: '3 3', stroke: 'var(--line)' }}
                    formatter={numericTooltip((v, name) => [
                      name === 'Spend' ? formatCurrency(v, true) : formatNumber(v, true),
                      name,
                    ])}
                  />
                  <Scatter
                    data={frontierData}
                    shape={(props: any) => {
                      const { cx, cy, payload } = props
                      const isBestKpi = payload.id === result.best_kpi_scenario_id
                      const isPareto = paretoIds.has(payload.id)
                      const fill = isBestKpi ? WIN_COLOR : isPareto ? 'var(--good)' : 'var(--ch-1)'
                      const label = short(payload.name, 14)
                      return (
                        <g>
                          <circle cx={cx} cy={cy} r={6} fill={fill} />
                          <text x={cx} y={cy - 11} textAnchor="middle" fill="var(--text-secondary)" fontSize={11}>{label}</text>
                        </g>
                      )
                    }}
                  />
                </ScatterChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          {/* 5. ROI — efficiency ranking with breakeven line */}
          <div>
            <p className="text-xs font-semibold text-text-secondary">ROI Ranking</p>
            <p className="mb-2 text-xs text-text-muted">
              Incremental KPI per dollar spent, sorted best to worst. Red dashed line = 1x breakeven (bars below it cost more than they drive).{' '}
              <span className="text-warning">Gold</span> = most efficient plan.
            </p>
            <ChartCard filename="compare-roi" data={roiData}>
              <ResponsiveContainer width="100%" height={CHART_H}>
                <BarChart data={roiData} layout="vertical" margin={HBAR_MARGIN} barCategoryGap="30%" barSize={32}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                  <XAxis type="number" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} tickFormatter={(v) => `${v}x`} axisLine={false} tickLine={false} />
                  <YAxis type="category" dataKey="name" tick={<CategoryTick axisWidth={yLabelWidth} />} width={yLabelWidth} axisLine={false} tickLine={false} />
                  <ReferenceLine
                    x={1}
                    stroke="var(--critical)"
                    strokeDasharray="4 2"
                    label={{ value: '1x', fill: 'var(--critical)', fontSize: 11, position: 'insideTopRight' }}
                  />
                  <Tooltip {...tooltipProps} formatter={numericTooltip((v) => [`${v.toFixed(2)}x`, 'ROI'])} />
                  <Bar dataKey="roi" radius={[0, 3, 3, 0]}>
                    {roiData.map((d) => (
                      <Cell
                        key={d.id}
                        fill={d.roi < 1 ? 'var(--critical)' : d.id === result.best_roi_scenario_id ? WIN_COLOR : 'var(--good)'}
                        fillOpacity={0.85}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          {/* 6. Performance Scorecard — grouped bar showing normalized scores per dimension */}
          <div>
            <p className="text-xs font-semibold text-text-secondary">Performance Scorecard</p>
            <p className="mb-2 text-xs text-text-muted">
              Each scenario scored 0–100 per dimension — 100 = best among compared plans, 0 = worst.
              Taller bar = stronger on that dimension. A scenario that leads across all four wins holistically.
            </p>
            <ChartCard filename="compare-scorecard" data={scorecard}>
              <ResponsiveContainer width="100%" height={CHART_H}>
                <BarChart data={scorecard} margin={{ top: 8, right: 16, bottom: 24, left: 4 }} barCategoryGap="25%" barGap={4}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" vertical={false} />
                  <XAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }} dataKey="name" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} interval={0} />
                  <YAxis axisLine={{ stroke: 'var(--axis)' }} tickLine={{ stroke: 'var(--axis)' }} domain={[0, 100]} tick={{ fill: 'var(--text-muted)', fontSize: 11 }} tickCount={5} tickFormatter={(v) => `${v}`} />
                  <Tooltip
                    {...tooltipProps}
                    formatter={numericTooltip((v, name) => [`${v} / 100`, name])}
                  />
                  <Legend
                    wrapperStyle={{ fontSize: 11, paddingTop: 4 }}
                    formatter={(name) => <span style={{ color: 'var(--text-secondary)' }}>{name}</span>}
                  />
                  <Bar dataKey="Total KPI" fill="var(--ch-1)" radius={[2, 2, 0, 0]} maxBarSize={36} />
                  <Bar dataKey="ROI" fill="var(--ch-2)" radius={[2, 2, 0, 0]} maxBarSize={36} />
                  <Bar dataKey="Cost Eff." fill="var(--ch-3)" radius={[2, 2, 0, 0]} maxBarSize={36} />
                  <Bar dataKey="Media Share" fill="var(--ch-4)" radius={[2, 2, 0, 0]} maxBarSize={36} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

        </div>

        {/* ── Summary table ── */}
        <div>
          <p className="mb-2 text-xs font-semibold text-text-secondary">Full Comparison</p>
          <Table<RankedRow>
            columns={TABLE_COLUMNS}
            rows={rows}
            rowKey={(r) => r.scenario_id}
            defaultSort={{ key: 'rank', dir: 'asc' }}
            exportFilename="scenario-comparison"
            dense
          />
        </div>

      </div>
    </Card>
  )
}
