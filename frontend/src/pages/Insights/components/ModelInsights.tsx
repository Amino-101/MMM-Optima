import { useState, useMemo } from 'react'
import {
  AreaChart, Area, BarChart, Bar, LineChart, Line,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell, ReferenceLine, ReferenceDot,
} from 'recharts'
import { useQuery } from '@tanstack/react-query'
import { TrendingDown, TrendingUp, Search, ArrowDown, ArrowUp, Lightbulb, FlaskConical, CheckCircle2, AlertTriangle, XCircle } from 'lucide-react'
import { runsApi } from '@/lib/api'
import { ChartPanel } from '@/components/charts/ChartPanel'
import { Table, type TableColumn } from '@/components/ui/Table'
import { PageLoader } from '@/components/ui/Spinner'
import { CH_COLORS } from '@/pages/Runs/constants'
import { fmtNum, fmtChartDate, fmtSpend, metricColor } from '@/pages/Runs/utils'
import type { ChannelROI, DecompositionRow, ChannelResponseCurve, FitMetrics, BaselineStats, McmcDiagnostics } from '@/pages/Runs/types'
import { CategoryTick } from '@/components/charts/CategoryTick'
import { numericTooltip } from '@/components/charts/tooltipFormatter'

// ── Insight bullet generation ────────────────────────────────────────────────

interface InsightBullet {
  icon: 'ok' | 'warn' | 'info'
  text: string
}

function generateInsights(
  channels: ChannelROI[],
  responseCurves: ChannelResponseCurve[],
  fitMetrics: FitMetrics | undefined,
  baseline: BaselineStats | undefined,
): InsightBullet[] {
  if (channels.length === 0) return []
  const bullets: InsightBullet[] = []
  const totalSpend = channels.reduce((s, c) => s + c.total_spend, 0)
  const sorted = [...channels].sort((a, b) => b.roi_mean - a.roi_mean)
  const bestRoi = sorted[0]

  // Best ROI channel
  const bestCurve = responseCurves.find((c) => c.channel_id === bestRoi?.channel_id)
  if (bestRoi) {
    const satNote = bestCurve && bestCurve.saturation_pct < 50
      ? ` It's only ${bestCurve.saturation_pct.toFixed(0)}% saturated — there's room to invest more before hitting diminishing returns.`
      : bestCurve && bestCurve.saturation_pct >= 75
      ? ` However, it's ${bestCurve.saturation_pct.toFixed(0)}% saturated — incremental gains from more spend will diminish quickly.`
      : ''
    bullets.push({
      icon: 'ok',
      text: `${bestRoi.channel_name} delivers the highest ROI at ${bestRoi.roi_mean.toFixed(2)}x — ${bestRoi.contribution_pct.toFixed(1)}% of total KPI from ${((bestRoi.total_spend / totalSpend) * 100).toFixed(1)}% of spend.${satNote}`,
    })
  }

  // Spend/contribution efficiency gap — underinvested channel
  const gapChannels = channels
    .map((c) => ({ c, gap: c.contribution_pct - (totalSpend > 0 ? (c.total_spend / totalSpend) * 100 : 0) }))
    .sort((a, b) => b.gap - a.gap)
  const underinvested = gapChannels[0]
  if (underinvested && underinvested.gap > 5) {
    bullets.push({
      icon: 'info',
      text: `${underinvested.c.channel_name} punches above its weight: it accounts for ${underinvested.c.contribution_pct.toFixed(1)}% of KPI contribution but only ${((underinvested.c.total_spend / totalSpend) * 100).toFixed(1)}% of spend (+${underinvested.gap.toFixed(1)} pp gap). Shifting budget here could improve overall efficiency.`,
    })
  }

  // Overinvested / highly saturated channel
  const saturatedCurve = [...responseCurves].sort((a, b) => b.saturation_pct - a.saturation_pct)[0]
  if (saturatedCurve && saturatedCurve.saturation_pct >= 75) {
    bullets.push({
      icon: 'warn',
      text: `${saturatedCurve.channel_name} is ${saturatedCurve.saturation_pct.toFixed(0)}% saturated at current spend (${fmtSpend(saturatedCurve.current_spend_mean)}/week). You're well into diminishing returns — consider reallocating some of this budget to less-saturated channels.`,
    })
  }

  // Model fit quality
  if (fitMetrics) {
    if (fitMetrics.r_squared >= 0.85) {
      bullets.push({ icon: 'ok', text: `Model fit is strong (R² ${(fitMetrics.r_squared * 100).toFixed(1)}%, MAPE ${fitMetrics.mape.toFixed(1)}%) — the model explains most variance in the KPI, giving high confidence in the channel attributions.` })
    } else if (fitMetrics.r_squared < 0.70) {
      bullets.push({ icon: 'warn', text: `Model fit is below acceptable threshold (R² ${(fitMetrics.r_squared * 100).toFixed(1)}%). Consider adding more control variables (seasonality, promotions, competitor activity) or extending the dataset date range before acting on these recommendations.` })
    }
  }

  // Baseline contribution
  if (baseline) {
    const mediaPct = 100 - baseline.contribution_pct
    if (mediaPct > 60) {
      bullets.push({ icon: 'info', text: `Media drives ${mediaPct.toFixed(0)}% of total KPI — a highly media-dependent business. Ensure baseline factors (price, distribution, brand) are captured as controls to avoid attribution being absorbed into media coefficients.` })
    } else if (mediaPct < 20) {
      bullets.push({ icon: 'info', text: `Only ${mediaPct.toFixed(0)}% of KPI is attributed to media. Baseline (organic + price + seasonality) dominates. This is common in established brands but suggests the model may benefit from additional media channels or longer attribution windows.` })
    }
  }

  return bullets
}

