import { useState, useMemo, useEffect, memo } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Search, X, AlertTriangle } from 'lucide-react'
import { datasetsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { Input } from '@/components/ui/Input'
import { Table, type TableColumn } from '@/components/ui/Table'
import { CheckboxIndicator } from '@/components/ui/Checkbox'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { Spinner } from '@/components/ui/Spinner'
import { TransformChainBuilder } from '../components/TransformChainBuilder'
import {
  TransformPreviewChart, TransformStats, TransformVerdict,
} from '../components/TransformPreviewChart'
import type {
  ChannelSummary, Transformation, TransformPreview, TransformStep,
} from '../types'

/** Default derived name. Kept free of the parentheses the old version used —
 *  a channel name is echoed in charts, exports and the run picker, and
 *  `TV (adstock)` reads worse in all three than `TV_adstock`. A chain joins its
 *  steps, so `TV_lag_movingavg` says what it is without needing the lineage. */
function defaultName(channel: string, steps: TransformStep[]): string {
  const suffix = steps.map((s) => s.transformation.replace(/_/g, '')).join('_')
  return suffix ? `${channel}_${suffix}` : channel
}

/** Section heading, so the vertical flow reads as ordered steps rather than a
 *  stack of unrelated controls. */
function Step({ n, title, hint, children }: {
  n: number; title: string; hint?: string; children: React.ReactNode
}) {
  return (
    <section className="min-w-0 space-y-2.5">
      <div className="flex min-w-0 items-baseline gap-2">
        <span className="shrink-0 font-mono text-[11px] uppercase tracking-widest text-text-muted">
          {String(n).padStart(2, '0')}
        </span>
        <h3 className="shrink-0 text-xs font-semibold text-text">{title}</h3>
        {hint && <span className="min-w-0 truncate text-xs text-text-muted">— {hint}</span>}
      </div>
      {children}
    </section>
  )
}

export const EnrichModal = memo(function EnrichModal({
  open, onClose, datasetId, channels, groups, onDone,
}: {
  open: boolean
  onClose: () => void
  datasetId: string
  channels: ChannelSummary[]
  groups: any[]
  onDone: () => void
}) {
  const qc = useQueryClient()
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [channelSearch, setChannelSearch] = useState('')
  const [steps, setSteps] = useState<TransformStep[]>([])
  const [metricType, setMetricType] = useState('spend')
  const [names, setNames] = useState<Record<string, string>>({})
  const [isLog, setIsLog] = useState(false)
  const [error, setError] = useState('')

  // The catalog drives everything below: the picker, the controls, the advice.
  const { data: catalog = [], isLoading: catalogLoading } = useQuery<Transformation[]>({
    queryKey: ['transformations'],
    queryFn: async () => (await datasetsApi.transformations()).data,
    enabled: open,
    staleTime: Infinity,   // a registry, not data — it cannot change mid-session
  })

  // Seed a one-step chain once the catalog lands, preferring a transform that is
  // actually usable in a model over the first one alphabetically (`adstock`,
  // which is the one both runners already fit).
  useEffect(() => {
    if (steps.length === 0 && catalog.length > 0) {
      const first = catalog.find((t) => t.model_fit === 'control_ready') ?? catalog[0]
      setSteps([{
        transformation: first.id,
        params: Object.fromEntries(first.params.map((p) => [p.name, p.default])),
      }])
    }
  }, [catalog, steps.length])

  /** The chain's own label — one step reads as itself, several as a chain. */
  const chainLabel = useMemo(() => {
    if (steps.length === 0) return undefined
    if (steps.length === 1) {
      return catalog.find((t) => t.id === steps[0].transformation)?.label
    }
    return steps
      .map((st) => catalog.find((t) => t.id === st.transformation)?.label ?? st.transformation)
      .join(' → ')
  }, [steps, catalog])

  const chainFamily = useMemo(() => {
    if (steps.length !== 1) return steps.length > 1 ? `${steps.length} steps` : undefined
    return catalog.find((t) => t.id === steps[0].transformation)?.family
  }, [steps, catalog])

  const sourceChannels = useMemo(() => channels.filter((c) => !c.is_derived), [channels])
  const filteredChannels = useMemo(() => {
    const q = channelSearch.trim().toLowerCase()
    return q ? sourceChannels.filter((c) => c.name.toLowerCase().includes(q)) : sourceChannels
  }, [sourceChannels, channelSearch])

  // Which metrics every picked channel actually carries. The backend transforms
  // any of them; offering one a channel lacks would 422 with no way to recover,
  // and hardcoding 'spend' (as this modal used to) made impressions unreachable
  // even though the API supports them.
  const availableMetrics = useMemo(() => {
    const chosen = sourceChannels.filter((c) => picked.has(c.id))
    if (chosen.length === 0) {
      return [...new Set(sourceChannels.flatMap((c) => c.metric_types ?? []))].sort()
    }
    return chosen
      .map((c) => new Set(c.metric_types ?? []))
      .reduce<string[]>(
        (acc, set) => acc.filter((m) => set.has(m)),
        [...new Set(chosen.flatMap((c) => c.metric_types ?? []))].sort(),
      )
  }, [sourceChannels, picked])

  // Keep the selection valid as the channel set changes.
  useEffect(() => {
    if (availableMetrics.length > 0 && !availableMetrics.includes(metricType)) {
      setMetricType(availableMetrics.includes('spend') ? 'spend' : availableMetrics[0])
    }
  }, [availableMetrics, metricType])

  // Preview needs exactly one channel: two sources means two different series,
  // and averaging them would draw a line that exists nowhere.
  const previewChannelId = picked.size === 1 ? [...picked][0] : undefined
  const previewChannel = channels.find((c) => c.id === previewChannelId)

  const {
    data: preview, isFetching: previewLoading, error: previewError,
  } = useQuery<TransformPreview>({
    queryKey: ['transform-preview', datasetId, previewChannelId, metricType, steps],
    queryFn: async () => (await datasetsApi.previewTransform(datasetId, {
      source_channel_id: previewChannelId,
      metric_type: metricType,
      steps,
    })).data,
    enabled: open && Boolean(previewChannelId) && steps.length > 0,
    staleTime: 60_000,
    retry: false,
  })

  const shownPreview = picked.size === 1 ? preview : undefined

  function toggle(id: string) {
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // Tri-state over the *filtered* set, so "select all" during a search means
  // "all of what I can see" rather than silently including hidden channels.
  const filteredIds = useMemo(() => filteredChannels.map((c) => c.id), [filteredChannels])
  const allInView = filteredIds.length > 0 && filteredIds.every((id) => picked.has(id))

  function toggleAllInView() {
    setPicked((prev) => {
      const next = new Set(prev)
      if (allInView) filteredIds.forEach((id) => next.delete(id))
      else filteredIds.forEach((id) => next.add(id))
      return next
    })
  }

  function applyGroup(groupId: string) {
    const g = groups.find((g: any) => g.id === groupId)
    if (!g) return
    const ids = (g.explicit_channel_ids ?? []).filter((id: string) =>
      sourceChannels.some((c) => c.id === id)
    )
    const alreadySelected =
      ids.length > 0 && ids.every((id: string) => picked.has(id)) && picked.size === ids.length
    setPicked(alreadySelected ? new Set() : new Set(ids))
  }

  const channelColumns: TableColumn<ChannelSummary>[] = useMemo(() => [
    {
      key: 'sel', header: '', width: 'w-[44px]', align: 'center',
      render: (ch) => <CheckboxIndicator checked={picked.has(ch.id)} />,
    },
    {
      key: 'name', header: 'Channel', width: 'w-[56%]', sortable: true,
      sortValue: (ch) => ch.name,
      render: (ch) => (
        <span
          className={cn('block truncate', picked.has(ch.id) ? 'text-accent' : 'text-text-secondary')}
          title={ch.name}
        >
          {ch.name}
        </span>
      ),
    },
    {
      key: 'metrics', header: 'Metrics', sortable: true,
      sortValue: (ch) => (ch.metric_types ?? []).join(','),
      render: (ch) => (
        <span className="block truncate text-text-muted" title={(ch.metric_types ?? []).join(', ')}>
          {(ch.metric_types ?? []).join(', ') || '—'}
        </span>
      ),
    },
  ], [picked])

  const plan = useMemo(() => {
    if (steps.length === 0) return []
    return [...picked].map((id) => {
      const ch = channels.find((c) => c.id === id)
      if (!ch) return null
      return { id, source: ch.name, name: names[id] ?? defaultName(ch.name, steps) }
    }).filter(Boolean) as { id: string; source: string; name: string }[]
  }, [picked, channels, names, steps])

  // Catch collisions here rather than letting the backend 409 after a round
  // trip — the batch is refused whole, so one clash costs the entire request.
  const existingNames = useMemo(
    () => new Set(channels.map((c) => c.name.trim().toLowerCase())),
    [channels],
  )
  const collisions = useMemo(() => {
    const seen = new Map<string, number>()
    plan.forEach((p) => {
      const key = p.name.trim().toLowerCase()
      seen.set(key, (seen.get(key) ?? 0) + 1)
    })
    return plan
      .filter((p) => {
        const key = p.name.trim().toLowerCase()
        return !key || existingNames.has(key) || (seen.get(key) ?? 0) > 1
      })
      .map((p) => p.id)
  }, [plan, existingNames])

  const mut = useMutation({
    mutationFn: () => datasetsApi.enrich(datasetId, {
      enrichments: plan.map((p) => ({
        source_channel_id: p.id,
        derived_name: p.name.trim(),
        metric_type: metricType,
        steps,
      })),
    }),
    onSuccess: () => {
      ;['dataset', 'dataset-channels', 'dataset-stats', 'dataset-viz'].forEach((k) =>
        qc.invalidateQueries({ queryKey: [k, datasetId] })
      )
      onDone()
      handleClose()
    },
    onError: (err: unknown) => setError(getErrorMessage(err, 'Enrichment failed.')),
  })

  function handleClose() {
    setPicked(new Set()); setChannelSearch(''); setSteps([]); setNames({})
    setMetricType('spend'); setIsLog(false); setError('')
    mut.reset(); onClose()
  }

  return (
    <Modal
      open={open} onClose={handleClose} title="Add Derived Channels" className="max-w-4xl"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button
            loading={mut.isPending}
            disabled={picked.size === 0 || collisions.length > 0 || steps.length === 0}
            onClick={() => mut.mutate()}
          >
            {picked.size > 1 ? `Create ${picked.size} Channels` : 'Create Channel'}
          </Button>
        </>
      }
    >
      {catalogLoading ? (
        <div className="flex h-64 items-center justify-center"><Spinner /></div>
      ) : (
        /* `min-w-0` the whole way down: without it a flex/grid child refuses to
           shrink below its content and pushes the modal sideways. */
        <div className="min-w-0 space-y-6">

          {/* ── Numbers, then chart, then prose ───────────────────────────── */}
          <TransformStats preview={shownPreview} sourceName={previewChannel?.name ?? 'the source'} />

          <TransformPreviewChart
            preview={shownPreview}
            loading={picked.size === 1 && previewLoading}
            error={previewError ? getErrorMessage(previewError, 'Preview failed.') : undefined}
            sourceName={previewChannel?.name ?? 'Source'}
            transformLabel={chainLabel}
            isLog={isLog}
            onLogChange={setIsLog}
          />

          <TransformVerdict preview={shownPreview} transformLabel={chainLabel} />

          {/* ── 01 · Source channels ──────────────────────────────────────── */}
          <Step
            n={1}
            title="Source channels"
            hint={
              picked.size === 0 ? 'pick one to see it charted above'
                : picked.size === 1 ? '1 selected'
                : `${picked.size} selected — the chart shows ${previewChannel?.name ?? 'one of them'}`
            }
          >
            {groups.length > 0 && (
              <div className="flex min-w-0 flex-wrap gap-1.5">
                {groups.map((g: any) => {
                  const count = (g.explicit_channel_ids ?? []).length
                  const isActive = picked.size > 0 &&
                    (g.explicit_channel_ids ?? []).every((id: string) => picked.has(id)) &&
                    picked.size === count
                  return (
                    <button
                      key={g.id} type="button" onClick={() => applyGroup(g.id)}
                      title={`${g.name} — ${count} channel${count === 1 ? '' : 's'}`}
                      className={cn(
                        'flex h-7 max-w-full items-center gap-1.5 rounded border px-2.5 text-xs',
                        'transition-colors duration-[180ms] ease-instrument',
                        isActive
                          ? 'border-accent/40 bg-accent/10 text-accent'
                          : 'border-line text-text-secondary hover:bg-surface-2',
                      )}
                    >
                      <span className="truncate">{g.name}</span>
                      <span className="shrink-0 text-text-muted">{count}</span>
                    </button>
                  )
                })}
              </div>
            )}

            {/* Toolbar: filter + select-all. Outside the Table because
                `TableColumn.header` is a string, so a tri-state control cannot
                live in the header cell. */}
            <div className="flex h-9 min-w-0 items-center gap-2 rounded border border-line px-3">
              <Search className="h-3 w-3 shrink-0 text-text-muted" />
              <input
                placeholder="Filter channels…" value={channelSearch}
                onChange={(e) => setChannelSearch(e.target.value)}
                className="min-w-0 flex-1 bg-transparent text-xs text-text placeholder:text-text-muted"
              />
              {channelSearch && (
                <button type="button" onClick={() => setChannelSearch('')} aria-label="Clear filter">
                  <X className="h-3 w-3 shrink-0 text-text-muted hover:text-text-secondary" />
                </button>
              )}
              <span className="shrink-0 whitespace-nowrap text-xs text-text-muted">
                {picked.size} selected
              </span>
              <button
                type="button" onClick={toggleAllInView} disabled={filteredIds.length === 0}
                className="shrink-0 whitespace-nowrap border-l border-line pl-2 text-xs text-accent transition-colors duration-[180ms] ease-instrument hover:text-accent-hover disabled:opacity-40"
              >
                {allInView ? 'Deselect all' : 'Select all'}
                {channelSearch && filteredIds.length !== sourceChannels.length ? ' shown' : ''}
              </button>
            </div>

            <Table<ChannelSummary>
              columns={channelColumns}
              rows={filteredChannels}
              rowKey={(ch) => ch.id}
              onRowClick={(ch) => toggle(ch.id)}
              pageSize={6}
              resetKey={channelSearch}
              dense
              defaultSort={{ key: 'name', dir: 'asc' }}
              emptyMessage="No channels match this filter."
            />
          </Step>

          {/* ── 02 · Metric ───────────────────────────────────────────────── */}
          <Step n={2} title="Metric" hint="which measure of the source channel to transform">
            {availableMetrics.length > 1 ? (
              <Select
                value={metricType} onChange={setMetricType}
                options={availableMetrics.map((m) => ({ value: m, label: m }))}
              />
            ) : (
              <div className="flex h-9 min-w-0 items-center gap-2 rounded border border-line bg-surface-sunken px-3">
                <span className="shrink-0 text-xs text-text-secondary">
                  {availableMetrics[0] ?? metricType}
                </span>
                <span className="min-w-0 truncate text-xs text-text-muted">
                  — the only metric these channels share
                </span>
              </div>
            )}
          </Step>

          {/* ── 03 · Transformation chain ─────────────────────────────────── */}
          <Step
            n={3}
            title={steps.length > 1 ? 'Transformation chain' : 'Transformation'}
            hint={chainFamily}
          >
            <TransformChainBuilder
              steps={steps} catalog={catalog} onChange={setSteps}
            />
          </Step>

          {/* ── 04 · Names ────────────────────────────────────────────────── */}
          {plan.length > 0 && (
            <Step n={4} title="Will create" hint={`${plan.length} derived channel${plan.length === 1 ? '' : 's'}`}>
              <div className="min-w-0 overflow-hidden rounded border border-line">
                <div className="max-h-48 divide-y divide-surface-2 overflow-y-auto">
                  {plan.map((p) => {
                    const bad = collisions.includes(p.id)
                    return (
                      <div key={p.id} className="flex min-w-0 items-center gap-3 px-3 py-2">
                        <span
                          className="w-32 shrink-0 truncate text-xs text-text-muted sm:w-40"
                          title={p.source}
                        >
                          {p.source}
                        </span>
                        <span className="shrink-0 text-xs text-line-strong">→</span>
                        {/* `Input` puts `className` on the <input> but wraps it in
                            a plain div, so `flex-1` there sized the input while
                            its wrapper stayed at content width — the field
                            stopped short of the right edge. The wrapper is what
                            has to grow. */}
                        <div className="min-w-0 flex-1">
                          <Input
                            value={p.name}
                            onChange={(e) => setNames((n) => ({ ...n, [p.id]: e.target.value }))}
                            className={cn('h-9 w-full py-0 text-xs', bad && 'border-critical')}
                          />
                        </div>
                      </div>
                    )
                  })}
                </div>
                {collisions.length > 0 && (
                  <p className="flex items-start gap-1.5 border-t border-surface-2 px-3 py-2 text-xs leading-relaxed text-critical">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span className="min-w-0">
                      Every name must be non-empty, unique in this batch, and not already
                      taken — the whole batch is refused otherwise, so nothing would be created.
                    </span>
                  </p>
                )}
              </div>
            </Step>
          )}

          <ErrorBanner message={error} />
        </div>
      )}
    </Modal>
  )
})
