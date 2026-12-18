import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { runsApi, datasetsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'
import { Select } from '@/components/ui/Select'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Modal } from '@/components/ui/Modal'
import { CheckboxIndicator } from '@/components/ui/Checkbox'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { MEDIA_TYPE_HINTS, PROFILES } from '../constants'
import { AccordionSection } from '../components/AccordionSection'
import { SubHeader } from '../components/SubHeader'
import { Row } from '../components/Row'
import { SliderRow } from '../components/SliderRow'
import { Stepper } from '../components/Stepper'
import type { ChannelOverride, ProfileId } from '../types'

interface CreateRunModalProps {
  open: boolean
  onClose: () => void
  projectId: string
}

/** `lag(periods=2)` — the lineage a derived channel is only interpretable with. */
function describeTransform(t?: { type: string; params?: Record<string, number> }): string {
  if (!t) return 'derived'
  const args = Object.entries(t.params ?? {})
    .map(([k, v]) => `${k === 'alpha' ? 'α' : k}=${v}`)
    .join(', ')
  return args ? `${t.type}(${args})` : t.type
}

export function CreateRunModal({ open, onClose, projectId }: CreateRunModalProps) {
  const qc = useQueryClient()

  const [name, setName] = useState('')
  const [datasetId, setDatasetId] = useState('')
  const [profile, setProfile] = useState<ProfileId>('default')

  const [showMcmc, setShowMcmc] = useState(false)
  const [showPriors, setShowPriors] = useState(false)
  const [showChannelPriors, setShowChannelPriors] = useState(false)
  const [showControls, setShowControls] = useState(false)
  const [controlSearch, setControlSearch] = useState('')
  const [controlPage, setControlPage] = useState(0)

  // MCMC
  const [numChains, setNumChains] = useState(4)
  const [numSamples, setNumSamples] = useState(1000)
  const [numWarmup, setNumWarmup] = useState(500)
  const [targetAccept, setTargetAccept] = useState(0.80)
  const [maxTreeDepth, setMaxTreeDepth] = useState(10)
  const [seed, setSeed] = useState(42)

  // Default channel prior
  const [adstockAlpha, setAdstockAlpha] = useState(0.5)
  const [adstockMaxLag, setAdstockMaxLag] = useState(8)
  const [satEc, setSatEc] = useState(0.5)
  const [satSlope, setSatSlope] = useState(1.0)
  const [roiMean, setRoiMean] = useState(1.0)
  const [roiStd, setRoiStd] = useState(1.0)
  const [baselineStd, setBaselineStd] = useState(0.10)
  const [trendStd, setTrendStd] = useState(0.05)

  const [channelOverrides, setChannelOverrides] = useState<Record<string, ChannelOverride>>({})
  /** Derived channels ticked for this run. A plain Set, not a ChannelOverride:
   *  a control has no adstock, no saturation and no ROI prior to override. */
  const [derivedControls, setDerivedControls] = useState<Set<string>>(new Set())
  const [createError, setCreateError] = useState('')

  const { data: datasets } = useQuery({
    queryKey: ['datasets', projectId],
    queryFn: () => datasetsApi.list(projectId).then((r) => r.data),
  })

  const { data: channelsData, isLoading: channelsLoading } = useQuery({
    queryKey: ['channels-for-run', datasetId],
    queryFn: () => datasetsApi.channels(datasetId).then((r) => r.data),
    enabled: !!datasetId,
  })

  const allChannels: any[] = channelsData?.channels ?? channelsData ?? []

  const trainableChannels: { id: string; name: string }[] =
    allChannels.filter((c: any) => !c.is_derived && c.is_active !== false)

  // Derived channels enter a run as CONTROL regressors, never as media: no
  // transform preserves spend units, and a transformed series in the media slot
  // would have the budget optimiser allocating real money against, say,
  // adstocked units. Controls get no ROI, no response curve and no place in the
  // optimiser -- which is why they are listed apart from the media channels
  // rather than as another checkbox among them.
  //
  // `is_active` is the dataset-level gate (the eye toggle in the dataset view);
  // ticking one here sets the run-level `include`. Both must hold, exactly as
  // they do for a real media channel.
  const derivedChannels: any[] = allChannels.filter(
    (c: any) => c.is_derived && c.is_active !== false,
  )
  const inactiveDerivedCount = allChannels.filter(
    (c: any) => c.is_derived && c.is_active === false,
  ).length

  const filteredDerived = derivedChannels.filter((c: any) =>
    c.name.toLowerCase().includes(controlSearch.trim().toLowerCase()),
  )
  // Select-all acts on the *filtered* set, so searching then clicking it does
  // what it looks like it does rather than quietly including hidden rows.
  const allControlsInView =
    filteredDerived.length > 0 && filteredDerived.every((c: any) => derivedControls.has(c.id))

  function toggleAllControlsInView() {
    setDerivedControls((prev) => {
      const next = new Set(prev)
      if (allControlsInView) filteredDerived.forEach((c: any) => next.delete(c.id))
      else filteredDerived.forEach((c: any) => next.add(c.id))
      return next
    })
  }

  // Select-all deliberately acts on the whole filtered set, not just the visible
  // page — "Select all" that quietly meant "select this page" would be a trap.
  // The label says "shown" when a filter is narrowing things.
  const CONTROLS_PAGE_SIZE = 6
  const controlPageCount = Math.max(1, Math.ceil(filteredDerived.length / CONTROLS_PAGE_SIZE))
  const safeControlPage = Math.min(controlPage, controlPageCount - 1)
  const pagedDerived = filteredDerived.slice(
    safeControlPage * CONTROLS_PAGE_SIZE,
    (safeControlPage + 1) * CONTROLS_PAGE_SIZE,
  )

  function applyProfile(p: ProfileId) {
    const preset = PROFILES.find((x) => x.id === p)!
    setProfile(p)
    setNumChains(preset.chains); setNumSamples(preset.samples); setNumWarmup(preset.warmup)
    setTargetAccept(preset.targetAccept); setMaxTreeDepth(preset.treeDepth)
    setAdstockAlpha(preset.chAlpha); setAdstockMaxLag(preset.chMaxLag)
    setSatEc(preset.chEc); setSatSlope(preset.chSlope)
  }

  function toggleDerivedControl(chId: string) {
    setDerivedControls((prev) => {
      const next = new Set(prev)
      if (next.has(chId)) next.delete(chId)
      else next.add(chId)
      return next
    })
  }

  function toggleChannelOverride(chId: string) {
    setChannelOverrides((prev) => {
      const ex = prev[chId]
      if (ex?.enabled) return { ...prev, [chId]: { ...ex, enabled: false } }
      return {
        ...prev,
        [chId]: ex ? { ...ex, enabled: true }
          : { enabled: true, mediaType: '', adstockAlpha, adstockMaxLag, satEc, satSlope, roiMean, roiStd, include: true },
      }
    })
  }

  function applyMediaType(chId: string, type: string) {
    const hint = MEDIA_TYPE_HINTS[type]
    if (!hint) return
    setChannelOverrides((prev) => ({
      ...prev,
      [chId]: {
        ...prev[chId],
        mediaType: type,
        adstockAlpha: hint.alpha,
        adstockMaxLag: hint.maxLag,
        satEc: hint.ec,
        satSlope: hint.slope,
      },
    }))
  }

  function setChannelField<K extends keyof ChannelOverride>(chId: string, field: K, val: ChannelOverride[K]) {
    setChannelOverrides((prev) => ({ ...prev, [chId]: { ...prev[chId], [field]: val } }))
  }

  function resetModal() {
    setName(''); setDatasetId('')
    setShowMcmc(false); setShowPriors(false); setShowChannelPriors(false)
    setChannelOverrides({}); setDerivedControls(new Set()); setControlSearch(''); setControlPage(0)
    applyProfile('default')
    setRoiMean(1.0); setRoiStd(1.0); setBaselineStd(0.10); setTrendStd(0.05)
    setCreateError('')
  }

  function buildConfig() {
    const channelPriors: Record<string, object> = {}
    for (const [chId, ov] of Object.entries(channelOverrides)) {
      if (ov.enabled) {
        channelPriors[chId] = {
          adstock: { alpha: ov.adstockAlpha, max_lag: ov.adstockMaxLag },
          saturation: { ec: ov.satEc, slope: ov.satSlope },
          roi_prior_mean: ov.roiMean, roi_prior_std: ov.roiStd, include: ov.include,
        }
      }
    }
    // A derived control needs only `include`. Emitting adstock, saturation or an
    // ROI prior for it would be meaningless config that a future reader of the
    // stored run would have to work out was never used -- controls get none of
    // those. Inclusion must be explicit: `include` is absent-means-true for real
    // media, so a stored config replayed by start_fitting / iterate_run must say
    // so outright or the channel silently joins every re-fit.
    for (const chId of derivedControls) {
      channelPriors[chId] = { include: true }
    }

    return {
      profile,
      mcmc: { num_chains: numChains, num_samples: numSamples, num_warmup: numWarmup, target_accept_prob: targetAccept, max_tree_depth: maxTreeDepth, seed },
      channel_priors: Object.keys(channelPriors).length > 0 ? channelPriors : undefined,
      default_channel_prior: {
        adstock: { alpha: adstockAlpha, max_lag: adstockMaxLag },
        saturation: { ec: satEc, slope: satSlope },
        roi_prior_mean: roiMean, roi_prior_std: roiStd,
      },
      baseline_prior_std: baselineStd,
      trend_prior_std: trendStd,
    }
  }

  const createMut = useMutation({
    mutationFn: () => runsApi.create(projectId, { name, dataset_id: datasetId, auto_fit: true, config: buildConfig() }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', projectId] })
      resetModal()
      onClose()
    },
    onError: (err: unknown) => {
      setCreateError(getErrorMessage(err, 'Failed to create run. Please try again.'))
    },
  })

  const dsList: { id: string; name: string }[] = datasets?.datasets ?? datasets ?? []
  const selectedProfileDef = PROFILES.find((p) => p.id === profile)!
  const overrideCount = Object.values(channelOverrides).filter((o) => o.enabled).length

  // Prior validation warnings
  const warnRoiStd = roiStd > 2.0 ? 'Prior std > 2.0 is nearly flat — posterior ROI will be almost entirely data-driven. Use a narrower prior for channels with limited spend variation.' : undefined
  const warnBaselineStd = baselineStd > 0.25 ? 'Baseline std > 0.25 may let the intercept absorb media credit. Use a tighter prior if you trust your dataset coverage.' : undefined
  const warnSlope = satSlope > 1.0 ? "Meridian's own shipped default fixes Hill slope at exactly 1.0 (concave only) — values above 1.0 will be silently capped for the Meridian engine. Only the MAP+Laplace fallback honors S-shaped (>1.0) curves." : undefined
  const warmupRatio = numWarmup / numSamples
  const warnWarmup = warmupRatio < 0.4 ? `Warmup/samples ratio = ${warmupRatio.toFixed(2)}. NUTS best practice is ≥ 0.5. Low warmup risks poor step-size adaptation.` : undefined

  const datasetOptions = [
    { value: '', label: 'Select a dataset…' },
    ...dsList.map((ds) => ({ value: ds.id, label: ds.name })),
  ]

  function handleClose() {
    resetModal()
    onClose()
  }

  return (
    <Modal open={open} onClose={handleClose}
      title="New Model Run" className="max-w-2xl"
      footer={
        <div className="flex w-full flex-col gap-2">
          <ErrorBanner message={createError} />
          <div className="flex items-center justify-end gap-2">
            <Button variant="secondary" onClick={handleClose}>Cancel</Button>
            <Button loading={createMut.isPending} disabled={!name.trim() || !datasetId} onClick={() => createMut.mutate()}>
              Start training
            </Button>
          </div>
        </div>
      }>
      <div className="space-y-5">

        <Input label="Run name" placeholder="e.g. Baseline Model v1" value={name} onChange={(e) => setName(e.target.value)} />

        <Select label="Dataset" value={datasetId} onChange={setDatasetId} options={datasetOptions} placeholder="Select a dataset…" />

        {/* Profile cards */}
        <div className="space-y-2">
          <label className="text-xs font-medium text-text-secondary">Training profile</label>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {PROFILES.map((p) => {
              const Icon = p.icon; const active = profile === p.id
              return (
                <button key={p.id} type="button" onClick={() => applyProfile(p.id)}
                  className={cn('flex flex-col items-start gap-1 rounded border p-3 text-left transition-[opacity,background-color,border-color,color] duration-[180ms] ease-instrument', active ? `${p.border} ${p.bg}` : 'border-line hover:border-line-strong')}>
                  <div className="flex items-center gap-1.5">
                    <Icon className={cn('h-3.5 w-3.5', active ? p.color : 'text-text-muted')} />
                    <span className={cn('text-xs font-semibold', active ? p.color : 'text-text-secondary')}>{p.label}</span>
                  </div>
                  <p className="text-xs text-text-muted">{p.chains}ch × {p.samples}s</p>
                  <p className={cn('text-xs font-medium', active ? p.color : 'text-text-muted')}>{p.time}</p>
                </button>
              )
            })}
          </div>
          <p className="text-xs leading-relaxed text-text-muted">{selectedProfileDef.detail}</p>
          <p className="text-xs text-text-muted">{selectedProfileDef.when}</p>
        </div>

        {/* MCMC Settings */}
        <AccordionSection title="MCMC Settings" badge="override profile defaults" open={showMcmc} onToggle={() => setShowMcmc((v) => !v)}>
          <Row label="Chains"
            desc="Number of independent Markov chains. R̂ convergence is computed across chains — minimum 4 recommended for reliable diagnostics.">
            <Stepper value={numChains} min={1} max={16} onChange={setNumChains} />
          </Row>
          <Row label="Samples / chain"
            desc="Posterior draws collected per chain after warmup. Total effective sample size ≈ chains × samples × ESS ratio.">
            <Stepper value={numSamples} min={100} max={10000} step={100} onChange={setNumSamples} />
          </Row>
          <Row label="Warmup iterations"
            desc={`Adaptation-phase draws used to tune step size and mass matrix, then discarded. Warmup/samples = ${warmupRatio.toFixed(2)} (target ≥ 0.50).`}
            warn={warnWarmup}>
            <Stepper value={numWarmup} min={50} max={5000} step={50} onChange={setNumWarmup} />
          </Row>
          <Row label="Max tree depth"
            desc="Maximum NUTS leapfrog tree depth (2ᴺ steps per proposal). Increase to 12–15 only if post-training diagnostics show max_treedepth warnings.">
            <Stepper value={maxTreeDepth} min={5} max={15} onChange={setMaxTreeDepth} />
          </Row>
          <Row label="Seed"
            desc="RNG seed for full reproducibility. Fix this when comparing two configurations side-by-side to isolate the effect of a single parameter change.">
            <Stepper value={seed} min={0} max={9999} onChange={setSeed} />
          </Row>
          <SliderRow label="Target acceptance rate"
            desc="Desired HMC acceptance probability. Higher values force smaller step sizes — raise to 0.90+ if post-training diagnostics report divergences."
            value={targetAccept} min={0.50} max={0.99} step={0.01} fmt={(v) => v.toFixed(2)} onChange={setTargetAccept} />
        </AccordionSection>

        {/* Channel Prior Defaults */}
        <AccordionSection title="Channel Prior Defaults" badge="applied to all channels" open={showPriors} onToggle={() => setShowPriors((v) => !v)}>
          <SubHeader>Adstock — carry-over decay</SubHeader>
          <SliderRow label="Decay rate α"
            desc="Geometric adstock decay per period. Carryover after n periods = αⁿ × current impression weight. TV/OOH: 0.6–0.9. Paid search/display: 0.1–0.3."
            value={adstockAlpha} min={0} max={0.99} step={0.01} fmt={(v) => v.toFixed(2)} onChange={setAdstockAlpha} />
          <Row label="Max lag (periods)"
            desc="Truncation window for the adstock kernel. TV: 13–26 weeks. Digital: 2–8 weeks.">
            <Stepper value={adstockMaxLag} min={1} max={52} onChange={setAdstockMaxLag} />
          </Row>
          <SubHeader>Saturation — Hill function</SubHeader>
          <SliderRow label="EC — half-saturation point"
            desc="Hill function EC₅₀ as a fraction of mean channel spend. At EC spend, the channel operates at 50% of its maximum response."
            value={satEc} min={0.05} max={1.0} step={0.01} fmt={(v) => v.toFixed(2)} onChange={setSatEc} />
          <SliderRow label="Slope k (Hill exponent)"
            desc="Hill function shape parameter. k=1 → strictly concave (Meridian's own default). k>1 → S-shaped response, only honored by the MAP+Laplace fallback."
            value={satSlope} min={0.3} max={3.0} step={0.1} fmt={(v) => v.toFixed(1)} onChange={setSatSlope}
            warn={warnSlope} />
          <SubHeader>ROI prior</SubHeader>
          <Row label="Prior mean"
            desc="Weakly informative prior mode on channel ROI (revenue per spend unit). 1.0 = break-even prior.">
            <Stepper value={roiMean} min={0.1} max={10.0} step={0.1} onChange={(v) => setRoiMean(parseFloat(v.toFixed(1)))} />
          </Row>
          <Row label="Prior std"
            desc="Prior uncertainty on ROI. Narrower → regularises toward the prior mean, preventing unrealistic estimates on sparse channels."
            warn={warnRoiStd}>
            <Stepper value={roiStd} min={0.1} max={3.0} step={0.1} onChange={(v) => setRoiStd(parseFloat(v.toFixed(1)))} />
          </Row>
          <SubHeader>Model-level constraints</SubHeader>
          <SliderRow label="Baseline prior σ"
            desc="Prior std on the time-varying intercept (organic demand, brand equity, seasonality). Keep tight to prevent baseline from absorbing media credit."
            value={baselineStd} min={0.01} max={0.5} step={0.01} fmt={(v) => v.toFixed(2)} onChange={setBaselineStd}
            warn={warnBaselineStd} />
          <SliderRow label="Trend prior σ"
            desc="Prior std on the linear trend component. 0.05 = near-flat trend. Increase for structurally growing or declining categories."
            value={trendStd} min={0.01} max={0.3} step={0.01} fmt={(v) => v.toFixed(2)} onChange={setTrendStd} />
        </AccordionSection>

        {/* Per-Channel Prior Overrides */}
        <AccordionSection
          title="Per-Channel Prior Overrides"
          badge={overrideCount > 0 ? `${overrideCount} overridden` : 'optional'}
          open={showChannelPriors}
          onToggle={() => setShowChannelPriors((v) => !v)}>
          <div className="px-4 py-3">
            <p className="text-xs leading-relaxed text-text-muted">
              Channel-specific priors override the global defaults. Select a media type to apply industry-calibrated adstock and saturation priors, then fine-tune as needed.
            </p>
          </div>
          {!datasetId ? (
            <div className="px-4 pb-3"><p className="text-xs text-text-muted">Select a dataset above to configure per-channel priors.</p></div>
          ) : channelsLoading ? (
            <div className="px-4 pb-3"><p className="text-xs text-text-muted">Loading channels…</p></div>
          ) : trainableChannels.length === 0 ? (
            <div className="px-4 pb-3"><p className="text-xs text-text-muted">No active source channels found in this dataset.</p></div>
          ) : (
            <div className="divide-y divide-surface-2">
              {trainableChannels.map((ch) => {
                const ov = channelOverrides[ch.id]
                const isActive = ov?.enabled ?? false
                return (
                  <div key={ch.id}>
                    <button type="button" onClick={() => toggleChannelOverride(ch.id)}
                      className={cn('flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors duration-[180ms] ease-instrument', isActive ? 'bg-accent/5' : 'hover:bg-surface-2')}>
                      <CheckboxIndicator checked={isActive} />
                      <span className={cn('flex-1 truncate text-xs font-medium', isActive ? 'text-accent' : 'text-text-secondary')}>{ch.name}</span>
                      {isActive && ov && (
                        <span className="shrink-0 font-mono text-[11px] text-text-muted">
                          {ov.mediaType ? MEDIA_TYPE_HINTS[ov.mediaType]?.label : `α=${ov.adstockAlpha.toFixed(2)}`} · ROI={ov.roiMean.toFixed(1)}
                        </span>
                      )}
                      {!isActive && <span className="shrink-0 text-xs text-text-muted">using defaults</span>}
                    </button>

                    {isActive && ov && (
                      <div className="divide-y divide-surface-sunken border-t border-surface-2 bg-ground">
                        <div className="px-4 py-3">
                          <p className="mb-2 text-xs font-medium text-text-muted">Media type — applies industry priors</p>
                          <div className="flex flex-wrap gap-1.5">
                            {Object.entries(MEDIA_TYPE_HINTS).map(([key, hint]) => (
                              <button key={key} type="button"
                                onClick={() => applyMediaType(ch.id, key)}
                                className={cn('rounded border px-2 py-0.5 text-xs transition-colors duration-[180ms] ease-instrument',
                                  ov.mediaType === key
                                    ? 'border-accent bg-accent/20 text-accent'
                                    : 'border-line text-text-muted hover:border-line-strong hover:text-text-secondary')}>
                                {hint.label}
                              </button>
                            ))}
                            {ov.mediaType && (
                              <button type="button" onClick={() => setChannelField(ch.id, 'mediaType', '')}
                                className="rounded border border-line px-2 py-0.5 text-xs text-text-muted hover:text-critical">
                                Clear
                              </button>
                            )}
                          </div>
                        </div>
                        <SliderRow label="Decay α" value={ov.adstockAlpha} min={0} max={0.99} step={0.01} fmt={(v) => v.toFixed(2)} onChange={(v) => setChannelField(ch.id, 'adstockAlpha', v)} />
                        <Row label="Max lag">
                          <Stepper value={ov.adstockMaxLag} min={1} max={52} onChange={(v) => setChannelField(ch.id, 'adstockMaxLag', v)} />
                        </Row>
                        <SliderRow label="EC (half-sat)" value={ov.satEc} min={0.05} max={1.0} step={0.01} fmt={(v) => v.toFixed(2)} onChange={(v) => setChannelField(ch.id, 'satEc', v)} />
                        <SliderRow label="Slope k" value={ov.satSlope} min={0.3} max={3.0} step={0.1} fmt={(v) => v.toFixed(1)} onChange={(v) => setChannelField(ch.id, 'satSlope', v)}
                          warn={ov.satSlope > 1.0 ? "Capped to 1.0 for the Meridian engine (its shipped default fixes Hill slope at 1.0). Only the MAP+Laplace fallback honors this value." : undefined} />
                        <Row label="ROI prior mean">
                          <Stepper value={ov.roiMean} min={0.1} max={10.0} step={0.1} onChange={(v) => setChannelField(ch.id, 'roiMean', parseFloat(v.toFixed(1)))} />
                        </Row>
                        <Row label="ROI prior std">
                          <Stepper value={ov.roiStd} min={0.1} max={3.0} step={0.1} onChange={(v) => setChannelField(ch.id, 'roiStd', parseFloat(v.toFixed(1)))} />
                        </Row>
                        <div className="px-4 py-2.5">
                          <button type="button" onClick={() => setChannelField(ch.id, 'include', !ov.include)}
                            className="flex items-center gap-2 text-xs text-text-secondary hover:text-text">
                            <CheckboxIndicator checked={ov.include} className="h-3.5 w-3.5" />
                            Include in model training
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </AccordionSection>


        <AccordionSection
          title="Control Variables"
          badge={derivedControls.size > 0 ? `${derivedControls.size} selected` : 'optional'}
          open={showControls}
          onToggle={() => setShowControls((v) => !v)}>
          <div className="px-4 py-3">
            <p className="text-xs leading-relaxed text-text-muted">
              Derived channels enter the model as <strong className="text-text-secondary">control
              regressors</strong>, not as media. A control helps explain movement in the KPI, but
              gets <strong className="text-text-secondary">no ROI, no response curve, and no share
              of the budget optimiser</strong> — a transformed series is no longer dollars spent,
              so allocating budget against it would be meaningless.
            </p>
          </div>
          {!datasetId ? (
            <div className="px-4 pb-3"><p className="text-xs text-text-muted">Select a dataset above to choose control variables.</p></div>
          ) : channelsLoading ? (
            <div className="px-4 pb-3"><p className="text-xs text-text-muted">Loading channels…</p></div>
          ) : derivedChannels.length === 0 ? (
            <div className="px-4 pb-3">
              <p className="text-xs leading-relaxed text-text-muted">
                {inactiveDerivedCount > 0 ? (
                  <>
                    This dataset has {inactiveDerivedCount} derived channel
                    {inactiveDerivedCount > 1 ? 's' : ''}, but {inactiveDerivedCount > 1 ? 'they are' : 'it is'} switched
                    off. Turn {inactiveDerivedCount > 1 ? 'them' : 'it'} on with the eye toggle in the
                    dataset view to make {inactiveDerivedCount > 1 ? 'them' : 'it'} available here.
                  </>
                ) : (
                  <>No derived channels in this dataset. Create one from the dataset page (Add Derived Channels) to use it as a control.</>
                )}
              </p>
            </div>
          ) : (
            <>
            <div className="mx-4 mb-3 mt-2 flex h-9 min-w-0 items-center gap-2 rounded border border-line px-3">
              <Search className="h-3 w-3 shrink-0 text-text-muted" />
              <input
                data-filter
                type="text"
                placeholder="Filter control variables…"
                value={controlSearch}
                onChange={(e) => { setControlSearch(e.target.value); setControlPage(0) }}
                className="min-w-0 flex-1 bg-transparent text-xs text-text placeholder:text-text-muted"
              />
              <span className="shrink-0 whitespace-nowrap text-xs text-text-muted">
                {derivedControls.size} selected
              </span>
              <button
                type="button"
                onClick={toggleAllControlsInView}
                disabled={filteredDerived.length === 0}
                className="shrink-0 whitespace-nowrap border-l border-line pl-2 text-xs text-accent transition-colors duration-[180ms] ease-instrument hover:text-accent-hover disabled:opacity-40"
              >
                {allControlsInView ? 'Deselect all' : 'Select all'}
                {controlSearch && filteredDerived.length !== derivedChannels.length ? ' shown' : ''}
              </button>
            </div>
            {filteredDerived.length === 0 ? (
              <p className="px-4 pb-3 text-xs text-text-muted">
                No control variables match this filter.
              </p>
            ) : (
            <div className="divide-y divide-surface-2">
              {pagedDerived.map((ch: any) => {
                const on = derivedControls.has(ch.id)
                const source = allChannels.find((c: any) => c.id === ch.source_channel_id)
                const lineage = `${describeTransform(ch.transformations?.[0])} of ${source?.name ?? 'a deleted channel'}`
                return (
                  <button
                    key={ch.id} type="button" onClick={() => toggleDerivedControl(ch.id)}
                    title={lineage}
                    className={cn(
                      'flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors duration-[180ms] ease-instrument',
                      on ? 'bg-accent/5' : 'hover:bg-surface-2',
                    )}>
                    <CheckboxIndicator checked={on} />
                    <span className={cn('min-w-0 flex-1 truncate text-xs font-medium', on ? 'text-accent' : 'text-text-secondary')}>
                      {ch.name}
                    </span>
                    <span className="shrink-0 truncate font-mono text-[11px] text-text-muted">
                      {lineage}
                    </span>
                  </button>
                )
              })}
            </div>
            )}
            {controlPageCount > 1 && (
              <div className="flex items-center justify-between border-t border-surface-2 px-4 py-2.5">
                <span className="text-xs text-text-muted">
                  Page {safeControlPage + 1} of {controlPageCount}
                  <span className="ml-1.5 text-line-strong">·</span>
                  <span className="ml-1.5">{filteredDerived.length} total</span>
                </span>
                <div className="flex gap-1">
                  <button
                    type="button"
                    disabled={safeControlPage === 0}
                    onClick={() => setControlPage(safeControlPage - 1)}
                    className="rounded border border-line px-2 py-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text disabled:cursor-not-allowed disabled:opacity-30"
                  >
                    ← Prev
                  </button>
                  <button
                    type="button"
                    disabled={safeControlPage >= controlPageCount - 1}
                    onClick={() => setControlPage(safeControlPage + 1)}
                    className="rounded border border-line px-2 py-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text disabled:cursor-not-allowed disabled:opacity-30"
                  >
                    Next →
                  </button>
                </div>
              </div>
            )}
            </>
          )}
        </AccordionSection>

        <div className="rounded bg-surface-2 px-4 py-3 text-xs leading-relaxed text-text-muted">
          After training, verify <strong className="text-text-secondary">R̂ &lt; 1.01</strong>, <strong className="text-text-secondary">divergences = 0</strong>, and <strong className="text-text-secondary">ESS bulk &gt; 400</strong> before trusting results. Baseline contribution &lt; 80% is also required for meaningful media attribution.
        </div>
      </div>
    </Modal>
  )
}