// ── Diagnostics panel ────────────────────────────────────────────────────────

function DiagnosticsPanel({ diag }: { diag: McmcDiagnostics | null | undefined }) {
  if (!diag) return null
  const isApprox = diag.inference_method === 'map_laplace'
  if (isApprox) {
    return (
      <div className="rounded-md border border-line bg-surface-1 p-5">
        <div className="flex items-center gap-2 mb-2">
          <FlaskConical className="h-4 w-4 text-warning shrink-0" />
          <h3 className="text-sm font-semibold text-text">Model Fit Method</h3>
        </div>
        <div className="rounded border border-warning/30 bg-[var(--warning-soft)] px-4 py-3">
          <p className="text-xs font-medium text-warning">Approximate fit — MCMC diagnostics not available</p>
          <p className="mt-1 text-xs text-text-muted leading-relaxed">
            This run used MAP + Laplace approximation rather than full Bayesian HMC sampling.
            Rhat, ESS, and convergence diagnostics only apply to MCMC chains and are not reported here.
            The fit metrics (R², MAPE) are valid; the credible intervals are approximate.
            To get real posterior uncertainty, retrain with the Meridian HMC backend.
          </p>
        </div>
      </div>
    )
  }

  const rhatOk = diag.rhat_max != null && diag.rhat_max < 1.01
  const essOk = diag.ess_bulk_min != null && diag.ess_bulk_min >= 400
  const divOk = diag.n_divergences != null && diag.n_divergences === 0

  function DiagRow({ label, value, ok, note }: { label: string; value: string; ok: boolean | null; note?: string }) {
    const Icon = ok === null ? null : ok ? CheckCircle2 : XCircle
    const color = ok === null ? 'text-text-muted' : ok ? 'text-good' : 'text-critical'
    return (
      <div className="flex items-center justify-between py-1.5 border-b border-surface-3 last:border-0">
        <span className="text-xs text-text-muted">{label}</span>
        <div className="flex items-center gap-1.5">
          {Icon && <Icon className={`h-3 w-3 shrink-0 ${color}`} />}
          <span className={`font-mono text-[11px] ${color}`}>{value}</span>
          {note && <span className="text-xs text-text-muted">({note})</span>}
        </div>
      </div>
    )
  }

  return (
    <div className="rounded-md border border-line bg-surface-1 p-5">
      <div className="flex items-center gap-2 mb-3">
        <FlaskConical className="h-4 w-4 text-accent shrink-0" />
        <h3 className="text-sm font-semibold text-text">MCMC Convergence Diagnostics</h3>
        <span className="ml-auto rounded bg-accent/10 px-2 py-0.5 font-mono text-[11px] text-accent">
          {diag.n_chains ?? '—'} chains × {diag.n_samples?.toLocaleString() ?? '—'} samples
        </span>
      </div>
      <div>
        <DiagRow label="Rhat max" value={diag.rhat_max?.toFixed(3) ?? '—'} ok={rhatOk} note="target <1.01" />
        <DiagRow label="Rhat mean" value={diag.rhat_mean?.toFixed(3) ?? '—'} ok={rhatOk} />
        <DiagRow label="Bulk ESS min" value={diag.ess_bulk_min?.toFixed(0) ?? '—'} ok={essOk} note="target >400" />
        <DiagRow label="Tail ESS min" value={diag.ess_tail_min?.toFixed(0) ?? '—'} ok={essOk} />
        <DiagRow label="Divergences" value={diag.n_divergences?.toString() ?? '—'} ok={divOk} note="target 0" />
      </div>
      {diag.converged === false && (
        <div className="mt-3 flex items-start gap-2 rounded border border-critical/30 bg-[var(--critical-soft)] px-3 py-2">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-critical" />
          <p className="text-xs text-critical">Model has not converged. Increase num_samples or num_warmup and retrain before using these results for budget decisions.</p>
        </div>
      )}
    </div>
  )
}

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

