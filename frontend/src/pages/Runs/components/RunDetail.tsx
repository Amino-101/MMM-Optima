import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ComposedChart, Line, BarChart, Bar, AreaChart, Area, LineChart,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell,
  ReferenceLine, ReferenceDot,
} from 'recharts'
import {
  Trash2, BarChart2, LayoutList, CheckCircle, XCircle,
  AlertTriangle, TrendingUp, TrendingDown, RotateCcw, Cpu, ArrowUp, ArrowDown, Download,
  AlertCircle, X,
} from 'lucide-react'
import { runsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { cn, formatDate } from '@/lib/utils'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Badge, StatusBadge } from '@/components/ui/Badge'
import { ChartCard } from '@/components/charts/ChartCard'
import { ChartPanel } from '@/components/charts/ChartPanel'
import { Table, type TableColumn } from '@/components/ui/Table'
import { PROFILES, CH_COLORS } from '../constants'
import { fmtNum, fmtChartDate, fmtSpend, metricColor } from '../utils'
import { DarkTooltip } from './DarkTooltip'
import { ChannelBarTooltip } from './ChannelBarTooltip'
import { CurveTooltip } from './CurveTooltip'
import { StackedTooltip } from './StackedTooltip'
import type {
  Run, ChannelROI, BaselineStats, FitMetrics, McmcDiagnostics, DecompositionRow, ChannelResponseCurve,
} from '../types'
import { CategoryTick, categoryAxisWidth } from '@/components/charts/CategoryTick'

// Spend/response at which the curve first reaches 50% of its max modeled
// response (the Hill function's half-saturation / EC₅₀ point), found by
// linear interpolation between the two sampled points straddling that crossing.
function findHalfSaturationPoint(
  points: { spend: number; response: number }[]
): { spend: number; response: number } | null {
  if (points.length === 0) return null
  const maxResponse = Math.max(...points.map((p) => p.response))
  if (maxResponse <= 0) return null
  const target = maxResponse / 2
  for (let i = 1; i < points.length; i++) {
    const prev = points[i - 1]
    const curr = points[i]
    if (prev.response <= target && curr.response >= target) {
      const dResponse = curr.response - prev.response
      const t = dResponse !== 0 ? (target - prev.response) / dResponse : 0
      return { spend: prev.spend + t * (curr.spend - prev.spend), response: target }
    }
  }
  return null
}

