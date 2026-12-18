import { useState, useEffect, useRef, useMemo } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Upload, ChevronRight } from 'lucide-react'
import { forecastingApi, runsApi } from '@/lib/api'
import { Modal } from '@/components/ui/Modal'
import { Input } from '@/components/ui/Input'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Checkbox'
import type { ScenarioAssumptions, SpendEntry } from '../types'
import { loadLastAssumptions, percentToRate, rateToPercent, saveLastAssumptions } from '../assumptionsStorage'

interface CreateScenarioModalProps {
  open: boolean
  onClose: () => void
  runId: string
  runs: Array<{ id: string; name: string }>
  onCreated?: (runId: string) => void
}

export function CreateScenarioModal({ open, onClose, runId, runs, onCreated }: CreateScenarioModalProps) {
  const qc = useQueryClient()

  const [selectedRunId, setSelectedRunId] = useState(runId)
  const [scenarioName, setScenarioName] = useState('')
  const [scenarioDesc, setScenarioDesc] = useState('')
  const [nPeriods, setNPeriods] = useState('12')
  const [startDate, setStartDate] = useState('')
  const [spendEntries, setSpendEntries] = useState<SpendEntry[]>([])
  const [bulkPct, setBulkPct] = useState(100)
  const [channelSearch, setChannelSearch] = useState('')
  const [channelPage, setChannelPage] = useState(0)
  const [csvError, setCsvError] = useState('')
  const [csvDragOver, setCsvDragOver] = useState(false)
  const [expandedChannels, setExpandedChannels] = useState<Set<string>>(new Set())
  const [createWarning, setCreateWarning] = useState('')
  const [assumptions, setAssumptions] = useState<ScenarioAssumptions>(loadLastAssumptions)
  const csvInputRef = useRef<HTMLInputElement>(null)

  const setAssumption = <K extends keyof ScenarioAssumptions>(key: K, value: ScenarioAssumptions[K]) =>
    setAssumptions((a) => ({ ...a, [key]: value }))

  const updateEntry = (channelId: string, patch: Partial<SpendEntry>) => {
    setSpendEntries((prev) => prev.map((e) => (e.channel_id === channelId ? { ...e, ...patch } : e)))
  }
  const toggleExpanded = (channelId: string) => {
    setExpandedChannels((prev) => {
      const next = new Set(prev)
      if (next.has(channelId)) next.delete(channelId)
      else next.add(channelId)
      return next
    })
  }

  // Re-anchor the model selection to the page's active run each time the modal opens
  useEffect(() => {
    if (open) setSelectedRunId(runId || runs[0]?.id || '')
  }, [open, runId, runs])

  const { data: roiData } = useQuery({
    queryKey: ['roi-summary', selectedRunId],
    queryFn: () => runsApi.roiSummary(selectedRunId).then((r) => r.data),
    enabled: open && !!selectedRunId,
  })

  const channels: Array<{ channel_id: string; channel_name: string }> = roiData?.channel_roi ?? roiData?.channels ?? []
  const baselineSpend = useMemo<Record<string, number>>(() => {
    const map: Record<string, number> = {}
    for (const c of roiData?.response_curves ?? []) {
      map[c.channel_id] = c.current_spend_mean ?? 0
    }
    return map
  }, [roiData])

  // Switching models invalidates the previous spend plan — reseed from scratch
  useEffect(() => {
    setSpendEntries([])
    setBulkPct(100)
    setChannelSearch('')
    setChannelPage(0)
    setExpandedChannels(new Set())
  }, [selectedRunId])

  // Seed the spend-entry form from the selected run's channels once they load
  useEffect(() => {
    if (channels.length > 0 && spendEntries.length === 0) {
      setSpendEntries(
        channels.map((c) => ({
          channel_id: c.channel_id,
          channel_name: c.channel_name,
          spend: baselineSpend[c.channel_id] ?? 0,
        }))
      )
    }
  }, [channels, baselineSpend, spendEntries.length])

  const finishAfterCreate = () => {
    saveLastAssumptions(assumptions)
    setScenarioName('')
    setScenarioDesc('')
    setCreateWarning('')
    onCreated?.(selectedRunId)
    onClose()
  }

  const createScenarioMut = useMutation({
    mutationFn: () => {
      const n = parseInt(nPeriods) || 1
      return forecastingApi.createScenario(selectedRunId, {
        name: scenarioName,
        description: scenarioDesc,
        n_periods: n,
        start_date: startDate || undefined,
        assumptions,
        spend_plan: spendEntries.map((e) => {
          const entry: Record<string, unknown> = { channel_id: e.channel_id, spend_per_period: e.spend }
          if (e.scheduleOverride) {
            // An imported schedule set n_periods when it landed, but Periods
            // stays editable afterwards. Resample to the current n so the two
            // can never disagree — the backend rejects a mismatch with a raw
            // 422 that says nothing useful to the user.
            const src = e.scheduleOverride
            entry.spend_schedule =
              src.length === n
                ? src
                : Array.from({ length: n }, (_, i) => {
                    const pos = n === 1 ? 0 : (i / (n - 1)) * (src.length - 1)
                    const lo = Math.floor(pos)
                    const hi = Math.min(lo + 1, src.length - 1)
                    return src[lo] + (src[hi] - src[lo]) * (pos - lo)
                  })
          } else if (e.rampEnabled) {
            // Fall back to the flat spend for either end, matching what the
            // ramp inputs render — a half-filled ramp must still be sent,
            // never silently downgraded to a flat scenario.
            const from = e.startSpend ?? e.spend
            const to = e.endSpend ?? e.spend
            entry.spend_schedule = Array.from({ length: n }, (_, i) =>
              n === 1 ? to : from + (to - from) * (i / (n - 1))
            )
          }
          if (e.costInflationRate != null) entry.cost_inflation_rate = e.costInflationRate / 100
          if (e.weight != null) entry.weight = e.weight
          return entry
        }),
      })
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['scenarios', selectedRunId] })
      const result = res?.data?.result
      if (result?.long_horizon_warning) {
        setCreateWarning(result.long_horizon_warning)
      } else if (result?.baseline_method === 'flat') {
        setCreateWarning('Not enough history for trend + seasonality — this scenario uses a flat historical-average baseline instead.')
      } else {
        finishAfterCreate()
      }
    },
  })

  const CHAN_PAGE_SIZE = 8
  const filteredEntries = channelSearch
    ? spendEntries.filter(e => e.channel_name.toLowerCase().includes(channelSearch.toLowerCase()))
    : spendEntries
  const totalPages = Math.ceil(filteredEntries.length / CHAN_PAGE_SIZE)
  const safePage = Math.min(channelPage, Math.max(0, totalPages - 1))
  const pageEntries = filteredEntries.slice(safePage * CHAN_PAGE_SIZE, (safePage + 1) * CHAN_PAGE_SIZE)
  const weeklyTotal = spendEntries.reduce((s, e) => s + e.spend, 0)

  const parseCsv = (file: File) => {
    setCsvError('')
    const reader = new FileReader()
    reader.onload = (ev) => {
      const text = (ev.target?.result as string) ?? ''
      const lines = text.split(/\r?\n/).map(l => l.trim()).filter(Boolean)
      const dataLines = lines[0]?.toLowerCase().includes('channel') ? lines.slice(1) : lines

      // One numeric column after the name -> flat spend (unchanged behavior).
      // More than one -> an explicit per-period ramp/schedule for that channel;
      // all schedule rows must agree on length, which becomes the scenario's
      // n_periods.
      const flatParsed: Record<string, number> = {}
      const scheduleParsed: Record<string, number[]> = {}
      let scheduleLength: number | null = null
      let scheduleLengthMismatch = false

      for (const line of dataLines) {
        const cells = line.split(',').map(s => s.trim().replace(/"/g, ''))
        const name = cells[0]
        const values = cells.slice(1).map(parseFloat)
        if (!name || values.length === 0 || values.some(isNaN)) continue
        if (values.length === 1) {
          flatParsed[name.toLowerCase()] = values[0]
        } else {
          if (scheduleLength === null) scheduleLength = values.length
          else if (scheduleLength !== values.length) scheduleLengthMismatch = true
          scheduleParsed[name.toLowerCase()] = values
        }
      }

      if (Object.keys(flatParsed).length === 0 && Object.keys(scheduleParsed).length === 0) {
        setCsvError('No valid rows found')
        return
      }
      if (scheduleLengthMismatch) {
        setCsvError('Ramp rows must all have the same number of periods')
        return
      }
      if (scheduleLength) setNPeriods(String(scheduleLength))

      setSpendEntries(prev => prev.map(e => {
        const key = e.channel_name.toLowerCase()
        if (key in scheduleParsed) {
          const schedule = scheduleParsed[key]
          return { ...e, spend: schedule[0], rampEnabled: false, scheduleOverride: schedule }
        }
        if (key in flatParsed) {
          return { ...e, spend: flatParsed[key], scheduleOverride: undefined }
        }
        return e
      }))
      setBulkPct(0)
    }
    reader.readAsText(file)
  }

  const closeModal = () => {
    // A warning on screen means the scenario was already created. Dismissing
    // the modal any other way (X, Cancel, backdrop) must still notify the
    // parent, or the new scenario won't appear in the list until a reload.
    if (createWarning) {
      finishAfterCreate()
      return
    }
    setCsvError('')
    setChannelSearch('')
    setChannelPage(0)
    setBulkPct(100)
    setExpandedChannels(new Set())
    setStartDate('')
    onClose()
  }

  return (
    <Modal
      open={open}
      onClose={closeModal}
      title="New Scenario"
      className="max-w-2xl"
      footer={
        <div className="flex w-full items-center justify-between">
          <p className="text-xs text-text-muted">
            <span data-numeric className="text-text font-mono">${weeklyTotal.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>/wk
            {' · '}
            <span data-numeric className="text-text font-mono">${(weeklyTotal * parseInt(nPeriods || '1')).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span> over {nPeriods}w
          </p>
          <div className="flex gap-2">
            <Button variant="secondary" onClick={closeModal}>Cancel</Button>
            <Button
              loading={createScenarioMut.isPending}
              // The scenario is already created once a warning is showing —
              // the banner is an acknowledgement step, not a retry prompt.
              // Leaving this enabled let a second click create a duplicate.
              disabled={!selectedRunId || !scenarioName.trim() || spendEntries.length === 0 || !!createWarning}
              onClick={() => createScenarioMut.mutate()}
            >
              Create scenario
            </Button>
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        {createWarning && (
          <div className="flex items-center justify-between gap-3 rounded border border-warning/40 bg-[var(--warning-soft)] px-3 py-2 text-xs text-warning">
            <span>{createWarning}</span>
            <Button variant="secondary" onClick={finishAfterCreate}>Got it</Button>
          </div>
        )}

        {/* Model selection — which trained run this scenario simulates against */}
        {runs.length > 1 ? (
          <Select
            label="Model"
            value={selectedRunId}
            onChange={setSelectedRunId}
            options={runs.map((r) => ({ value: r.id, label: r.name }))}
          />
        ) : (
          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary">Model</label>
            <div className="rounded border border-line bg-surface-sunken px-3 py-2 text-sm text-text">
              {runs[0]?.name ?? '—'}
            </div>
          </div>
        )}

        {/* Name + periods */}
        <div className="grid grid-cols-2 gap-3">
          <Input label="Name" placeholder="e.g. Conservative Q1 2025" value={scenarioName} onChange={(e) => setScenarioName(e.target.value)} />
          <Input label="Periods (weeks)" type="number" min="1" max="520" value={nPeriods} onChange={(e) => setNPeriods(e.target.value)} />
        </div>
        <Input label="Description (optional)" placeholder="Brief notes about this scenario" value={scenarioDesc} onChange={(e) => setScenarioDesc(e.target.value)} />

        <div>
          <Input label="Start date (optional)" type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
          <p className="mt-1 text-xs text-text-muted">
            Defaults to the period right after your model's historical data ends.
          </p>
        </div>

        {/* Scenario assumptions — belong to THIS scenario, not an account-wide
            profile, so results stay reproducible and comparable across scenarios */}
        <div className="rounded border border-line bg-surface-sunken px-4 py-3 space-y-3">
          <p className="text-xs font-medium text-text-secondary">Scenario assumptions</p>

          <div>
            <Select
              label="Baseline"
              value={assumptions.baseline_method}
              onChange={(v) => setAssumption('baseline_method', v as 'auto' | 'flat')}
              options={[
                { value: 'auto', label: 'Auto (trend + seasonality)' },
                { value: 'flat', label: 'Flat historical average' },
              ]}
            />
          </div>

          <div>
            <Input
              label="Organic/macro growth %/yr"
              type="number" step="0.5"
              value={rateToPercent(assumptions.baseline_growth_rate)}
              onChange={(e) => setAssumption('baseline_growth_rate', percentToRate(e.target.value))}
            />
            <p className="mt-1 text-xs text-text-muted">Non-media baseline growth, independent of the fitted trend.</p>
          </div>

          <div>
            <Input
              label="Default cost/price inflation %/yr"
              type="number" step="0.5"
              value={rateToPercent(assumptions.default_cost_inflation_rate)}
              onChange={(e) => setAssumption('default_cost_inflation_rate', percentToRate(e.target.value))}
            />
            <p className="mt-1 text-xs text-text-muted">Applies unless a channel sets its own below.</p>
          </div>

          <div>
            <Input
              label="Default channel weight"
              type="number" step="0.1" min="0.01"
              value={assumptions.default_channel_weight}
              onChange={(e) => setAssumption('default_channel_weight', parseFloat(e.target.value) || 1)}
            />
            <p className="mt-1 text-xs text-text-muted">Used when optimizing budget, not in this simulation.</p>
          </div>

          <label className="flex w-fit cursor-pointer items-center gap-2 text-xs text-text-secondary">
            <Checkbox
              checked={assumptions.adstock_carryover_enabled}
              onToggle={() => setAssumption('adstock_carryover_enabled', !assumptions.adstock_carryover_enabled)}
            />
            Model adstock carry-over between periods
          </label>
        </div>

        {/* CSV drop zone */}
        <div>
          <input ref={csvInputRef} type="file" accept=".csv" className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) parseCsv(f); e.target.value = '' }} />
          <div
            onDragOver={(e) => { e.preventDefault(); setCsvDragOver(true) }}
            onDragLeave={() => setCsvDragOver(false)}
            onDrop={(e) => { e.preventDefault(); setCsvDragOver(false); const f = e.dataTransfer.files[0]; if (f) parseCsv(f) }}
            onClick={() => csvInputRef.current?.click()}
            className={`flex cursor-pointer items-center justify-between rounded border border-dashed px-4 py-3 transition-colors duration-[180ms] ease-instrument
              ${csvDragOver ? 'border-accent bg-accent/10' : 'border-line hover:border-line-strong hover:bg-surface-2'}`}
          >
            <div className="flex items-center gap-3">
              <Upload className="h-4 w-4 text-text-muted shrink-0" />
              <div>
                <p className="text-sm text-text-secondary">Import from CSV</p>
                <p className="text-xs text-text-muted">
                  <code>channel_name, spend_per_period</code> — or add more spend columns for a per-period ramp
                </p>
              </div>
            </div>
            <span className="text-xs text-accent">Browse</span>
          </div>
          {csvError && <p className="mt-1 text-xs text-critical">{csvError}</p>}
        </div>

        {/* Bulk adjustment slider */}
        <div className="rounded border border-line bg-surface-sunken px-4 py-3 space-y-2">
          <div className="flex items-center justify-between">
            <label className="text-xs font-medium text-text-secondary">Bulk adjustment — all channels</label>
            <div className="flex items-center gap-2">
              <span className={`text-sm font-mono font-medium ${bulkPct > 100 ? 'text-good' : bulkPct < 100 ? 'text-critical' : 'text-text-muted'}`}>
                {bulkPct}% of baseline
              </span>
              {bulkPct !== 100 && (
                <button type="button" className="text-xs text-text-muted hover:text-text-secondary"
                  onClick={() => { setBulkPct(100); setSpendEntries(prev => prev.map(e => ({ ...e, spend: Math.round(baselineSpend[e.channel_id] ?? 0) }))) }}>
                  Reset
                </button>
              )}
            </div>
          </div>
          <input
            type="range" min="0" max="200" step="5"
            value={bulkPct}
            onChange={(e) => {
              const pct = parseInt(e.target.value)
              setBulkPct(pct)
              setSpendEntries(prev => prev.map(en => ({ ...en, spend: Math.round((baselineSpend[en.channel_id] ?? 0) * (pct / 100)) })))
            }}
            className="w-full h-1.5 rounded-full appearance-none bg-line cursor-pointer
              [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:h-4 [&::-webkit-slider-thumb]:w-4
              [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-accent
              [&::-webkit-slider-thumb]:border-2 [&::-webkit-slider-thumb]:border-surface-1
              [&::-moz-range-thumb]:h-4 [&::-moz-range-thumb]:w-4 [&::-moz-range-thumb]:rounded-full
              [&::-moz-range-thumb]:bg-accent [&::-moz-range-thumb]:border-none"
          />
          <div className="flex justify-between text-xs text-text-muted">
            <span>0%</span><span>100% (current)</span><span>200%</span>
          </div>
        </div>

        {/* Channel search */}
        {spendEntries.length > 8 && (
          <div className="relative">
            <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-text-muted">
              <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" /></svg>
            </span>
            <input data-filter type="text" placeholder="Filter channels…" value={channelSearch}
              onChange={(e) => { setChannelSearch(e.target.value); setChannelPage(0) }}
              className="w-full rounded border border-control-border bg-surface-1 pl-8 pr-3 py-1.5 text-sm text-text placeholder:text-text-muted"/>
          </div>
        )}

        {/* Channel table */}
        <div>
          <div className="grid grid-cols-[1fr_110px_140px_56px] gap-x-3 px-2 pb-1.5 border-b border-surface-3">
            <span className="text-[11px] font-mono font-medium text-text-muted uppercase tracking-wide">Channel</span>
            <span className="text-[11px] font-mono font-medium text-text-muted uppercase tracking-wide text-right">Baseline/wk</span>
            <span className="text-[11px] font-mono font-medium text-text-muted uppercase tracking-wide text-right">New spend/wk</span>
            <span className="text-[11px] font-mono font-medium text-text-muted uppercase tracking-wide text-right">Δ</span>
          </div>
          <div className="space-y-0.5 mt-1">
            {pageEntries.length === 0 ? (
              <p className="py-4 text-center text-xs text-text-muted">No channels match "{channelSearch}"</p>
            ) : pageEntries.map((entry) => {
              const globalIdx = spendEntries.findIndex(e => e.channel_id === entry.channel_id)
              const base = baselineSpend[entry.channel_id] ?? 0
              const delta = base > 0 ? ((entry.spend - base) / base) * 100 : null
              const deltaColor = delta === null ? 'text-text-muted' : delta > 0 ? 'text-good' : delta < 0 ? 'text-critical' : 'text-text-muted'
              const isExpanded = expandedChannels.has(entry.channel_id)
              return (
                <div key={entry.channel_id}>
                  <div className="grid grid-cols-[1fr_110px_140px_56px] items-center gap-x-3 rounded px-2 py-1.5 hover:bg-surface-2 transition-colors duration-[180ms] ease-instrument">
                    <button
                      type="button"
                      onClick={() => toggleExpanded(entry.channel_id)}
                      className="flex min-w-0 items-center gap-1 text-left"
                      title="Advanced: cost inflation, weight, ramp"
                    >
                      <ChevronRight className={`h-3 w-3 shrink-0 text-text-muted transition-transform duration-[280ms] ease-instrument ${isExpanded ? 'rotate-90' : ''}`} />
                      <span className="truncate text-sm text-text">{entry.channel_name}</span>
                      {entry.scheduleOverride && (
                        <span className="shrink-0 rounded bg-accent/20 px-1 py-px text-[11px] font-mono font-medium text-accent">
                          ramp ({entry.scheduleOverride.length}w)
                        </span>
                      )}
                    </button>
                    <span className="text-right text-sm font-mono text-text-muted">
                      {base > 0 ? `$${base.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : '—'}
                    </span>
                    <div className="relative">
                      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xs text-text-muted">$</span>
                      <input
                        type="number" min="0" step="100"
                        value={entry.spend === 0 ? '' : entry.spend}
                        placeholder="0"
                        onChange={(e) => {
                          if (globalIdx < 0) return
                          const updated = [...spendEntries]
                          updated[globalIdx] = { ...updated[globalIdx], spend: parseFloat(e.target.value) || 0, scheduleOverride: undefined }
                          setSpendEntries(updated)
                          setBulkPct(100)
                        }}
                        className="w-full rounded border border-control-border bg-surface-1 pl-6 pr-3 py-1.5 text-right text-sm text-text font-mono
                             focus-visible:border-accent
                          [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                      />
                    </div>
                    <span className={`text-right text-xs font-mono ${deltaColor}`}>
                      {delta === null ? '—' : `${delta >= 0 ? '+' : ''}${delta.toFixed(0)}%`}
                    </span>
                  </div>

                  {isExpanded && (
                    <div className="ml-5 mb-1.5 rounded border border-surface-3 bg-surface-sunken px-3 py-2.5 space-y-2">
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="text-xs text-text-muted">Cost/price inflation %/yr</label>
                          <input
                            type="number" step="0.5"
                            placeholder={`${(assumptions.default_cost_inflation_rate * 100).toFixed(1)} (scenario default)`}
                            value={entry.costInflationRate ?? ''}
                            onChange={(e) => updateEntry(entry.channel_id, {
                              costInflationRate: e.target.value === '' ? undefined : parseFloat(e.target.value),
                            })}
                            className="mt-1 w-full rounded border border-control-border bg-surface-1 px-2 py-1.5 text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                          />
                        </div>
                        <div>
                          <label className="text-xs text-text-muted">Strategic weight</label>
                          <input
                            type="number" step="0.1" min="0.01"
                            placeholder={`${assumptions.default_channel_weight} (scenario default)`}
                            value={entry.weight ?? ''}
                            onChange={(e) => updateEntry(entry.channel_id, {
                              weight: e.target.value === '' ? undefined : parseFloat(e.target.value),
                            })}
                            className="mt-1 w-full rounded border border-control-border bg-surface-1 px-2 py-1.5 text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                          />
                        </div>
                      </div>

                      <label className="flex w-fit cursor-pointer items-center gap-2 text-xs text-text-secondary">
                        <Checkbox
                          checked={!!entry.rampEnabled}
                          onToggle={() => {
                            const enabling = !entry.rampEnabled
                            updateEntry(entry.channel_id, {
                              rampEnabled: enabling,
                              scheduleOverride: undefined,
                              // Seed both ends from the flat value so what the
                              // inputs display is actually in state. Without
                              // this, editing only one end left the other
                              // undefined and the ramp was silently dropped.
                              ...(enabling
                                ? {
                                    startSpend: entry.startSpend ?? entry.spend,
                                    endSpend: entry.endSpend ?? entry.spend,
                                  }
                                : {}),
                            })
                          }}
                        />
                        Ramp spend over the horizon instead of a flat weekly amount
                      </label>

                      {entry.rampEnabled && (
                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <label className="text-xs text-text-muted">Start spend/wk</label>
                            <input
                              type="number" min="0" step="100"
                              value={entry.startSpend ?? entry.spend}
                              onChange={(e) => updateEntry(entry.channel_id, { startSpend: parseFloat(e.target.value) || 0 })}
                              className="mt-1 w-full rounded border border-control-border bg-surface-1 px-2 py-1.5 text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                            />
                          </div>
                          <div>
                            <label className="text-xs text-text-muted">End spend/wk</label>
                            <input
                              type="number" min="0" step="100"
                              value={entry.endSpend ?? entry.spend}
                              onChange={(e) => updateEntry(entry.channel_id, { endSpend: parseFloat(e.target.value) || 0 })}
                              className="mt-1 w-full rounded border border-control-border bg-surface-1 px-2 py-1.5 text-xs text-text font-mono [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none"
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>

          {/* Pagination */}
          {totalPages > 1 && (
            <div className="flex items-center justify-between mt-3 pt-2 border-t border-surface-3">
              <span className="text-xs text-text-muted">Page {safePage + 1} of {totalPages}</span>
              <div className="flex gap-1">
                <button disabled={safePage === 0} onClick={() => setChannelPage(safePage - 1)}
                  className="px-2 py-1 rounded text-xs text-text-muted border border-line disabled:opacity-30 hover:border-line-strong hover:text-text disabled:cursor-not-allowed transition-colors duration-[180ms] ease-instrument">
                  ← Prev
                </button>
                <button disabled={safePage >= totalPages - 1} onClick={() => setChannelPage(safePage + 1)}
                  className="px-2 py-1 rounded text-xs text-text-muted border border-line disabled:opacity-30 hover:border-line-strong hover:text-text disabled:cursor-not-allowed transition-colors duration-[180ms] ease-instrument">
                  Next →
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </Modal>
  )
}
