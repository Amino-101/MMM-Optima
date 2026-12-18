import { useState, useEffect, useMemo } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, Target, TrendingUp, DollarSign, ChevronDown, Cpu, Play, Search } from 'lucide-react'
import { runsApi, forecastingApi } from '@/lib/api'
import { PageHeader } from '@/components/layout/PageHeader'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Checkbox'
import { EmptyState } from '@/components/ui/EmptyState'
import { PageLoader } from '@/components/ui/Spinner'
import { ScenarioCard } from './components/ScenarioCard'
import { CompareResult } from './components/CompareResult'
import { OptimizationResult } from './components/OptimizationResult'
import { ScenarioPreview } from './components/ScenarioPreview'
import { ScenarioDetailModal } from './modals/ScenarioDetailModal'
import { CreateScenarioModal } from './modals/CreateScenarioModal'
import { DiscardOptResultModal } from './modals/DiscardOptResultModal'
import type { Tab, Scenario, ScenarioDetail, ScenarioAssumptions, CompareResultData, OptimizeResultData } from './types'
import { loadLastAssumptions, percentToRate, rateToPercent, saveLastAssumptions } from './assumptionsStorage'

export function ForecastingPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const [tab, setTab] = useState<Tab>('scenarios')
  const [runId, setRunId] = useState('')
  const [showCreateScenario, setShowCreateScenario] = useState(false)
  const [viewScenarioId, setViewScenarioId] = useState<string | null>(null)
  const [scenarioPage, setScenarioPage] = useState(0)
  const [compareIds, setCompareIds] = useState<string[]>([])
  const [compareResult, setCompareResult] = useState<CompareResultData | null>(null)

  // Optimize form state
  const [objective, setObjective] = useState<'maximize_kpi' | 'minimize_spend' | 'target_kpi'>('maximize_kpi')
  const [totalBudget, setTotalBudget] = useState('')
  const [targetKpi, setTargetKpi] = useState('')
  const [optPeriods, setOptPeriods] = useState('12')
  const [showConstraints, setShowConstraints] = useState(false)
  const [channelConstraints, setChannelConstraints] = useState<Record<string, { min: string; max: string; weight: string }>>({})
  const [baselineScenarioId, setBaselineScenarioId] = useState('')
  const [constraintSearch, setConstraintSearch] = useState('')
  const [constraintPage, setConstraintPage] = useState(0)
  const [optAssumptions, setOptAssumptions] = useState<ScenarioAssumptions>(loadLastAssumptions)
  const [showAssumptions, setShowAssumptions] = useState(false)

  const updateConstraint = (channelId: string, field: 'min' | 'max' | 'weight', value: string) =>
    setChannelConstraints(prev => {
      // Defaults for a channel that has no constraints yet; anything already
      // stored wins. Written as an explicit merge rather than
      // `{ ...defaults, ...prev[id] }` so TypeScript can see the intent.
      const stored = prev[channelId]
      const current = {
        min: stored?.min ?? '',
        max: stored?.max ?? '',
        weight: stored?.weight ?? '',
      }
      return { ...prev, [channelId]: { ...current, [field]: value } }
    })
  const [optResult, setOptResult] = useState<OptimizeResultData | null>(null)
  const [pendingBaselineId, setPendingBaselineId] = useState<string | null>(null)

  const qc = useQueryClient()

  const { data: runsData, isLoading: runsLoading } = useQuery({
    queryKey: ['runs', projectId],
    queryFn: () => runsApi.list(projectId!).then((r) => r.data),
  })
  const runs = (runsData?.runs ?? runsData ?? []).filter((r: { status: string }) => r.status === 'trained')
  const activeRunId = runId || runs[0]?.id

  const { data: roiData } = useQuery({
    queryKey: ['roi-summary', activeRunId],
    queryFn: () => runsApi.roiSummary(activeRunId).then((r) => r.data),
    enabled: !!activeRunId,
  })

  // Map channel_id → mean spend per period (from response_curves)
  const baselineSpend = useMemo<Record<string, number>>(() => {
    const map: Record<string, number> = {}
    for (const c of roiData?.response_curves ?? []) {
      map[c.channel_id] = c.current_spend_mean ?? 0
    }
    return map
  }, [roiData])

  const { data: scenariosData, isLoading: scenariosLoading } = useQuery({
    queryKey: ['scenarios', activeRunId],
    queryFn: () => forecastingApi.listScenarios(activeRunId).then((r) => r.data),
    enabled: !!activeRunId,
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => forecastingApi.deleteScenario(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['scenarios', activeRunId] }),
  })

  const compareMut = useMutation({
    mutationFn: () => forecastingApi.compareScenarios(activeRunId, compareIds),
    onSuccess: (res) => setCompareResult(res.data),
  })

  const saveOptMut = useMutation({
    mutationFn: ({ name }: { name: string }) =>
      forecastingApi.createScenario(activeRunId, {
        name,
        n_periods: optResult!.n_periods,
        spend_plan: optResult!.optimal_allocations.map((a) => ({
          channel_id: a.channel_id,
          spend_per_period: a.optimal_spend_per_period,
        })),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['scenarios', activeRunId] }),
  })

  const optimizeMut = useMutation({
    mutationFn: () => {
      const minSpend: Record<string, number> = {}
      const maxSpend: Record<string, number> = {}
      const channelWeights: Record<string, number> = {}
      for (const [id, c] of Object.entries(channelConstraints)) {
        if (c.min && parseFloat(c.min) > 0) minSpend[id] = parseFloat(c.min)
        if (c.max && parseFloat(c.max) > 0) maxSpend[id] = parseFloat(c.max)
        if (c.weight && parseFloat(c.weight) > 0) channelWeights[id] = parseFloat(c.weight)
      }
      return forecastingApi.optimize(activeRunId, {
        objective,
        n_periods: parseInt(optPeriods),
        total_budget: totalBudget ? parseFloat(totalBudget) : undefined,
        target_kpi: targetKpi ? parseFloat(targetKpi) : undefined,
        min_spend: minSpend,
        max_spend: maxSpend,
        channel_weights: channelWeights,
        assumptions: optAssumptions,
      })
    },
    onSuccess: (res) => {
      setOptResult(res.data)
      saveLastAssumptions(optAssumptions)
    },
  })

  const scenarios: Scenario[] = scenariosData?.scenarios ?? scenariosData ?? []
  const channels: Array<{ channel_id: string; channel_name: string; roi_mean: number }> = roiData?.channel_roi ?? roiData?.channels ?? []

  const { data: baselineScenarioDetail } = useQuery({
    queryKey: ['scenario-detail', baselineScenarioId],
    queryFn: () => forecastingApi.getScenario(baselineScenarioId).then((r) => r.data as ScenarioDetail),
    enabled: !!baselineScenarioId,
  })

  // Pre-fill total budget from the selected reference scenario's total spend
  useEffect(() => {
    if (!baselineScenarioId) return
    const s = scenarios.find((sc) => sc.id === baselineScenarioId)
    if (s?.total_spend) setTotalBudget(String(Math.round(s.total_spend)))
  }, [baselineScenarioId, scenarios])

  // Pre-fill per-channel max constraints from scenario spend plan (2× as ceiling)
  useEffect(() => {
    if (!baselineScenarioDetail?.spend_plan) return
    const constraints: Record<string, { min: string; max: string; weight: string }> = {}
    for (const entry of baselineScenarioDetail.spend_plan) {
      constraints[entry.channel_id] = {
        min: '0',
        max: String(Math.round(entry.spend_per_period * 2)),
        weight: '',
      }
    }
    setChannelConstraints(constraints)
  }, [baselineScenarioDetail])

  const CONSTRAINT_PAGE_SIZE = 8
  const filteredConstraintChannels = useMemo(
    () => channels.filter((c) => c.channel_name.toLowerCase().includes(constraintSearch.toLowerCase())),
    [channels, constraintSearch]
  )
  const constraintTotalPages = Math.max(1, Math.ceil(filteredConstraintChannels.length / CONSTRAINT_PAGE_SIZE))
  const safeConstraintPage = Math.min(constraintPage, constraintTotalPages - 1)
  const pagedConstraintChannels = filteredConstraintChannels.slice(
    safeConstraintPage * CONSTRAINT_PAGE_SIZE,
    (safeConstraintPage + 1) * CONSTRAINT_PAGE_SIZE
  )

  async function handleExportScenario(id: string): Promise<void> {
    const token = localStorage.getItem('token')
    const res = await fetch(`/api/v1/scenarios/${id}/export`, {
      headers: { Authorization: `Bearer ${token ?? ''}` },
    })
    if (!res.ok) throw new Error('Export failed')
    const blob = await res.blob()
    const cd = res.headers.get('Content-Disposition') ?? ''
    const name = cd.match(/filename="?([^"]+)"?/)?.[1] ?? `scenario-${id}.csv`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = name
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  // Auto-compare whenever selection reaches 2+
  useEffect(() => {
    if (compareIds.length >= 2) {
      compareMut.mutate()
    } else {
      setCompareResult(null)
    }
  }, [compareIds])

  const SCENARIO_PAGE_SIZE = 6
  const scenarioTotalPages = Math.ceil(scenarios.length / SCENARIO_PAGE_SIZE)
  const safeScenariosPage = Math.min(scenarioPage, Math.max(0, scenarioTotalPages - 1))
  const pageScenarios = scenarios.slice(safeScenariosPage * SCENARIO_PAGE_SIZE, (safeScenariosPage + 1) * SCENARIO_PAGE_SIZE)

  if (runsLoading) return <PageLoader />

  if (runs.length === 0) {
    return (
      <div>
        <PageHeader title="Forecasting" />
        <EmptyState
          className="mt-16"
          icon={<TrendingUp className="h-12 w-12" />}
          title="No trained models"
          description="Train a model first to run forecasting and optimization"
        />
      </div>
    )
  }

  return (
    <div>
      <PageHeader
        title="Forecasting"
        subtitle="Simulate scenarios and optimize budget allocation"
        actions={
          <div className="flex items-center gap-2">
            {runs.length === 1 ? (
              <div className="flex items-center gap-1.5 rounded border border-line bg-surface-2 px-3 py-1.5">
                <Cpu className="h-3.5 w-3.5 text-accent shrink-0" />
                <span className="text-sm text-text font-medium">{runs[0].name}</span>
              </div>
            ) : (
              <Select
                className="w-56"
                value={activeRunId}
                onChange={setRunId}
                options={runs.map((r: { id: string; name: string }) => ({ value: r.id, label: r.name }))}
              />
            )}
            <Button size="md" onClick={() => { setTab('scenarios'); setShowCreateScenario(true) }}>
              <Plus className="h-3.5 w-3.5" /> New scenario
            </Button>
          </div>
        }
      />

      {/* Tabs */}
      <div className="flex h-11 items-center gap-1 border-b border-line px-6">
        {(['scenarios', 'optimize'] as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`flex h-full items-center px-4 text-sm font-medium capitalize transition-colors duration-[180ms] ease-instrument border-b-2 ${
              tab === t
                ? 'border-accent text-accent'
                : 'border-transparent text-text-muted hover:text-text'
            }`}
          >
            {t === 'scenarios' ? 'Scenarios' : 'Budget Optimizer'}
          </button>
        ))}
      </div>

      <div className={tab === 'optimize' ? 'p-6 lg:h-[calc(100vh-6.75rem)] lg:overflow-hidden' : 'p-6 space-y-6'}>
        {tab === 'scenarios' ? (
          <>
            {scenariosLoading ? (
              <PageLoader />
            ) : scenarios.length === 0 ? (
              <EmptyState
                icon={<TrendingUp className="h-10 w-10" />}
                title="No scenarios yet"
                description="Create a spend scenario to simulate and compare future KPI outcomes"
              />
            ) : (
              <>
                <div className="flex items-center justify-between">
                  <p className="text-sm text-text-muted">
                    {scenarios.length} scenario{scenarios.length !== 1 ? 's' : ''}
                    {compareIds.length > 0 && <span className="ml-2 text-accent">{compareIds.length} selected for compare</span>}
                  </p>
                  <div className="flex items-center gap-2">
                    {compareIds.length > 0 && (
                      <Button variant="ghost" size="sm" onClick={() => setCompareIds([])}>Clear selection</Button>
                    )}
                  </div>
                </div>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                  {pageScenarios.map((s) => (
                    <ScenarioCard
                      key={s.id}
                      scenario={s}
                      selected={compareIds.includes(s.id)}
                      onView={() => setViewScenarioId(s.id)}
                      onToggleCompare={(id) =>
                        setCompareIds((prev) =>
                          prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
                        )
                      }
                      onDelete={(id) => deleteMut.mutate(id)}
                      onOptimize={(totalSpend) => {
                        setTotalBudget(String(Math.round(totalSpend)))
                        setTab('optimize')
                      }}
                      onExport={handleExportScenario}
                    />
                  ))}
                </div>
                {scenarioTotalPages > 1 && (
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-text-muted">Page {safeScenariosPage + 1} of {scenarioTotalPages}</span>
                    <div className="flex gap-1">
                      <Button variant="secondary" size="sm" disabled={safeScenariosPage === 0} onClick={() => setScenarioPage(safeScenariosPage - 1)}>← Prev</Button>
                      <Button variant="secondary" size="sm" disabled={safeScenariosPage >= scenarioTotalPages - 1} onClick={() => setScenarioPage(safeScenariosPage + 1)}>Next →</Button>
                    </div>
                  </div>
                )}
              </>
            )}
            {compareResult && <CompareResult result={compareResult} loading={compareMut.isPending} onClose={() => { setCompareResult(null); setCompareIds([]) }} />}
          </>
        ) : (
          /* Optimizer tab */
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3 lg:h-full">
            {/* Config panel — fills the viewport height; scrolls internally when constraints expand */}
            <Card className="lg:col-span-1 flex flex-col lg:h-full lg:min-h-0">
              <CardHeader>
                <CardTitle>Configuration</CardTitle>
              </CardHeader>
              <div className="flex-1 min-h-0 space-y-4 overflow-y-auto pr-1">
                {/* Reference scenario selector */}
                <div>
                  <label className="text-xs font-medium text-text-secondary mb-1.5 block">
                    Reference Scenario <span className="text-text-muted font-normal">(optional)</span>
                  </label>
                  <Select
                    value={baselineScenarioId}
                    onChange={(v) => {
                      if (optResult) {
                        setPendingBaselineId(v)
                      } else {
                        setBaselineScenarioId(v)
                        if (!v) setChannelConstraints({})
                      }
                    }}
                    options={[
                      { value: '', label: 'Enter budget & constraints manually' },
                      ...scenarios.map((s) => ({ value: s.id, label: s.name })),
                    ]}
                  />
                  {baselineScenarioId && (
                    <p className="mt-1 text-xs text-accent/80">Budget &amp; constraints prefilled from scenario</p>
                  )}
                </div>

                <div>
                  <label className="text-xs font-medium text-text-secondary mb-1.5 block">Objective</label>
                  <div className="space-y-2">
                    {[
                      { v: 'maximize_kpi', label: 'Maximize KPI', icon: Target, desc: 'Best KPI for a given budget' },
                      { v: 'minimize_spend', label: 'Minimize Spend', icon: DollarSign, desc: 'Least spend to hit KPI target' },
                    ].map(({ v, label, icon: Icon, desc }) => (
                      <button
                        key={v}
                        onClick={() => setObjective(v as typeof objective)}
                        className={`w-full rounded border p-3 text-left transition-colors duration-[180ms] ease-instrument ${
                          objective === v
                            ? 'border-accent/60 bg-accent/10'
                            : 'border-line hover:border-line-strong'
                        }`}
                      >
                        <div className="flex items-center gap-2">
                          <Icon className="h-4 w-4 text-accent" />
                          <span className="text-sm font-medium text-text">{label}</span>
                        </div>
                        <p className="mt-1 text-xs text-text-muted">{desc}</p>
                      </button>
                    ))}
                  </div>
                </div>

                <Input
                  label="Periods (weeks)"
                  type="number"
                  min="1"
                  max="52"
                  value={optPeriods}
                  onChange={(e) => setOptPeriods(e.target.value)}
                />

                {objective === 'maximize_kpi' && (
                  <div>
                    <Input
                      label="Total budget ($)"
                      type="number"
                      placeholder={channels.length > 0
                        ? `e.g. ${Math.round(channels.reduce((s: number, c: any) => s + (baselineSpend[c.channel_id] ?? 0), 0) * parseInt(optPeriods || '12')).toLocaleString()}`
                        : 'e.g. 5000000'}
                      value={totalBudget}
                      onChange={(e) => setTotalBudget(e.target.value)}
                    />
                    <p className="mt-1 text-xs text-text-muted">Total spend across all channels over {optPeriods} weeks</p>
                  </div>
                )}

                {(objective === 'minimize_spend' || objective === 'target_kpi') && (
                  <Input
                    label="Target KPI"
                    type="number"
                    placeholder="e.g. 10000000"
                    value={targetKpi}
                    onChange={(e) => setTargetKpi(e.target.value)}
                  />
                )}

                {/* Per-channel constraints */}
                <div className="rounded border border-line">
                  <button
                    type="button"
                    onClick={() => setShowConstraints(!showConstraints)}
                    className="flex w-full items-center justify-between px-3 py-2.5 text-xs font-medium text-text-secondary hover:text-text transition-colors duration-[180ms] ease-instrument"
                  >
                    <span>
                      Channel constraints <span className="text-text-muted font-normal">(optional)</span>
                      {Object.values(channelConstraints).some((c) => c.min || c.max) && (
                        <span className="ml-1.5 inline-flex items-center rounded-full bg-accent/20 px-1.5 py-0.5 text-[11px] font-mono font-medium text-accent">
                          {Object.values(channelConstraints).filter((c) => c.min || c.max).length} set
                        </span>
                      )}
                    </span>
                    <ChevronDown className={`h-3.5 w-3.5 transition-transform duration-[280ms] ease-instrument ${showConstraints ? 'rotate-180' : ''}`} />
                  </button>
                  {showConstraints && (
                    <div className="border-t border-line px-3 pb-3 pt-2">
                      <p className="mb-2 text-xs text-text-muted">Spend bounds per channel per week. Leave blank for unconstrained.</p>
                      {/* Search */}
                      {channels.length > CONSTRAINT_PAGE_SIZE && (
                        <div className="relative mb-2">
                          <Search className="absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-text-muted" />
                          <input data-filter
                            type="text"
                            placeholder="Filter channels…"
                            value={constraintSearch}
                            onChange={(e) => { setConstraintSearch(e.target.value); setConstraintPage(0) }}
                            className="w-full rounded border border-control-border bg-surface-sunken py-1 pl-6 pr-2 text-xs text-text placeholder:text-text-muted"
                          />
                        </div>
                      )}
                      {/* Column headers */}
                      <div className="grid grid-cols-[1fr_64px_64px_56px] gap-1.5 pb-1.5 border-b border-surface-3 mb-1.5">
                        <span className="text-xs text-text-muted">Channel</span>
                        <span className="text-xs text-text-muted text-center">Min $/wk</span>
                        <span className="text-xs text-text-muted text-center">Max $/wk</span>
                        <span className="text-xs text-text-muted text-center" title="Strategic priority — tilts allocation beyond raw ROI">Weight</span>
                      </div>
                      {/* Channel rows */}
                      <div className="space-y-1">
                        {pagedConstraintChannels.length === 0 ? (
                          <p className="py-3 text-center text-xs text-text-muted">No channels match</p>
                        ) : pagedConstraintChannels.map((c) => (
                          <div key={c.channel_id} className="grid grid-cols-[1fr_64px_64px_56px] items-center gap-1.5">
                            <span className="truncate text-xs text-text" title={c.channel_name}>{c.channel_name}</span>
                            <input
                              type="number" min="0" placeholder="—"
                              value={channelConstraints[c.channel_id]?.min ?? ''}
                              onChange={(e) => updateConstraint(c.channel_id, 'min', e.target.value)}
                              className="w-full rounded border border-control-border bg-surface-sunken px-1.5 py-1 text-center text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                            />
                            <input
                              type="number" min="0" placeholder="—"
                              value={channelConstraints[c.channel_id]?.max ?? ''}
                              onChange={(e) => updateConstraint(c.channel_id, 'max', e.target.value)}
                              className="w-full rounded border border-control-border bg-surface-sunken px-1.5 py-1 text-center text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                            />
                            <input
                              type="number" min="0.01" step="0.1" placeholder={String(optAssumptions.default_channel_weight)}
                              value={channelConstraints[c.channel_id]?.weight ?? ''}
                              onChange={(e) => updateConstraint(c.channel_id, 'weight', e.target.value)}
                              className="w-full rounded border border-control-border bg-surface-sunken px-1.5 py-1 text-center text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                            />
                          </div>
                        ))}
                      </div>
                      {/* Pagination */}
                      {constraintTotalPages > 1 && (
                        <div className="mt-2 flex items-center justify-between">
                          <span className="text-xs text-text-muted">
                            {filteredConstraintChannels.length} channel{filteredConstraintChannels.length !== 1 ? 's' : ''}
                          </span>
                          <div className="flex gap-1">
                            <button
                              type="button"
                              disabled={safeConstraintPage === 0}
                              onClick={() => setConstraintPage(safeConstraintPage - 1)}
                              className="rounded border border-line px-2 py-0.5 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text disabled:opacity-30"
                            >
                              ← Prev
                            </button>
                            <span className="flex items-center px-1 text-xs text-text-muted">
                              {safeConstraintPage + 1}/{constraintTotalPages}
                            </span>
                            <button
                              type="button"
                              disabled={safeConstraintPage >= constraintTotalPages - 1}
                              onClick={() => setConstraintPage(safeConstraintPage + 1)}
                              className="rounded border border-line px-2 py-0.5 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text disabled:opacity-30"
                            >
                              Next →
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Optimisation assumptions — belong to THIS run, not an
                    account-wide profile (same ScenarioAssumptions shape used
                    when creating a scenario) */}
                <div className="rounded border border-line">
                  <button
                    type="button"
                    onClick={() => setShowAssumptions(!showAssumptions)}
                    className="flex w-full items-center justify-between px-3 py-2.5 text-xs font-medium text-text-secondary hover:text-text transition-colors duration-[180ms] ease-instrument"
                  >
                    <span>Assumptions <span className="text-text-muted font-normal">(optional)</span></span>
                    <ChevronDown className={`h-3.5 w-3.5 transition-transform duration-[280ms] ease-instrument ${showAssumptions ? 'rotate-180' : ''}`} />
                  </button>
                  {showAssumptions && (
                    <div className="border-t border-line px-3 pb-3 pt-2 space-y-2.5">
                      <Select
                        label="Baseline"
                        value={optAssumptions.baseline_method}
                        onChange={(v) => setOptAssumptions((a) => ({ ...a, baseline_method: v as 'auto' | 'flat' }))}
                        options={[
                          { value: 'auto', label: 'Auto (trend + seasonality)' },
                          { value: 'flat', label: 'Flat historical average' },
                        ]}
                      />
                      <div>
                        <label className="mb-1 block text-xs text-text-muted">Growth %/yr</label>
                        <input
                          type="number" step="0.5"
                          value={rateToPercent(optAssumptions.baseline_growth_rate)}
                          onChange={(e) => setOptAssumptions((a) => ({ ...a, baseline_growth_rate: percentToRate(e.target.value) }))}
                          className="w-full rounded border border-control-border bg-surface-sunken px-2 py-1.5 text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs text-text-muted">Cost inflation %/yr</label>
                        <input
                          type="number" step="0.5"
                          value={rateToPercent(optAssumptions.default_cost_inflation_rate)}
                          onChange={(e) => setOptAssumptions((a) => ({ ...a, default_cost_inflation_rate: percentToRate(e.target.value) }))}
                          className="w-full rounded border border-control-border bg-surface-sunken px-2 py-1.5 text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs text-text-muted">Default channel weight</label>
                        <input
                          type="number" step="0.1" min="0.01"
                          value={optAssumptions.default_channel_weight}
                          onChange={(e) => setOptAssumptions((a) => ({ ...a, default_channel_weight: parseFloat(e.target.value) || 1 }))}
                          className="w-full rounded border border-control-border bg-surface-sunken px-2 py-1.5 text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                        />
                        <p className="mt-1 text-xs text-text-muted">Used for channels without their own weight above.</p>
                      </div>
                      <label className="flex w-fit cursor-pointer items-center gap-2 text-xs text-text-secondary">
                        <Checkbox
                          checked={optAssumptions.adstock_carryover_enabled}
                          onToggle={() => setOptAssumptions((a) => ({ ...a, adstock_carryover_enabled: !a.adstock_carryover_enabled }))}
                        />
                        Model adstock carry-over
                      </label>
                    </div>
                  )}
                </div>
              </div>

              {/* Static footer — always visible, body above scrolls independently */}
              <div className="pt-4 mt-4 space-y-2 border-t border-line shrink-0">
                {optimizeMut.isError && (
                  <div className="rounded bg-critical/10 border border-critical/20 p-3">
                    <p className="text-xs font-medium text-critical mb-0.5">Optimization failed</p>
                    <p className="text-xs text-critical/80">
                      {(optimizeMut.error as any)?.response?.data?.detail
                        ?? 'Check that the model has valid response curves.'}
                    </p>
                  </div>
                )}

                <Button
                  className="w-full"
                  loading={optimizeMut.isPending}
                  onClick={() => optimizeMut.mutate()}
                  disabled={objective === 'maximize_kpi'
                    ? !totalBudget || parseFloat(totalBudget) <= 0
                    : !targetKpi || parseFloat(targetKpi) <= 0}
                >
                  <Play className="h-3.5 w-3.5" /> Run optimizer
                </Button>
                {(objective === 'maximize_kpi'
                  ? !totalBudget || parseFloat(totalBudget) <= 0
                  : !targetKpi || parseFloat(targetKpi) <= 0) && (
                  <p className="text-center text-xs text-text-muted">
                    {objective === 'maximize_kpi' ? 'Enter a total budget to enable' : 'Enter a target KPI to enable'}
                  </p>
                )}
              </div>
            </Card>

            {/* Results — same full height as config panel, scrolls when results appear */}
            <div className="lg:col-span-2 overflow-y-auto lg:h-full lg:min-h-0 space-y-4 pr-1">
              {optResult ? (
                <OptimizationResult
                  result={optResult}
                  onSaveAsScenario={async (name) => { await saveOptMut.mutateAsync({ name }) }}
                  saving={saveOptMut.isPending}
                />
              ) : baselineScenarioDetail ? (
                <ScenarioPreview scenario={baselineScenarioDetail} />
              ) : (
                <EmptyState
                  className="py-20"
                  icon={<Target className="h-10 w-10" />}
                  title="Configure and run optimizer"
                  description="SLSQP optimization with diminishing returns via Hill functions"
                />
              )}
            </div>
          </div>
        )}
      </div>

      <DiscardOptResultModal
        open={pendingBaselineId !== null}
        saving={saveOptMut.isPending}
        onCancel={() => setPendingBaselineId(null)}
        onDiscard={() => {
          setOptResult(null)
          setBaselineScenarioId(pendingBaselineId ?? '')
          if (!pendingBaselineId) setChannelConstraints({})
          setPendingBaselineId(null)
        }}
        onSaveAndSwitch={async (name) => {
          await saveOptMut.mutateAsync({ name })
          setOptResult(null)
          setBaselineScenarioId(pendingBaselineId ?? '')
          if (!pendingBaselineId) setChannelConstraints({})
          setPendingBaselineId(null)
        }}
      />

      <ScenarioDetailModal scenarioId={viewScenarioId} onClose={() => setViewScenarioId(null)} />

      <CreateScenarioModal
        open={showCreateScenario}
        onClose={() => setShowCreateScenario(false)}
        runId={activeRunId}
        runs={runs.map((r: { id: string; name: string }) => ({ id: r.id, name: r.name }))}
        onCreated={(createdRunId) => { if (createdRunId !== activeRunId) setRunId(createdRunId) }}
      />
    </div>
  )
}