export function RunDetail({ run, projectId, onDelete, onNavigate, onForecast }: {
  run: Run; projectId: string; onDelete: () => void; onNavigate: () => void; onForecast: () => void
}) {
  const qc = useQueryClient()
  const [channelView, setChannelView] = useState<'chart' | 'table'>('chart')
  const [channelMetric, setChannelMetric] = useState<'contribution' | 'roi'>('contribution')
  const [showResidual, setShowResidual] = useState(false)
  const [selectedCurveIdx, setSelectedCurveIdx] = useState(0)
  const [satSearch, setSatSearch] = useState('')
  const [satPage, setSatPage] = useState(0)
  const [satSortDir, setSatSortDir] = useState<'asc' | 'desc'>('desc')
  const [curveSearch, setCurveSearch] = useState('')
  const [showRetrain, setShowRetrain] = useState(false)
  const [showDeleteRun, setShowDeleteRun] = useState(false)
  const [retrainError, setRetrainError] = useState('')
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState('')

  async function handleDownloadModel() {
    setDownloading(true)
    setDownloadError('')
    try {
      const token = localStorage.getItem('token')
      const res = await fetch(`/api/v1/runs/${run.id}/download`, {
        headers: { Authorization: `Bearer ${token ?? ''}` },
        // Belt and braces with the server's Cache-Control: the file behind this
        // URL changes when a run is retrained, and a cached copy is
        // indistinguishable from the retrain having silently failed.
        cache: 'no-store',
      })
      if (!res.ok) {
        // This used to be a bare `return`, which is why a failed download looked
        // like a button that spun briefly and did nothing. The endpoint explains
        // itself (no saved file, save failed and why, file removed from disk) —
        // that message is the whole point.
        let detail = `Download failed (${res.status}).`
        try {
          const body = await res.json()
          if (typeof body?.detail === 'string') detail = body.detail
        } catch {
          /* not JSON — keep the status-code message */
        }
        setDownloadError(detail)
        return
      }
      const blob = await res.blob()
      const cd = res.headers.get('Content-Disposition') ?? ''
      const name = cd.match(/filename="?([^"]+)"?/)?.[1] ?? `model-${run.id}.binpb`
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (err) {
      setDownloadError(
        err instanceof Error ? err.message : 'Download failed — could not reach the server.',
      )
    } finally {
      setDownloading(false)
    }
  }

  const { data: roiData } = useQuery({
    queryKey: ['roi-summary', run.id],
    queryFn: () => runsApi.roiSummary(run.id).then((r) => r.data),
    enabled: run.status === 'trained',
  })

  const { data: contribData } = useQuery({
    queryKey: ['contributions', run.id],
    queryFn: () => runsApi.contributions(run.id).then((r) => r.data),
    enabled: run.status === 'trained',
  })

  const { data: curvesData } = useQuery({
    queryKey: ['response-curves', run.id],
    queryFn: () => runsApi.responseCurves(run.id).then((r) => r.data),
    enabled: run.status === 'trained',
  })

  const retrain = useMutation({
    mutationFn: () => runsApi.fit(run.id),
    onSuccess: () => {
      setShowRetrain(false)
      setRetrainError('')
      // Optimistically flip status → 'pending' so the training screen shows immediately
      qc.setQueryData(['runs', projectId], (old: any) => {
        const runs: Run[] = old?.runs ?? old ?? []
        const updated = runs.map((r: Run) =>
          r.id === run.id ? { ...r, status: 'pending' as Run['status'] } : r
        )
        return old?.runs ? { ...old, runs: updated } : updated
      })
      // Then let the real poll bring back the actual status
      qc.invalidateQueries({ queryKey: ['runs', projectId] })
    },
    onError: (err: unknown) => {
      setRetrainError(getErrorMessage(err, 'Retrain failed. Please try again.'))
    },
  })

  const { data: failedRun } = useQuery({
    queryKey: ['run-detail', run.id],
    queryFn: () => runsApi.get(run.id).then((r) => r.data),
    enabled: run.status === 'failed',
  })

  const channels: ChannelROI[] = roiData?.channel_roi ?? []
  const baseline: BaselineStats | undefined = roiData?.baseline
  const fitMetrics: FitMetrics | undefined = roiData?.fit_metrics
  const diagnostics: McmcDiagnostics | undefined = roiData?.diagnostics
  const decomposition: DecompositionRow[] =
    contribData?.decomposition ?? (Array.isArray(contribData) ? contribData : [])
  const responseCurves: ChannelResponseCurve[] =
    curvesData?.response_curves ?? curvesData ?? []

  const profileDef = PROFILES.find((p) => p.id === run.profile) ?? PROFILES[1]
  const converged = !diagnostics || diagnostics.converged !== false
  const hasResultsWarning = diagnostics && diagnostics.inference_method !== 'map_laplace' && diagnostics.converged === false

  // Which specific criteria are failing — for a precise warning message
  const failingCriteria = diagnostics && diagnostics.inference_method !== 'map_laplace' ? [
    diagnostics.rhat_max != null && diagnostics.rhat_max >= 1.01 && `R̂ = ${diagnostics.rhat_max.toFixed(3)} (need < 1.01 — chains haven't converged to the same posterior)`,
    diagnostics.ess_bulk_min != null && diagnostics.ess_bulk_min <= 400 && `ESS = ${Math.round(diagnostics.ess_bulk_min)} (need > 400 — too few independent posterior draws for reliable credible intervals)`,
    diagnostics.n_divergences != null && diagnostics.n_divergences > 0 && `${diagnostics.n_divergences} divergence${diagnostics.n_divergences > 1 ? 's' : ''} (posterior geometry is problematic — widen your priors or raise target_accept_prob)`,
  ].filter(Boolean) as string[] : []

  const dialogs = (
    <>
      <ConfirmDialog
        open={showRetrain}
        title="Retrain this run?"
        description={`"${run.name}" will be re-fitted with the same config and dataset. Current results will be overwritten.`}
        confirmLabel="Retrain"
        cancelLabel="Cancel"
        variant="warning"
        loading={retrain.isPending}
        error={retrainError}
        onConfirm={() => retrain.mutate()}
        onClose={() => { setShowRetrain(false); setRetrainError('') }}
      />
      <ConfirmDialog
        open={showDeleteRun}
        title="Delete this run?"
        description={`"${run.name}" and all its results will be permanently removed. This cannot be undone.`}
        confirmLabel="Delete run"
        cancelLabel="Cancel"
        variant="danger"
        onConfirm={() => { onDelete(); setShowDeleteRun(false) }}
        onClose={() => setShowDeleteRun(false)}
      />
    </>
  )

  const header = (
    <div className="mb-4 flex items-start justify-between gap-2">
      <div className="min-w-0">
        <p className="truncate text-base font-semibold text-text">{run.name}</p>
        <div className="mt-0.5 flex items-center gap-2">
          <p className="text-xs text-text-muted">{formatDate(run.created_at)}</p>
          {run.profile && (
            <span className="rounded bg-surface-2 px-1.5 py-0.5 text-xs capitalize text-text-muted">
              {run.profile.replace(/_/g, ' ')}
            </span>
          )}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <StatusBadge status={run.status} />
        {diagnostics?.inference_method === 'map_laplace' && (
          <Badge variant="warning">Approximate fit</Badge>
        )}
        {run.status === 'trained' && (
          <Button variant="secondary" size="sm" title="Retrain with same config"
            onClick={() => setShowRetrain(true)}>
            <RotateCcw className="h-3.5 w-3.5" />
          </Button>
        )}
        {run.status === 'trained' && (
          <Button variant="secondary" size="sm"
            title="Download the trained model file"
            onClick={handleDownloadModel}
            loading={downloading}>
            <Download className="h-3.5 w-3.5" />
          </Button>
        )}
        <Button variant="danger" size="sm" onClick={() => setShowDeleteRun(true)}>
          <Trash2 className="h-3.5 w-3.5" />
        </Button>
      </div>
      {downloadError && (
        // Full width under the toolbar rather than a right-aligned line beside
        // it: these messages are whole sentences and were wrapping raggedly
        // against the buttons.
        <div className="mt-3 flex w-full items-start gap-2 rounded bg-critical/10 px-3 py-2.5">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-critical" />
          <p className="min-w-0 flex-1 text-xs leading-relaxed text-critical">
            {downloadError}
          </p>
          <button
            type="button"
            onClick={() => setDownloadError('')}
            aria-label="Dismiss"
            className="-my-0.5 shrink-0 rounded p-0.5 text-critical/60 transition-colors duration-[180ms] ease-instrument hover:bg-critical/10 hover:text-critical"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
    </div>
  )

  // ── Training / pending
  if (run.status === 'training' || run.status === 'pending') {
    return (
      <>
      {dialogs}
      <Card>
        {header}
        <div className="flex flex-col items-center gap-6 py-10">
          <div className="relative h-20 w-20">
            <div className="absolute inset-0 rounded-full border-4 border-surface-2" />
            <div className="absolute inset-0 animate-spin rounded-full border-4 border-transparent border-t-accent"
              style={{ animationDuration: '1.4s' }} />
            <div className="absolute inset-0 flex items-center justify-center">
              <Cpu className="h-7 w-7 text-accent" />
            </div>
          </div>
          <div className="text-center">
            <p className="text-sm font-semibold text-text">Training in progress</p>
            <p className="mt-1 text-xs text-text-muted">NUTS-HMC sampling · Google Meridian</p>
          </div>
          <div className="w-full max-w-xs space-y-2.5">
            {Array.from({ length: Math.min(profileDef.chains, 8) }).map((_, i) => (
              <div key={i} className="flex items-center gap-3">
                <span className="w-12 shrink-0 text-right font-mono text-[11px] text-text-muted">Chain {i + 1}</span>
                <div className="flex-1 overflow-hidden rounded-full bg-surface-2" style={{ height: '3px' }}>
                  <div className="h-full rounded-full bg-accent animate-pulse"
                    style={{ width: `${52 + (i * 19) % 38}%`, animationDelay: `${i * 0.38}s`, animationDuration: `${1.8 + i * 0.15}s` }} />
                </div>
                <span className="w-16 shrink-0 text-right font-mono text-[11px] text-accent animate-pulse"
                  style={{ animationDelay: `${i * 0.38}s`, animationDuration: `${1.8 + i * 0.15}s` }}>
                  sampling…
                </span>
              </div>
            ))}
          </div>
          <p className="text-xs text-text-muted">
            {profileDef.label} · {profileDef.chains} chains × {profileDef.samples.toLocaleString()} samples · {profileDef.time}
          </p>
        </div>
      </Card>
      </>
    )
  }

  // ── Failed
  if (run.status === 'failed') {
    return (
      <>
      {dialogs}
      <Card>
        {header}
        <div className="rounded bg-critical/10 p-6 text-center">
          <XCircle className="mx-auto mb-2 h-8 w-8 text-critical" />
          <p className="text-sm font-medium text-critical">Training failed</p>
          <p className="mt-1 text-xs text-text-muted">
            {failedRun?.error_message || 'Ensure the dataset has KPI data and active channels, then retry.'}
          </p>
        </div>
      </Card>
      </>
    )
  }

  // ── Trained
  const sortedChannels = [...channels].sort((a, b) =>
    channelMetric === 'roi' ? b.roi_mean - a.roi_mean : b.contribution_pct - a.contribution_pct
  )

  const channelColumns: TableColumn<ChannelROI>[] = [
    {
      key: 'channel_name', header: 'Channel', sortable: true,
      sortValue: (ch) => ch.channel_name,
      render: (ch) => (
        <div className="flex items-center gap-2">
          <div className="h-2 w-2 shrink-0 rounded-full" style={{ background: CH_COLORS[channels.indexOf(ch) % CH_COLORS.length] }} />
          <span className="max-w-[120px] truncate text-text-secondary">{ch.channel_name}</span>
        </div>
      ),
    },
    {
      key: 'roi_mean', header: 'ROI', align: 'right', sortable: true,
      sortValue: (ch) => ch.roi_mean, exportValue: (ch) => ch.roi_mean,
      render: (ch) => <span data-numeric className={ch.roi_mean >= 1.0 ? 'text-good' : 'text-critical'}>{ch.roi_mean.toFixed(2)}x</span>,
    },
    {
      key: 'ci50', header: '50% CI', align: 'right', sortable: true,
      sortValue: (ch) => ch.roi_p75 - ch.roi_p25,
      exportValue: (ch) => `[${ch.roi_p25.toFixed(1)}, ${ch.roi_p75.toFixed(1)}]`,
      render: (ch) => <span data-numeric className="text-xs text-text-muted">[{ch.roi_p25.toFixed(1)}, {ch.roi_p75.toFixed(1)}]</span>,
    },
    {
      key: 'ci90', header: '90% CI', align: 'right', sortable: true,
      sortValue: (ch) => ch.roi_p95 - ch.roi_p5,
      exportValue: (ch) => `[${ch.roi_p5.toFixed(1)}, ${ch.roi_p95.toFixed(1)}]`,
      render: (ch) => <span data-numeric className="text-xs text-text-muted">[{ch.roi_p5.toFixed(1)}, {ch.roi_p95.toFixed(1)}]</span>,
    },
    {
      key: 'mroi', header: 'mROI', align: 'right', sortable: true,
      sortValue: (ch) => ch.mroi, exportValue: (ch) => ch.mroi,
      render: (ch) => <span data-numeric className="text-text-secondary">{ch.mroi.toFixed(2)}x</span>,
    },
    {
      key: 'total_spend', header: 'Spend', align: 'right', sortable: true,
      sortValue: (ch) => ch.total_spend, exportValue: (ch) => ch.total_spend,
      render: (ch) => <span data-numeric className="text-text-secondary">{fmtNum(ch.total_spend)}</span>,
    },
    {
      key: 'contribution_pct', header: 'Contribution', align: 'right', sortable: true,
      sortValue: (ch) => ch.contribution_pct, exportValue: (ch) => ch.contribution_pct,
      render: (ch) => (
        <div className="flex items-center justify-end gap-1.5">
          <div className="h-1 w-10 overflow-hidden rounded-full bg-surface-2">
            <div className="h-full rounded-full bg-accent" style={{ width: `${Math.min(ch.contribution_pct, 100)}%` }} />
          </div>
          <span data-numeric className="w-10 text-right text-text-secondary">{ch.contribution_pct.toFixed(1)}%</span>
        </div>
      ),
    },
  ]


  const tickInterval = decomposition.length > 0
    ? Math.max(0, Math.floor(decomposition.length / 6) - 1)
    : 0

  const r2 = fitMetrics?.r_squared ?? run.r_squared
  const mape = fitMetrics?.mape

  // Stacked decomposition data
  const channelKeys = decomposition.length > 0
    ? Object.keys(decomposition[0]?.channels ?? {})
    : []
  const stackedData = decomposition.map((row) => ({
    date: row.date,
    Baseline: row.baseline + row.trend,  // lump trend into baseline visually
    ...row.channels,
  }))

  // Response curve for selected channel
  const selectedCurve: ChannelResponseCurve | undefined = responseCurves[selectedCurveIdx]
  const halfSat = selectedCurve ? findHalfSaturationPoint(selectedCurve.points) : null

  return (
    <div className="space-y-4">

      {/* ── Convergence warning — precise per-criterion breakdown */}
      {hasResultsWarning && diagnostics && (() => {
        // Narrowed in the guard above rather than asserted with `!`: TypeScript
        // does not carry a narrowing into a closure, so the assertions were
        // silencing the check instead of satisfying it.
        // Defaults chosen so an unreported metric never reads as a failure,
        // matching how `failingCriteria` above treats null.
        const essOnly = failingCriteria.length === 1
          && (diagnostics.ess_bulk_min ?? Infinity) <= 400
          && (diagnostics.rhat_max ?? 0) < 1.01
          && (diagnostics.n_divergences ?? 0) === 0
        const hasDivergences = (diagnostics.n_divergences ?? 0) > 0
        const borderColor = hasDivergences ? 'border-critical/30 bg-critical/10' : 'border-warning/30 bg-warning/10'
        const iconColor = hasDivergences ? 'text-critical' : 'text-warning'
        const titleColor = hasDivergences ? 'text-critical' : 'text-warning'
        const title = hasDivergences
          ? 'Convergence failure — divergences detected'
          : essOnly
            ? 'Low ESS — credible intervals are wide but point estimates are usable'
            : 'Convergence warning — results should be interpreted with caution'
        const fix = hasDivergences
          ? 'Widen channel priors (higher roi_prior_std / ec scale) or raise target_accept_prob to ≥ 0.90.'
          : essOnly
            ? `Rerun with Default or higher profile to get ESS > 400. ${run.profile === 'quick' ? 'Quick profile only samples 300 draws — not enough for reliable CI tails.' : 'Add more chains or samples.'}`
            : 'Switch to a higher profile or widen your priors before using these ROI estimates for budget decisions.'
        return (
          <div className={cn('flex items-start gap-3 rounded border px-4 py-3', borderColor)}>
            <AlertTriangle className={cn('mt-0.5 h-4 w-4 shrink-0', iconColor)} />
            <div className="space-y-1">
              <p className={cn('text-xs font-medium', titleColor)}>{title}</p>
              <ul className="space-y-0.5">
                {failingCriteria.map((msg, i) => (
                  <li key={i} className="text-xs text-text-secondary">· {msg}</li>
                ))}
              </ul>
              <p className="text-xs text-text-muted">{fix}</p>
            </div>
          </div>
        )
      })()}

      {/* ── Fit metrics */}
      <Card>
        {header}

        <div className="grid grid-cols-4 gap-3">
          {[
            {
              label: 'R²',
              value: r2 != null ? `${(r2 * 100).toFixed(1)}%` : '—',
              color: r2 != null ? metricColor('r2', r2) : 'text-text',
              hint: r2 != null ? (r2 >= 0.80 ? 'Good fit' : r2 >= 0.70 ? 'Acceptable — investigate' : 'Poor fit') : '',
            },
            {
              label: 'MAPE',
              value: mape != null ? `${mape.toFixed(1)}%` : '—',
              color: mape != null ? metricColor('mape', mape) : 'text-text',
              hint: mape != null ? (mape < 5 ? 'Excellent' : mape < 10 ? 'Acceptable' : 'High error') : '',
            },
            {
              label: 'nRMSE',
              value: fitMetrics?.nrmse != null ? `${(fitMetrics.nrmse * 100).toFixed(1)}%` : '—',
              color: fitMetrics?.nrmse != null ? metricColor('nrmse', fitMetrics.nrmse) : 'text-text',
              hint: '',
            },
            {
              label: 'Baseline',
              value: baseline != null ? `${baseline.contribution_pct.toFixed(1)}%` : '—',
              color: baseline != null
                ? (baseline.contribution_pct < 80 ? 'text-good' : baseline.contribution_pct < 90 ? 'text-warning' : 'text-critical')
                : 'text-text',
              hint: baseline != null
                ? (baseline.contribution_pct < 80 ? 'Media has room' : baseline.contribution_pct < 90 ? 'Media impact limited' : 'Attribution risk')
                : '',
            },
          ].map((m) => (
            <div key={m.label} className="rounded bg-surface-2 p-3">
              <p className="text-xs text-text-muted">{m.label}</p>
              <p className={cn('mt-0.5 text-lg font-semibold', m.color)}>{m.value}</p>
              {m.hint && <p className="mt-0.5 text-xs text-text-muted">{m.hint}</p>}
            </div>
          ))}
        </div>

        {/* MCMC diagnostics — real Meridian NUTS-HMC only. MAP+Laplace's get_diagnostics()
            always reports hardcoded perfect convergence, so showing it with the same green-
            checkmark treatment as measured HMC diagnostics would be actively misleading. */}
        {diagnostics && diagnostics.inference_method !== 'map_laplace' && (
          <div className="mt-3 grid grid-cols-4 gap-3">
            {[
              { label: 'R̂ max', value: diagnostics.rhat_max != null ? diagnostics.rhat_max.toFixed(3) : '—', good: diagnostics.rhat_max != null ? diagnostics.rhat_max < 1.01 : null, hint: '< 1.01' },
              { label: 'ESS bulk', value: diagnostics.ess_bulk_min != null ? Math.round(diagnostics.ess_bulk_min).toLocaleString() : '—', good: diagnostics.ess_bulk_min != null ? diagnostics.ess_bulk_min > 400 : null, hint: '> 400' },
              { label: 'Divergences', value: diagnostics.n_divergences != null ? String(diagnostics.n_divergences) : '—', good: diagnostics.n_divergences != null ? diagnostics.n_divergences === 0 : null, hint: '= 0' },
              { label: 'Converged', value: diagnostics.converged != null ? (diagnostics.converged ? 'Yes' : 'No') : '—', good: diagnostics.converged, hint: 'NUTS-HMC' },
            ].map((d) => (
              <div key={d.label} className="rounded bg-surface-sunken p-3">
                <p className="text-xs text-text-muted">{d.label}</p>
                <div className="mt-0.5 flex items-center gap-1.5">
                  {d.good === true && <CheckCircle className="h-3 w-3 shrink-0 text-good" />}
                  {d.good === false && <XCircle className="h-3 w-3 shrink-0 text-critical" />}
                  <p className={cn('text-sm font-semibold',
                    d.good === true ? 'text-good' : d.good === false ? 'text-critical' : 'text-text-muted'
                  )}>{d.value}</p>
                </div>
                <p className="mt-0.5 text-xs text-text-muted">{d.hint}</p>
              </div>
            ))}
          </div>
        )}

        {diagnostics && diagnostics.inference_method === 'map_laplace' && (
          <div className="mt-3 flex items-start gap-3 rounded border border-warning/30 bg-warning/10 px-4 py-3">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <div className="space-y-1">
              <p className="text-xs font-medium text-warning">Approximate fit — MAP + Laplace, not full MCMC</p>
              <p className="text-xs text-text-secondary">
                Google Meridian wasn't available for this run, so it fell back to a MAP + Laplace
                approximation. R̂, ESS, and divergence counts are MCMC-specific diagnostics that don't
                apply here and aren't reported. R², MAPE, and nRMSE above are still real fit measurements,
                but ROI credible intervals are a Laplace approximation rather than sampled — treat interval
                widths as indicative, not exact.
              </p>
            </div>
          </div>
        )}

        <div className="mt-4 flex gap-2">
          <Button variant="secondary" size="sm" onClick={onNavigate}>View insights</Button>
          <Button size="sm" onClick={onForecast}>Run forecasting</Button>
        </div>
      </Card>

      {/* ── Actual vs Predicted */}
      {decomposition.length > 0 && (
        <Card>
          <div className="mb-3 flex items-center justify-between">
            <p className="text-xs font-semibold text-text-secondary">Actual vs Predicted</p>
            <button type="button" onClick={() => setShowResidual((v) => !v)}
              className={cn('flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs transition-colors duration-[180ms] ease-instrument',
                showResidual
                  ? 'border-warning/40 bg-warning/10 text-warning'
                  : 'border-line text-text-muted hover:border-line-strong hover:text-text-secondary')}>
              <svg width="12" height="4"><line x1="0" y1="2" x2="12" y2="2" stroke="currentColor" strokeWidth="1.5" strokeDasharray="2 2" /></svg>
              Residual
            </button>
          </div>

          <ChartCard filename={`${run.name}-actual-vs-predicted`}
            data={decomposition.map(({ channels, ...rest }) => ({ ...rest, ...channels }))}>
            <ResponsiveContainer width="100%" height={220}>
              <ComposedChart data={decomposition} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" vertical={false} />
                <XAxis dataKey="date" tickFormatter={fmtChartDate}
                  tick={{ fontSize: 11, fill: 'var(--text-muted)' }} interval={tickInterval}
                  axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => fmtNum(v)}
                  axisLine={false} tickLine={false} width={52} />
                <Tooltip content={<DarkTooltip />} />
                <Line type="monotone" dataKey="kpi_actual" name="Actual" stroke="var(--ch-1)" dot={false} strokeWidth={2} />
                <Line type="monotone" dataKey="kpi_predicted" name="Predicted" stroke="var(--ch-2)" dot={false} strokeWidth={2} strokeDasharray="4 2" />
                {showResidual && (
                  <Line type="monotone" dataKey="residual" name="Residual" stroke="var(--ch-3)" dot={false} strokeWidth={1.5} strokeDasharray="2 2" />
                )}
                <ReferenceLine y={0} stroke="var(--line)" strokeDasharray="2 2" />
              </ComposedChart>
            </ResponsiveContainer>

            <div className="mt-2 flex items-center gap-4">
              <div className="flex items-center gap-1.5">
                <svg width="16" height="4"><line x1="0" y1="2" x2="16" y2="2" stroke="var(--ch-1)" strokeWidth="2" /></svg>
                <span className="text-xs text-text-muted">Actual</span>
              </div>
              <div className="flex items-center gap-1.5">
                <svg width="16" height="4"><line x1="0" y1="2" x2="16" y2="2" stroke="var(--ch-2)" strokeWidth="2" strokeDasharray="4 2" /></svg>
                <span className="text-xs text-text-muted">Predicted</span>
              </div>
              {showResidual && (
                <div className="flex items-center gap-1.5">
                  <svg width="16" height="4"><line x1="0" y1="2" x2="16" y2="2" stroke="var(--ch-3)" strokeWidth="1.5" strokeDasharray="2 2" /></svg>
                  <span className="text-xs text-text-muted">Residual</span>
                </div>
              )}
            </div>
          </ChartCard>
        </Card>
      )}

      {/* ── Contribution decomposition — stacked area */}
      {stackedData.length > 0 && channelKeys.length > 0 && (
        <Card>
          <div className="mb-3 flex items-center justify-between">
            <p className="text-xs font-semibold text-text-secondary">KPI Decomposition</p>
            <p className="text-xs text-text-muted">Baseline + channel contributions stacked</p>
          </div>
          <ChartCard filename={`${run.name}-kpi-decomposition`} data={stackedData}>
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={stackedData} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" vertical={false} />
                <XAxis dataKey="date" tickFormatter={fmtChartDate}
                  tick={{ fontSize: 11, fill: 'var(--text-muted)' }} interval={tickInterval}
                  axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => fmtNum(v)}
                  axisLine={false} tickLine={false} width={52} />
                <Tooltip content={<StackedTooltip />} />
                {/* Baseline at the bottom */}
                <Area type="monotone" dataKey="Baseline" stackId="s"
                  stroke="var(--text-muted)" fill="var(--line-strong)" fillOpacity={0.8} name="Baseline" />
                {/* Channels stacked on top */}
                {channelKeys.map((key, i) => (
                  <Area key={key} type="monotone" dataKey={key} stackId="s"
                    stroke={CH_COLORS[i % CH_COLORS.length]}
                    fill={CH_COLORS[i % CH_COLORS.length]}
                    fillOpacity={0.75} name={key} />
                ))}
              </AreaChart>
            </ResponsiveContainer>
            <div className="mt-2 flex flex-wrap gap-3">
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
          </ChartCard>
        </Card>
      )}

      {/* ── Channel saturation overview */}
      {responseCurves.length > 0 && (() => {
        const SAT_PAGE_SIZE = 8
        const sortedCurves = [...responseCurves].sort((a, b) =>
          satSortDir === 'asc' ? a.saturation_pct - b.saturation_pct : b.saturation_pct - a.saturation_pct
        )
        const filteredCurves = satSearch
          ? sortedCurves.filter((c) => c.channel_name.toLowerCase().includes(satSearch.toLowerCase()))
          : sortedCurves
        const totalPages = Math.ceil(filteredCurves.length / SAT_PAGE_SIZE)
        const safePage = Math.min(satPage, Math.max(0, totalPages - 1))
        const pageCurves = filteredCurves.slice(safePage * SAT_PAGE_SIZE, (safePage + 1) * SAT_PAGE_SIZE)
        // original index for color consistency
        const originalIndexMap = new Map(responseCurves.map((c, i) => [c.channel_id, i]))

        return (
          <Card>
            <div className="mb-3 flex items-center justify-between gap-2">
              <p className="text-xs font-semibold text-text-secondary">
                Channel Saturation
                {satSearch && (
                  <span className="ml-1.5 font-normal text-text-muted">
                    {filteredCurves.length}/{responseCurves.length}
                  </span>
                )}
              </p>
              <div className="flex items-center gap-2">
                <button type="button"
                  title="% of max response at current spend"
                  onClick={() => { setSatSortDir((d) => d === 'desc' ? 'asc' : 'desc'); setSatPage(0) }}
                  className="flex items-center gap-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:text-text-secondary">
                  Saturation
                  {satSortDir === 'desc' ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />}
                </button>
                {responseCurves.length > 5 && (
                  <input data-filter
                    type="text"
                    placeholder="Filter channels…"
                    value={satSearch}
                    onChange={(e) => { setSatSearch(e.target.value); setSatPage(0) }}
                    className="h-6 rounded border border-control-border bg-surface-sunken px-2 text-xs text-text-secondary placeholder:text-text-muted outline-none focus-visible:border-line-strong"
                    style={{ width: 120 }}
                  />
                )}
              </div>
            </div>

            <ChartCard filename={`${run.name}-channel-saturation`}
              data={filteredCurves.map((c) => ({
                channel_name: c.channel_name,
                saturation_pct: c.saturation_pct,
                current_spend_mean: c.current_spend_mean,
                current_response: c.current_response,
              }))}>
              <div className="space-y-2.5">
                {pageCurves.length === 0 ? (
                  <p className="text-center text-xs text-text-muted">No channels match "{satSearch}"</p>
                ) : pageCurves.map((curve) => {
                  const i = originalIndexMap.get(curve.channel_id) ?? 0
                  const pct = curve.saturation_pct
                  const satColor = pct >= 80 ? 'var(--critical)' : pct >= 60 ? 'var(--warning)' : 'var(--good)'
                  const SatIcon = pct >= 80 ? TrendingDown : TrendingUp
                  return (
                    <div key={curve.channel_id} className="flex items-center gap-3">
                      <div className="h-2 w-2 shrink-0 rounded-full" style={{ background: CH_COLORS[i % CH_COLORS.length] }} />
                      <span className="w-32 shrink-0 truncate text-xs text-text-secondary">{curve.channel_name}</span>
                      <div className="flex-1 overflow-hidden rounded-full bg-surface-2" style={{ height: '4px' }}>
                        <div className="h-full rounded-full" style={{ width: `${Math.min(pct, 100)}%`, background: satColor }} />
                      </div>
                      <div className="flex w-16 items-center justify-end gap-1">
                        <SatIcon className="h-3 w-3 shrink-0" style={{ color: satColor }} />
                        <span data-numeric className="font-mono text-[11px]" style={{ color: satColor }}>{pct.toFixed(0)}%</span>
                      </div>
                    </div>
                  )
                })}
              </div>

              {/* Pagination */}
              {totalPages > 1 && (
                <div className="mt-3 flex items-center justify-between">
                  <button
                    type="button"
                    disabled={safePage === 0}
                    onClick={() => setSatPage((p) => Math.max(0, p - 1))}
                    className="rounded border border-line px-2.5 py-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text-secondary disabled:cursor-not-allowed disabled:opacity-30">
                    ← Prev
                  </button>
                  <span className="text-xs text-text-muted">
                    {safePage + 1} / {totalPages} · {filteredCurves.length} channel{filteredCurves.length !== 1 ? 's' : ''}
                  </span>
                  <button
                    type="button"
                    disabled={safePage >= totalPages - 1}
                    onClick={() => setSatPage((p) => Math.min(totalPages - 1, p + 1))}
                    className="rounded border border-line px-2.5 py-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text-secondary disabled:cursor-not-allowed disabled:opacity-30">
                    Next →
                  </button>
                </div>
              )}

              <div className="mt-3 flex flex-wrap items-center gap-4">
                <div className="flex items-center gap-1.5"><div className="h-2 w-3 rounded-sm bg-good" /><span className="text-xs text-text-muted">&lt;60% — room to scale</span></div>
                <div className="flex items-center gap-1.5"><div className="h-2 w-3 rounded-sm bg-warning" /><span className="text-xs text-text-muted">60–80% — approaching limit</span></div>
                <div className="flex items-center gap-1.5"><div className="h-2 w-3 rounded-sm bg-critical" /><span className="text-xs text-text-muted">&gt;80% — saturated, reduce spend</span></div>
              </div>
            </ChartCard>
          </Card>
        )
      })()}

      {/* ── Response curves (S-curve chart) */}
      {responseCurves.length > 0 && (
        <Card>
          <div className="mb-3 flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-semibold text-text-secondary">Response Curves</p>
              {responseCurves.length > 6 && (
                <input data-filter
                  type="text"
                  placeholder="Filter channels…"
                  value={curveSearch}
                  onChange={(e) => setCurveSearch(e.target.value)}
                  className="h-6 rounded border border-control-border bg-surface-sunken px-2 text-xs text-text-secondary placeholder:text-text-muted outline-none focus-visible:border-line-strong"
                  style={{ width: 130 }}
                />
              )}
            </div>
            <div className="flex flex-wrap gap-1">
              {responseCurves
                .filter((c) => !curveSearch || c.channel_name.toLowerCase().includes(curveSearch.toLowerCase()))
                .map((curve) => {
                  const i = responseCurves.indexOf(curve)
                  return (
                    <button key={curve.channel_id} type="button"
                      onClick={() => { setSelectedCurveIdx(i); setCurveSearch('') }}
                      className={cn('rounded border px-2 py-0.5 text-xs transition-colors duration-[180ms] ease-instrument',
                        selectedCurveIdx === i
                          ? 'border-accent bg-accent/20 text-accent'
                          : 'border-line text-text-muted hover:border-line-strong hover:text-text-secondary')}>
                      {curve.channel_name.length > 18 ? curve.channel_name.slice(0, 18) + '…' : curve.channel_name}
                    </button>
                  )
                })}
              {curveSearch && responseCurves.filter((c) => c.channel_name.toLowerCase().includes(curveSearch.toLowerCase())).length === 0 && (
                <span className="text-xs text-text-muted">No channels match "{curveSearch}"</span>
              )}
            </div>
          </div>

          {selectedCurve && (
            <ChartCard filename={`${run.name}-response-curve-${selectedCurve.channel_name}`}
              data={selectedCurve.points}>
              <div className="mb-2 flex items-center gap-4">
                <div className="flex items-center gap-1.5">
                  <div className="h-2 w-2 rounded-full" style={{ background: CH_COLORS[selectedCurveIdx % CH_COLORS.length] }} />
                  <span className="text-xs text-text-secondary">{selectedCurve.channel_name}</span>
                </div>
                <span className="text-xs text-text-muted">
                  Saturation: <span className={cn('font-semibold',
                    selectedCurve.saturation_pct >= 80 ? 'text-critical'
                      : selectedCurve.saturation_pct >= 60 ? 'text-warning' : 'text-good')}>
                    {selectedCurve.saturation_pct.toFixed(0)}%
                  </span>
                </span>
                <span className="text-xs text-text-muted">
                  Current spend: <span data-numeric className="text-text-secondary">{fmtSpend(selectedCurve.current_spend_mean)}/period</span>
                </span>
                {halfSat != null && (
                  <span className="text-xs text-text-muted">
                    Half-saturation: <span data-numeric className="text-warning">{fmtSpend(halfSat.spend)}/period</span>
                  </span>
                )}
              </div>

              <ResponsiveContainer width="100%" height={200}>
                <LineChart data={selectedCurve.points} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" vertical={false} />
                  <XAxis dataKey="spend" type="number" domain={['dataMin', 'dataMax']} tickFormatter={(v) => fmtSpend(v)}
                    tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                    axisLine={false} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(v) => fmtNum(v)}
                    axisLine={false} tickLine={false} width={52} />
                  <Tooltip content={<CurveTooltip currentSpend={selectedCurve.current_spend_mean} />} />
                  <ReferenceLine x={selectedCurve.current_spend_mean}
                    stroke="var(--accent)" strokeDasharray="4 2"
                    label={{ value: 'Current', fill: 'var(--accent)', fontSize: 11, position: 'insideTopRight' }} />
                  {halfSat != null && (
                    <ReferenceLine x={halfSat.spend}
                      stroke="var(--signal)" strokeDasharray="2 2"
                      label={{ value: 'Half-sat', fill: 'var(--signal)', fontSize: 11, position: 'insideBottomRight' }} />
                  )}
                  <Line type="monotone" dataKey="response" name="Response"
                    stroke={CH_COLORS[selectedCurveIdx % CH_COLORS.length]}
                    dot={false} strokeWidth={2} />
                  <ReferenceDot x={selectedCurve.current_spend_mean} y={selectedCurve.current_response}
                    r={4} fill="var(--accent)" stroke="var(--surface-sunken)" strokeWidth={2} />
                  {halfSat != null && (
                    <ReferenceDot x={halfSat.spend} y={halfSat.response}
                      r={4} fill="var(--signal)" stroke="var(--surface-sunken)" strokeWidth={2} />
                  )}
                </LineChart>
              </ResponsiveContainer>

              <p className="mt-2 text-xs text-text-muted">
                <span className="text-accent">Current</span> marks mean spend today.
                {halfSat != null && <> <span className="text-warning">Half-sat</span> marks where the channel reaches 50% of its max modeled response — spend much beyond it and each extra dollar buys sharply less.</>}
                {' '}Points to the right show diminishing returns.
              </p>
            </ChartCard>
          )}
        </Card>
      )}

      {/* ── Channel results */}
      {channels.length > 0 && (
        <>
          <ChartPanel
            title="Channel Results"
            filename={`${run.name}-channel-results`}
            items={channelView === 'chart' ? sortedChannels : channels}
            filterKey={(ch) => ch.channel_name}
            pageSize={channelView === 'chart' ? 10 : undefined}
            resetKey={`${channelMetric}-${channelView}`}
            exportData={channels.map((ch) => ({
              channel_name: ch.channel_name,
              roi_mean: ch.roi_mean,
              roi_p5: ch.roi_p5, roi_p25: ch.roi_p25, roi_p75: ch.roi_p75, roi_p95: ch.roi_p95,
              mroi: ch.mroi,
              total_spend: ch.total_spend,
              total_contribution: ch.total_contribution,
              contribution_pct: ch.contribution_pct,
            }))}
            headerActions={
              <div className="flex items-center gap-2">
                {channelView === 'chart' && (
                  <div className="flex overflow-hidden rounded-md border border-line text-xs">
                    {(['contribution', 'roi'] as const).map((m) => (
                      <button key={m} type="button" onClick={() => setChannelMetric(m)}
                        className={cn('px-2.5 py-1 transition-colors duration-[180ms] ease-instrument',
                          channelMetric === m ? 'bg-line text-text' : 'text-text-muted hover:text-text-secondary')}>
                        {m === 'contribution' ? 'Contribution %' : 'ROI'}
                      </button>
                    ))}
                  </div>
                )}
                <div className="flex overflow-hidden rounded-md border border-line text-xs">
                  <button type="button" onClick={() => setChannelView('chart')}
                    className={cn('flex items-center gap-1 px-2.5 py-1 transition-colors duration-[180ms] ease-instrument',
                      channelView === 'chart' ? 'bg-line text-text' : 'text-text-muted hover:text-text-secondary')}>
                    <BarChart2 className="h-3 w-3" /> Chart
                  </button>
                  <button type="button" onClick={() => setChannelView('table')}
                    className={cn('flex items-center gap-1 px-2.5 py-1 transition-colors duration-[180ms] ease-instrument',
                      channelView === 'table' ? 'bg-line text-text' : 'text-text-muted hover:text-text-secondary')}>
                    <LayoutList className="h-3 w-3" /> Table
                  </button>
                </div>
              </div>
            }
          >
            {(pageItems) => {
              if (channelView === 'table') {
                return (
                  <Table
                    columns={channelColumns}
                    rows={pageItems}
                    rowKey={(ch) => ch.channel_id}
                    emptyMessage="No channels match your filter."
                    dense
                  />
                )
              }
              // The tick ellipsises to whatever the gutter holds, so the
              // full name goes in and its <title> can still show all of it.
              const barRows = pageItems.map((ch) => ({
                name: ch.channel_name,
                value: channelMetric === 'roi' ? ch.roi_mean : ch.contribution_pct,
                color: CH_COLORS[channels.indexOf(ch) % CH_COLORS.length],
              }))
              const runChannelAxisW = categoryAxisWidth(barRows.map((r) => r.name), { min: 96, max: 140 })
              return (
                <ResponsiveContainer width="100%" height={Math.max(160, barRows.length * 36 + 20)}>
                  <BarChart layout="vertical" data={barRows} margin={{ top: 0, right: 16, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                    <XAxis type="number" tick={{ fontSize: 11, fill: 'var(--text-muted)' }}
                      tickFormatter={(v) => channelMetric === 'roi' ? `${v.toFixed(1)}x` : `${v.toFixed(1)}%`}
                      axisLine={false} tickLine={false} />
                    <YAxis type="category" dataKey="name" tick={<CategoryTick axisWidth={runChannelAxisW} />}
                      width={runChannelAxisW} axisLine={false} tickLine={false} />
                    <Tooltip content={<ChannelBarTooltip channels={channels} />} cursor={{ fill: 'var(--surface-2)' }} wrapperStyle={{ outline: 'none' }} />
                    {channelMetric === 'roi' && (
                      <ReferenceLine x={1} stroke="var(--line-strong)" strokeDasharray="3 3"
                        label={{ value: 'Break-even', fill: 'var(--text-muted)', fontSize: 11, position: 'insideTopLeft' }} />
                    )}
                    <Bar dataKey="value" radius={[0, 4, 4, 0]} maxBarSize={18}>
                      {barRows.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              )
            }}
          </ChartPanel>
          {!converged && (
            <div className="flex items-center gap-1.5 rounded-md bg-warning/10 px-3 py-2">
              <AlertTriangle className="h-3 w-3 shrink-0 text-warning" />
              <p className="text-xs text-warning">Convergence issues detected — interpret these ROI estimates with caution.</p>
            </div>
          )}
        </>
      )}

      {dialogs}
    </div>
  )
}
