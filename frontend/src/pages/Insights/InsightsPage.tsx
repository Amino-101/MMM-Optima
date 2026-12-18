import { useState, useEffect } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { BarChart3, Download } from 'lucide-react'
import * as XLSX from 'xlsx'
import { runsApi } from '@/lib/api'
import { PageHeader } from '@/components/layout/PageHeader'
import { Select } from '@/components/ui/Select'
import { Button } from '@/components/ui/Button'
import { PageLoader } from '@/components/ui/Spinner'
import { EmptyState } from '@/components/ui/EmptyState'
import { ErrorBoundary } from '@/components/ErrorBoundary'
import { ModelInsights } from './components/ModelInsights'
import { ScenarioInsights } from './components/ScenarioInsights'
import type { ChannelROI, DecompositionRow, ChannelResponseCurve } from '@/pages/Runs/types'

type InsightTab = 'model' | 'scenario'

const TABS: { id: InsightTab; label: string }[] = [
  { id: 'model', label: 'Model Insights' },
  { id: 'scenario', label: 'Scenario Insights' },
]

export function InsightsPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const [searchParams] = useSearchParams()
  const [runId, setRunId] = useState<string>(searchParams.get('run') ?? '')
  const [tab, setTab] = useState<InsightTab>('model')
  const [exporting, setExporting] = useState(false)

  const { data: runsData, isLoading: runsLoading } = useQuery({
    queryKey: ['runs', projectId],
    queryFn: () => runsApi.list(projectId!).then((r) => r.data),
  })

  const runs = ((runsData?.runs ?? runsData ?? []) as { id: string; name: string; status: string }[])
    .filter((r) => r.status === 'trained')

  const activeRunId = runId || runs[0]?.id

  // If a run was pre-selected via URL param and the user hasn't changed it yet, keep it selected.
  useEffect(() => {
    const param = searchParams.get('run')
    if (param && !runId) setRunId(param)
  }, [searchParams, runId])

  // ── Export report ────────────────────────────────────────────────────────
  async function handleExport() {
    if (!activeRunId) return
    setExporting(true)
    try {
      const [roiRes, contribRes, curvesRes] = await Promise.all([
        runsApi.roiSummary(activeRunId).then((r) => r.data),
        runsApi.contributions(activeRunId).then((r) => r.data),
        runsApi.responseCurves(activeRunId).then((r) => r.data),
      ])

      const channels: ChannelROI[] = roiRes?.channel_roi ?? []
      const decomposition: DecompositionRow[] =
        contribRes?.decomposition ?? (Array.isArray(contribRes) ? contribRes : [])
      const responseCurves: ChannelResponseCurve[] =
        curvesRes?.response_curves ?? curvesRes ?? []

      const wb = XLSX.utils.book_new()

      // Sheet 1: Channel ROI
      if (channels.length > 0) {
        const rows = channels.map((c) => ({
          Channel: c.channel_name,
          'ROI Mean': c.roi_mean,
          'ROI P5': c.roi_p5,
          'ROI P25': c.roi_p25,
          'ROI P75': c.roi_p75,
          'ROI P95': c.roi_p95,
          'Marginal ROI': c.mroi,
          'Total Spend': c.total_spend,
          'Total Contribution': c.total_contribution,
          'Contribution %': `${(c.contribution_pct * 100).toFixed(2)}%`,
        }))
        XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(rows), 'Channel ROI')
      }

      // Sheet 2: Fit Metrics
      const fm = roiRes?.fit_metrics
      if (fm) {
        XLSX.utils.book_append_sheet(
          wb,
          XLSX.utils.json_to_sheet([{
            'R²': fm.r_squared,
            'MAPE %': fm.mape,
            RMSE: fm.rmse,
            nRMSE: fm.nrmse,
          }]),
          'Fit Metrics'
        )
      }

      // Sheet 3: KPI Decomposition
      if (decomposition.length > 0) {
        const rows = decomposition.map((row) => ({
          Date: row.date,
          'KPI Actual': row.kpi_actual,
          'KPI Predicted': row.kpi_predicted,
          Baseline: row.baseline,
          Trend: row.trend,
          ...row.channels,
          Residual: row.residual,
        }))
        XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(rows), 'Decomposition')
      }

      // Sheet 4: Saturation Summary
      if (responseCurves.length > 0) {
        const rows = responseCurves.map((c) => ({
          Channel: c.channel_name,
          'Saturation %': c.saturation_pct,
          'Current Spend / Week': c.current_spend_mean,
          'Current Response': c.current_response,
        }))
        XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(rows), 'Saturation')
      }

      const runName = runs.find((r) => r.id === activeRunId)?.name ?? 'model'
      const slug = runName.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '') || 'model'
      XLSX.writeFile(wb, `insights-${slug}.xlsx`)
    } finally {
      setExporting(false)
    }
  }

  if (runsLoading) return <PageLoader />

  if (runs.length === 0) {
    return (
      <div>
        <PageHeader title="Insights" subtitle="Model performance, channel ROI, and scenario analysis" />
        <EmptyState
          className="mt-16"
          icon={<BarChart3 className="h-12 w-12" />}
          title="No trained models"
          description="Train a model first to see insights"
        />
      </div>
    )
  }

  return (
    <div>
      <PageHeader
        title="Insights"
        subtitle="Model performance, channel ROI, and scenario analysis"
        actions={
          <div className="flex items-center gap-3">
            {runs.length > 1 && (
              <Select
                className="w-52"
                value={activeRunId}
                onChange={(v) => setRunId(v)}
                options={runs.map((r) => ({ value: r.id, label: r.name }))}
              />
            )}
            <Button
              variant="secondary"
              size="md"
              onClick={handleExport}
              disabled={exporting || !activeRunId || tab !== 'model'}
              title={tab !== 'model' ? 'Switch to Model Insights to export the report' : 'Export model insights as Excel'}
            >
              <Download className="mr-1.5 h-3.5 w-3.5" />
              {exporting ? 'Exporting…' : 'Export Report'}
            </Button>
          </div>
        }
      />

      {/* Tabs */}
      <div className="flex h-11 items-center gap-1 border-b border-line px-6">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`flex h-full items-center px-4 text-sm font-medium transition-colors duration-[180ms] ease-instrument border-b-2 ${
              tab === t.id
                ? 'border-accent text-accent'
                : 'border-transparent text-text-muted hover:text-text'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="p-6 space-y-6">
        {activeRunId && tab === 'model' && (
          <ErrorBoundary label="Model insights failed to render.">
            <ModelInsights runId={activeRunId} />
          </ErrorBoundary>
        )}
        {activeRunId && tab === 'scenario' && (
          <ErrorBoundary label="Scenario insights failed to render.">
            <ScenarioInsights runId={activeRunId} />
          </ErrorBoundary>
        )}
      </div>
    </div>
  )
}