function findHalfSaturationPoint(
  points: { spend: number; response: number }[]
): { spend: number; response: number } | null {
  if (points.length === 0) return null
  const maxResponse = Math.max(...points.map((p) => p.response))
  if (maxResponse <= 0) return null
  const target = maxResponse / 2
  for (let i = 1; i < points.length; i++) {
    const prev = points[i - 1]; const curr = points[i]
    if (prev.response <= target && curr.response >= target) {
      const dResponse = curr.response - prev.response
      const t = dResponse !== 0 ? (target - prev.response) / dResponse : 0
      return { spend: prev.spend + t * (curr.spend - prev.spend), response: target }
    }
  }
  return null
}

function StatTile({ label, value, sub, subColor }: { label: string; value: string; sub?: string; subColor?: string }) {
  return (
    <div className="rounded-md border border-line bg-surface-1 px-5 py-4">
      <p className="text-[11px] font-mono font-medium uppercase tracking-wide text-text-muted">{label}</p>
      <p className="mt-1.5 font-mono text-xl font-medium text-text">{value}</p>
      {sub && <p className={`mt-0.5 text-xs ${subColor ?? 'text-text-muted'}`}>{sub}</p>}
    </div>
  )
}

export function ModelInsights({ runId }: { runId: string }) {
  const [selectedCurveIdx, setSelectedCurveIdx] = useState(0)
  const [tableSearch, setTableSearch] = useState('')
  const [satSortDir, setSatSortDir] = useState<'asc' | 'desc'>('desc')

  const { data: roiData, isLoading: roiLoading } = useQuery({
    queryKey: ['roi-summary', runId],
    queryFn: () => runsApi.roiSummary(runId).then((r) => r.data),
    enabled: !!runId,
  })
  const { data: contribData, isLoading: contribLoading } = useQuery({
    queryKey: ['contributions', runId],
    queryFn: () => runsApi.contributions(runId).then((r) => r.data),
    enabled: !!runId,
  })
  const { data: curvesData, isLoading: curvesLoading } = useQuery({
    queryKey: ['response-curves', runId],
    queryFn: () => runsApi.responseCurves(runId).then((r) => r.data),
    enabled: !!runId,
  })
  const { data: runData } = useQuery({
    queryKey: ['run', runId],
    queryFn: () => runsApi.get(runId).then((r) => r.data),
    enabled: !!runId,
  })

  const channels: ChannelROI[] = roiData?.channel_roi ?? []
  const baseline: BaselineStats | undefined = roiData?.baseline
  const fitMetrics: FitMetrics | undefined = roiData?.fit_metrics
  const diagnostics: McmcDiagnostics | undefined = runData?.diagnostics
  const decomposition: DecompositionRow[] =
    contribData?.decomposition ?? (Array.isArray(contribData) ? contribData : [])
  const responseCurves: ChannelResponseCurve[] =
    curvesData?.response_curves ?? curvesData ?? []

  const totalSpend = useMemo(() => channels.reduce((s, c) => s + c.total_spend, 0), [channels])
  const sortedByRoi = useMemo(() => [...channels].sort((a, b) => b.roi_mean - a.roi_mean), [channels])
  const bestRoiChannel = sortedByRoi[0]
  const mediaContribPct = baseline
    ? (channels.reduce((s, c) => s + c.total_contribution, 0) /
        (channels.reduce((s, c) => s + c.total_contribution, 0) + baseline.mean)) * 100
    : 0

  const roiBarData = useMemo(() =>
    sortedByRoi.map((c, i) => ({
      name: c.channel_name.length > 22 ? c.channel_name.slice(0, 22) + '…' : c.channel_name,
      fullName: c.channel_name,
      roi: c.roi_mean,
      p5: c.roi_p5,
      p95: c.roi_p95,
      color: CH_COLORS[i % CH_COLORS.length],
    })),
    [sortedByRoi]
  )

  const spendContribData = useMemo(() =>
    channels.map((c, i) => ({
      name: c.channel_name.length > 22 ? c.channel_name.slice(0, 22) + '…' : c.channel_name,
      fullName: c.channel_name,
      spend_pct: totalSpend > 0 ? (c.total_spend / totalSpend) * 100 : 0,
      contrib_pct: c.contribution_pct,
      color: CH_COLORS[i % CH_COLORS.length],
    })),
    [channels, totalSpend]
  )

  const channelKeys = decomposition.length > 0 ? Object.keys(decomposition[0]?.channels ?? {}) : []
  const stackedData = useMemo(() =>
    decomposition.map((row) => ({ date: row.date, Baseline: row.baseline + row.trend, ...row.channels })),
    [decomposition]
  )
  const tickInterval = decomposition.length > 0 ? Math.max(0, Math.floor(decomposition.length / 6) - 1) : 0

  const saturationItems = useMemo(() =>
    [...responseCurves]
      .sort((a, b) => satSortDir === 'desc'
        ? b.saturation_pct - a.saturation_pct
        : a.saturation_pct - b.saturation_pct)
      .map((c) => ({ ...c, originalIdx: responseCurves.indexOf(c) })),
    [responseCurves, satSortDir]
  )

  const filteredChannels = useMemo(() =>
    tableSearch.trim()
      ? channels.filter((c) => c.channel_name.toLowerCase().includes(tableSearch.toLowerCase()))
      : channels,
    [channels, tableSearch]
  )

  const selectedCurve: ChannelResponseCurve | undefined = responseCurves[selectedCurveIdx]
  const halfSat = selectedCurve ? findHalfSaturationPoint(selectedCurve.points) : null

  const insights = useMemo(
    () => generateInsights(channels, responseCurves, fitMetrics, baseline),
    [channels, responseCurves, fitMetrics, baseline]
  )

  const channelColumns: TableColumn<ChannelROI>[] = [
    {
      key: 'channel_name',
      header: 'Channel',
      sortable: true,
      sortValue: (r) => r.channel_name,
      exportValue: (r) => r.channel_name,
      render: (r) => (
        <div className="flex items-center gap-2">
          <div className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: CH_COLORS[channels.indexOf(r) % CH_COLORS.length] }} />
          <span className="text-text">{r.channel_name}</span>
        </div>
      ),
    },
    {
      key: 'roi_mean',
      header: 'ROI',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.roi_mean,
      exportValue: (r) => r.roi_mean,
      render: (r) => <span data-numeric className="font-mono text-text">{r.roi_mean.toFixed(2)}x</span>,
    },
    {
      key: 'roi_range',
      header: '90% CI',
      align: 'right',
      sortValue: (r) => r.roi_p5,
      exportValue: (r) => `${r.roi_p5.toFixed(2)} – ${r.roi_p95.toFixed(2)}`,
      render: (r) => <span data-numeric className="font-mono text-text-muted">{r.roi_p5.toFixed(2)} – {r.roi_p95.toFixed(2)}</span>,
    },
    {
      key: 'mroi',
      header: 'Marginal ROI',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.mroi,
      exportValue: (r) => r.mroi,
      render: (r) => <span data-numeric className="font-mono text-text-secondary">{r.mroi.toFixed(2)}x</span>,
    },
    {
      key: 'total_spend',
      header: 'Total Spend',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.total_spend,
      exportValue: (r) => r.total_spend,
      render: (r) => <span data-numeric className="font-mono text-text-secondary">{fmtSpend(r.total_spend)}</span>,
    },
    {
      key: 'contribution_pct',
      header: 'Contribution',
      align: 'right',
      sortable: true,
      sortValue: (r) => r.contribution_pct,
      exportValue: (r) => `${r.contribution_pct.toFixed(1)}%`,
      render: (r) => <span data-numeric className="font-mono text-text-secondary">{r.contribution_pct.toFixed(1)}%</span>,
    },
  ]

  if (roiLoading || contribLoading || curvesLoading) return <PageLoader />
  if (channels.length === 0) return (
    <div className="rounded-md border border-dashed border-line py-20 text-center">
      <p className="text-sm text-text-muted">No results data available for this run.</p>
    </div>
  )

  return (
    <div className="space-y-6">

      {/* ── Stat tiles ─────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <StatTile
          label="Best ROI Channel"
          value={bestRoiChannel ? `${bestRoiChannel.roi_mean.toFixed(2)}x` : '—'}
          sub={bestRoiChannel?.channel_name}
          subColor="text-text-secondary"
        />
        <StatTile
          label="Media Contribution"
          value={baseline ? `${mediaContribPct.toFixed(0)}%` : '—'}
          sub="of total KPI driven by paid media"
        />
        <StatTile
          label="Model Fit (R²)"
          value={fitMetrics?.r_squared != null ? `${(fitMetrics.r_squared * 100).toFixed(1)}%` : '—'}
          sub={fitMetrics?.r_squared != null
            ? (fitMetrics.r_squared >= 0.80 ? 'Good fit' : fitMetrics.r_squared >= 0.70 ? 'Acceptable' : 'Poor fit')
            : undefined}
          subColor={fitMetrics?.r_squared != null ? metricColor('r2', fitMetrics.r_squared) : undefined}
        />
        <StatTile
          label="Active Channels"
          value={String(channels.length)}
          sub={fitMetrics?.mape != null ? `MAPE ${fitMetrics.mape.toFixed(1)}%` : 'trained channels'}
          subColor={fitMetrics?.mape != null ? metricColor('mape', fitMetrics.mape) : undefined}
        />
      </div>

      {/* ── Key Insights ───────────────────────────────────────────────────── */}
      {insights.length > 0 && (
        <div className="rounded-md border border-line bg-surface-1 p-5">
          <div className="mb-3 flex items-center gap-2">
            <Lightbulb className="h-4 w-4 text-warning shrink-0" />
            <h3 className="text-sm font-semibold text-text">Key Insights</h3>
            <span className="ml-auto text-xs text-text-muted">Auto-generated from model results</span>
          </div>
          <div className="space-y-3">
            {insights.map((b, i) => (
              <div key={i} className="flex gap-3">
                {b.icon === 'ok' && <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-good" />}
                {b.icon === 'warn' && <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />}
                {b.icon === 'info' && <Lightbulb className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" />}
                <p className="text-[12px] leading-relaxed text-text-secondary">{b.text}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── MCMC Diagnostics ───────────────────────────────────────────────── */}
      <DiagnosticsPanel diag={diagnostics} />

      {/* ── ROI by Channel ─────────────────────────────────────────────────── */}
      <ChartPanel
        title="ROI by Channel"
        subtitle="Revenue generated per $1 of media spend — with 90% Bayesian credible interval in tooltip"
        filename="insights-roi-by-channel"
        items={roiBarData}
        filterKey={(item) => item.fullName}
        pageSize={8}
        exportData={sortedByRoi.map((c) => ({
          channel: c.channel_name,
          roi_mean: c.roi_mean,
          roi_p5: c.roi_p5,
          roi_p95: c.roi_p95,
          mroi: c.mroi,
          total_spend: c.total_spend,
          total_contribution: c.total_contribution,
        }))}
      >
        {(pageItems) => (
          <ResponsiveContainer width="100%" height={Math.max(pageItems.length * 36 + 8, 80)}>
            <BarChart data={pageItems} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
              <XAxis type="number" tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => `${v}x`} axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="name" width={140} tick={<CategoryTick axisWidth={140} />} axisLine={false} tickLine={false} />
              <Tooltip
                contentStyle={TS}
                itemStyle={ITEM_STYLE}
                labelStyle={LABEL_STYLE}
                cursor={{ fill: 'var(--surface-2)' }}
                wrapperStyle={{ outline: 'none' }}
                formatter={numericTooltip((val, _name, props) => {
                  const row = (props.payload ?? {}) as { p5?: number; p95?: number }
                  return [`${val.toFixed(2)}x  (90% CI: ${row.p5?.toFixed(2)} – ${row.p95?.toFixed(2)})`, 'ROI']
                })}
              />
              <Bar dataKey="roi" radius={[0, 4, 4, 0]}>
                {pageItems.map((_, i) => <Cell key={i} fill={pageItems[i].color} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </ChartPanel>

      {/* ── Spend vs Contribution ───────────────────────────────────────────── */}
      <ChartPanel
        title="Spend Share vs Contribution Share"
        subtitle="Channels where contribution % > spend % are delivering outsized returns — candidates for increased budget"
        filename="insights-spend-vs-contribution"
        items={spendContribData}
        filterKey={(item) => item.fullName}
        pageSize={8}
        exportData={channels.map((c) => ({
          channel: c.channel_name,
          spend_share_pct: totalSpend > 0 ? ((c.total_spend / totalSpend) * 100).toFixed(1) : '0',
          contribution_share_pct: c.contribution_pct.toFixed(1),
        }))}
      >
        {(pageItems) => (
          <ResponsiveContainer width="100%" height={Math.max(pageItems.length * 44 + 8, 80)}>
            <BarChart data={pageItems} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
              <XAxis type="number" tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => `${v.toFixed(0)}%`} axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="name" width={140} tick={<CategoryTick axisWidth={140} />} axisLine={false} tickLine={false} />
              <Tooltip
                contentStyle={TS}
                itemStyle={ITEM_STYLE}
                labelStyle={LABEL_STYLE}
                cursor={{ fill: 'var(--surface-2)' }}
                wrapperStyle={{ outline: 'none' }}
                formatter={numericTooltip((v, name) => [`${v.toFixed(1)}%`, name === 'spend_pct' ? 'Spend Share' : 'Contribution Share'])}
              />
              <Bar dataKey="spend_pct" name="Spend Share" fill="var(--line-strong)" radius={[0, 2, 2, 0]} barSize={10} />
              <Bar dataKey="contrib_pct" name="Contribution Share" radius={[0, 4, 4, 0]} barSize={10}>
                {pageItems.map((entry, i) => <Cell key={i} fill={entry.color} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </ChartPanel>

      {/* ── KPI Decomposition ──────────────────────────────────────────────── */}
      {stackedData.length > 0 && channelKeys.length > 0 && (
        <div className={SECTION}>
          <div className="mb-4">
            <h3 className="text-sm font-semibold text-text">KPI Decomposition Over Time</h3>
            <p className="mt-0.5 text-xs text-text-muted">Baseline + channel contributions stacked — reveals seasonality, trend, and media impact period by period</p>
          </div>
          <ResponsiveContainer width="100%" height={240}>
            <AreaChart data={stackedData} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="date" tickFormatter={fmtChartDate} tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                interval={tickInterval} axisLine={false} tickLine={false} />
              <YAxis tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => fmtNum(v)}
                axisLine={false} tickLine={false} width={52} />
              <Tooltip
                contentStyle={TS}
                itemStyle={ITEM_STYLE}
                labelStyle={LABEL_STYLE}
                wrapperStyle={{ outline: 'none' }}
                cursor={{ fill: 'var(--surface-2)' }}
                formatter={numericTooltip((v, name) => [fmtNum(v), name])}
              />
              <Area type="monotone" dataKey="Baseline" stackId="s" stroke="var(--text-muted)" fill="var(--line-strong)" fillOpacity={0.8} />
              {channelKeys.map((key, i) => (
                <Area key={key} type="monotone" dataKey={key} stackId="s"
                  stroke={CH_COLORS[i % CH_COLORS.length]}
                  fill={CH_COLORS[i % CH_COLORS.length]}
                  fillOpacity={0.75}
                />
              ))}
            </AreaChart>
          </ResponsiveContainer>
          <div className="mt-3 flex flex-wrap gap-3">
            <div className="flex items-center gap-1.5">
              <div className="h-2 w-3 rounded-sm bg-line-strong" />
              <span className="text-xs text-text-muted">Baseline</span>
            </div>
            {channelKeys.map((key, i) => (
              <div key={key} className="flex items-center gap-1.5">
                <div className="h-2 w-3 rounded-sm" style={{ background: CH_COLORS[i % CH_COLORS.length] }} />
                <span className="text-xs text-text-muted">{key}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Channel Saturation ─────────────────────────────────────────────── */}
      {saturationItems.length > 0 && (
        <ChartPanel
          title="Channel Saturation"
          subtitle="% of each channel's response curve captured at current spend — high = diminishing returns territory"
          filename="insights-channel-saturation"
          items={saturationItems}
          filterKey={(c) => c.channel_name}
          pageSize={10}
          resetKey={satSortDir}
          headerActions={
            <button
              type="button"
              onClick={() => setSatSortDir((d) => d === 'desc' ? 'asc' : 'desc')}
              className="flex items-center gap-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:text-text-secondary"
              title="Toggle sort direction"
            >
              Saturation
              {satSortDir === 'desc' ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />}
            </button>
          }
          exportData={responseCurves.map((c) => ({
            channel: c.channel_name,
            saturation_pct: c.saturation_pct,
            current_spend_mean: c.current_spend_mean,
            current_response: c.current_response,
          }))}
        >
          {(pageItems) => (
            <div className="space-y-3">
              {pageItems.map((curve) => {
                const pct = curve.saturation_pct
                const satColor = pct >= 80 ? 'var(--critical)' : pct >= 60 ? 'var(--warning)' : 'var(--good)'
                const SatIcon = pct >= 80 ? TrendingDown : TrendingUp
                return (
                  <div key={curve.channel_id} className="flex items-center gap-3">
                    <div className="h-2 w-2 shrink-0 rounded-full" style={{ background: CH_COLORS[curve.originalIdx % CH_COLORS.length] }} />
                    <span className="w-36 shrink-0 truncate text-xs text-text-secondary">{curve.channel_name}</span>
                    <div className="flex-1 overflow-hidden rounded-full bg-surface-2" style={{ height: 4 }}>
                      <div className="h-full rounded-full" style={{ width: `${Math.min(pct, 100)}%`, background: satColor }} />
                    </div>
                    <span data-numeric className="w-24 shrink-0 text-right text-xs text-text-muted">{fmtSpend(curve.current_spend_mean)}/wk</span>
                    <div className="flex w-14 items-center justify-end gap-1">
                      <SatIcon className="h-3 w-3 shrink-0" style={{ color: satColor }} />
                      <span data-numeric className="font-mono text-[11px]" style={{ color: satColor }}>{pct.toFixed(0)}%</span>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </ChartPanel>
      )}

      {/* ── Response Curve Viewer ─────────────────────────────────────────── */}
      {responseCurves.length > 0 && (
        <div className={SECTION}>
          <div className="mb-3 flex items-start justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-text">Response Curve</h3>
              <p className="mt-0.5 text-xs text-text-muted">Incremental spend → incremental KPI — dashed line marks current weekly spend</p>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-1">
              {responseCurves.map((c, i) => (
                <button
                  key={c.channel_id}
                  type="button"
                  onClick={() => setSelectedCurveIdx(i)}
                  className={`rounded px-2 py-0.5 text-xs transition-colors duration-[180ms] ease-instrument ${
                    selectedCurveIdx === i
                      ? 'bg-accent/20 text-accent ring-1 ring-accent/30'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  title={c.channel_name}
                >
                  {c.channel_name.length > 14 ? c.channel_name.slice(0, 14) + '…' : c.channel_name}
                </button>
              ))}
            </div>
          </div>
          {selectedCurve && (
            <>
              <div className="mb-3 flex items-center gap-4 text-xs">
                <span className="text-text-muted">Current: <span data-numeric className="font-mono text-text-secondary">{fmtSpend(selectedCurve.current_spend_mean)}/wk</span></span>
                <span className="text-text-muted">Saturation:{' '}
                  <span className={`font-mono ${selectedCurve.saturation_pct >= 80 ? 'text-critical' : selectedCurve.saturation_pct >= 60 ? 'text-warning' : 'text-good'}`}>
                    {selectedCurve.saturation_pct.toFixed(0)}%
                  </span>
                </span>
                <span className="text-text-muted">Response at current: <span data-numeric className="font-mono text-text-secondary">{fmtNum(selectedCurve.current_response)}</span></span>
              </div>
              <ResponsiveContainer width="100%" height={220}>
                <LineChart data={selectedCurve.points} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" vertical={false} />
                  <XAxis dataKey="spend" tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => fmtSpend(v)} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => fmtNum(v)} axisLine={false} tickLine={false} width={48} />
                  <Tooltip
                    contentStyle={TS}
                    itemStyle={ITEM_STYLE}
                    labelStyle={LABEL_STYLE}
                    wrapperStyle={{ outline: 'none' }}
                    cursor={{ fill: 'var(--surface-2)' }}
                    labelFormatter={(v) => `Spend: ${fmtSpend(Number(v))}`}
                    formatter={numericTooltip((v, name) => [name === 'response' ? fmtNum(v) : v.toFixed(4), name === 'response' ? 'KPI' : 'Marginal ROI'])}
                  />
                  {/* Current spend vertical marker */}
                  <ReferenceLine
                    x={selectedCurve.current_spend_mean}
                    stroke="var(--accent)"
                    strokeDasharray="4 2"
                    label={{ value: 'Current', fontSize: 11, fill: 'var(--accent)', position: 'insideTopRight' }}
                  />
                  {/* Current spend dot on the curve */}
                  <ReferenceDot
                    x={selectedCurve.current_spend_mean}
                    y={selectedCurve.current_response}
                    r={5}
                    fill="var(--accent)"
                    stroke="var(--surface-1)"
                    strokeWidth={2}
                  />
                  {/* Half-saturation point */}
                  {halfSat && (
                    <ReferenceDot
                      x={halfSat.spend}
                      y={halfSat.response}
                      r={5}
                      fill="var(--signal)"
                      stroke="var(--surface-1)"
                      strokeWidth={2}
                      label={{ value: 'EC₅₀', fontSize: 11, fill: 'var(--signal)', position: 'insideTopRight' }}
                    />
                  )}
                  <Line type="monotone" dataKey="response" stroke={CH_COLORS[selectedCurveIdx % CH_COLORS.length]} strokeWidth={2} dot={false} name="response" />
                </LineChart>
              </ResponsiveContainer>
            </>
          )}
        </div>
      )}

      {/* ── Channel Performance Table ──────────────────────────────────────── */}
      {channels.length > 0 && (
        <div className={SECTION}>
          <div className="mb-4 flex items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-text">Channel Performance</h3>
              <p className="mt-0.5 text-xs text-text-muted">Full channel breakdown — right-click to export as CSV or Excel</p>
            </div>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-text-muted" />
              <input data-filter
                type="text"
                placeholder="Filter channels…"
                value={tableSearch}
                onChange={(e) => setTableSearch(e.target.value)}
                className="w-36 rounded border border-control-border bg-surface-sunken py-1 pl-6 pr-2 text-xs text-text placeholder:text-text-muted"
              />
            </div>
          </div>
          <Table
            columns={channelColumns}
            rows={filteredChannels}
            rowKey={(r) => r.channel_id}
            defaultSort={{ key: 'roi_mean', dir: 'desc' }}
            exportFilename="insights-channel-performance"
            pageSize={10}
            resetKey={tableSearch}
            dense
          />
        </div>
      )}

    </div>
  )
}
