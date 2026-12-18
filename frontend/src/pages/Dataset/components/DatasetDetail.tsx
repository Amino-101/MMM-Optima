import { useState, useEffect, useMemo, useCallback, memo, type MouseEvent as ReactMouseEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Database, CheckCircle, AlertCircle, AlertTriangle,
  Trash2, Calendar, X, TrendingUp, Search, ChevronDown,
  Download, FilePlus, Sliders, Wand2, Layers,
  Eye, EyeOff,
} from 'lucide-react'
import {
  ComposedChart, Area, Line, BarChart, Bar,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell,
} from 'recharts'
import { datasetsApi, channelsApi } from '@/lib/api'
import { cn, formatDate } from '@/lib/utils'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { PageLoader } from '@/components/ui/Spinner'
import { Checkbox } from '@/components/ui/Checkbox'
import { ContextMenu, type ContextMenuItem } from '@/components/ui/ContextMenu'
import { ChartCard } from '@/components/charts/ChartCard'
import { ChartPanel } from '@/components/charts/ChartPanel'
import { EnrichModal } from '../modals/EnrichModal'
import { AppendFileModal } from '../modals/AppendFileModal'
import { CreateGroupModal } from '../modals/CreateGroupModal'
import { DarkTooltip } from './DarkTooltip'
import { fmtNum, fmtDate } from '../utils'
import { CH_COLORS, CHECK_LABELS } from '../constants'
import type { Dataset, ChannelSummary, Severity, ValidationReport } from '../types'
import { CategoryTick, categoryAxisWidth } from '@/components/charts/CategoryTick'

interface DetailProps {
  selected: Dataset
  fullDataset: Dataset | undefined
  stats: any
  vizData: any
  statsLoading: boolean
  vizLoading: boolean
  validateMut: ReturnType<typeof useMutation<any, any, any, any>>
}

/** One bar in the Total Spend chart — a channel or a channel group. */
interface SpendRow {
  name: string
  value: number
  color: string
}

/** `adstock(α=0.50)` — compact enough for a table cell. */
function describeTransform(t: { type: string; params: Record<string, number> }): string {
  const args = Object.entries(t.params ?? {})
    .map(([k, v]) => `${k === 'alpha' ? 'α' : k}=${typeof v === 'number' ? v : String(v)}`)
    .join(', ')
  return args ? `${t.type}(${args})` : t.type
}

/** The full sentence, on hover: what it came from and which maths version made
 *  it. Version matters — the adstock normalisation changed, so a channel stored
 *  under an older version is not comparable with one made today. */
function describeLineage(ch: ChannelSummary, all: ChannelSummary[]): string {
  const t = ch.transformations?.[0]
  if (!t) return ''
  const source = all.find((c) => c.id === ch.source_channel_id)?.name ?? 'a deleted channel'
  return `${describeTransform(t)} of ${source} · transform v${t.version}`
}

export const DatasetDetail = memo(function DatasetDetail({
  selected, fullDataset, stats, vizData, statsLoading, vizLoading, validateMut,
}: DetailProps) {
  const qc = useQueryClient()

  // Chart interaction state
  const [selectedChannels, setSelectedChannels] = useState<Set<string>>(new Set())
  const [overlayOpen, setOverlayOpen] = useState(false)
  const [channelSearch, setChannelSearch] = useState('')
  /** 'all' | 'source' | 'derived' — narrows the channel list by kind. */
  const [channelKind, setChannelKind] = useState<'all' | 'source' | 'derived'>('all')
  const [validationOpen, setValidationOpen] = useState(true)
  const [spendView, setSpendView] = useState<'channels' | 'groups'>('channels')

  // Action modal visibility
  const [showEnrich, setShowEnrich] = useState(false)
  const [showAppendKpi, setShowAppendKpi] = useState(false)
  const [showAppendControls, setShowAppendControls] = useState(false)
  const [showCreateGroup, setShowCreateGroup] = useState(false)
  const [channelsToDelete, setChannelsToDelete] = useState<ChannelSummary[]>([])

  // Collapsible section state
  const [channelsOpen, setChannelsOpen] = useState(false)
  const [groupsOpen, setGroupsOpen] = useState(false)

  // Channel list — search, pagination, multi-select, context menu
  const [channelListSearch, setChannelListSearch] = useState('')
  const [channelListPage, setChannelListPage] = useState(0)
  const [selectedChannelIds, setSelectedChannelIds] = useState<Set<string>>(new Set())
  const [channelContextMenu, setChannelContextMenu] = useState<{ x: number; y: number; ids: string[] } | null>(null)
  const [isBulkDeletingChannels, setIsBulkDeletingChannels] = useState(false)
  const CHANNEL_PAGE_SIZE = 8

  // Reset all chart + UI state when selected dataset changes
  useEffect(() => {
    setSelectedChannels(new Set())
    setOverlayOpen(false)
    setChannelSearch('')
    setValidationOpen(true)
    setChannelsOpen(false)
    setGroupsOpen(false)
    setSpendView('channels')
    setChannelListSearch('')
    setChannelListPage(0)
    setSelectedChannelIds(new Set())
    setChannelContextMenu(null)
  }, [selected.id])

  const toggleChannel = useCallback((name: string) => {
    setSelectedChannels((prev) => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      return next
    })
  }, [])

  // Channels list — used by EnrichModal and Channels section
  const { data: channelsRaw } = useQuery({
    queryKey: ['dataset-channels', selected.id],
    queryFn: () => datasetsApi.channels(selected.id).then((r) => r.data),
    enabled: !!selected.id,
  })
  const channels: ChannelSummary[] = useMemo(
    () => channelsRaw?.channels ?? channelsRaw ?? [],
    [channelsRaw]
  )

  // Ids of selected channels that still exist — a channel can be removed by
  // another action (e.g. its own row delete button) without clearing selection.
  const visibleSelectedIds = useMemo(() => {
    const validIds = new Set(channels.map((c) => c.id))
    return Array.from(selectedChannelIds).filter((id) => validIds.has(id))
  }, [channels, selectedChannelIds])

  const derivedChannels = useMemo(() => channels.filter((c) => c.is_derived), [channels])

  // Deleting the last derived channel unmounts the kind tabs, which would strand
  // the filter on 'derived' with no control left to change it and an empty list
  // that looks like the channels are gone. Falling back here — rather than in an
  // effect — means the list is already correct on the render the deletion causes.
  const effectiveChannelKind = derivedChannels.length === 0 ? 'all' : channelKind

  const filteredChannels = useMemo(() => {
    const q = channelListSearch.trim().toLowerCase()
    return channels.filter((c) => {
      if (effectiveChannelKind === 'derived' && !c.is_derived) return false
      if (effectiveChannelKind === 'source' && c.is_derived) return false
      return !q || c.name.toLowerCase().includes(q)
    })
  }, [channels, channelListSearch, effectiveChannelKind])

  const channelPageCount = Math.max(1, Math.ceil(filteredChannels.length / CHANNEL_PAGE_SIZE))
  const effectiveChannelPage = Math.min(channelListPage, channelPageCount - 1)

  const pagedChannels = useMemo(
    () => filteredChannels.slice(
      effectiveChannelPage * CHANNEL_PAGE_SIZE,
      (effectiveChannelPage + 1) * CHANNEL_PAGE_SIZE
    ),
    [filteredChannels, effectiveChannelPage]
  )

  const toggleChannelSelected = useCallback((id: string) => {
    setSelectedChannelIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  // "Select all" targets every channel matching the current search, not just
  // the current page — bulk actions are more useful across the whole filter.
  const allFilteredSelected = filteredChannels.length > 0
    && filteredChannels.every((c) => selectedChannelIds.has(c.id))
  const someFilteredSelected = filteredChannels.some((c) => selectedChannelIds.has(c.id))

  const toggleSelectAllFiltered = useCallback(() => {
    setSelectedChannelIds((prev) => {
      const next = new Set(prev)
      if (allFilteredSelected) {
        filteredChannels.forEach((c) => next.delete(c.id))
      } else {
        filteredChannels.forEach((c) => next.add(c.id))
      }
      return next
    })
  }, [allFilteredSelected, filteredChannels])

  const handleChannelRowContextMenu = useCallback((e: ReactMouseEvent, ch: ChannelSummary) => {
    e.preventDefault()
    const { clientX, clientY } = e
    if (visibleSelectedIds.includes(ch.id) && visibleSelectedIds.length > 0) {
      setChannelContextMenu({ x: clientX, y: clientY, ids: visibleSelectedIds })
      return
    }
    setSelectedChannelIds(new Set([ch.id]))
    setChannelContextMenu({ x: clientX, y: clientY, ids: [ch.id] })
  }, [visibleSelectedIds])

  // Groups list
  const { data: groupsRaw, refetch: refetchGroups } = useQuery({
    queryKey: ['dataset-groups', selected.id],
    queryFn: () => datasetsApi.groups(selected.id).then((r) => r.data),
    enabled: !!selected.id,
  })
  const groups: any[] = useMemo(
    () => groupsRaw?.groups ?? groupsRaw ?? [],
    [groupsRaw]
  )

  // Delete derived channel(s)
  const deleteChannelMut = useMutation({
    mutationFn: (channelId: string) => channelsApi.delete(channelId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['dataset-channels', selected.id] })
      qc.invalidateQueries({ queryKey: ['dataset', selected.id] })
      qc.invalidateQueries({ queryKey: ['dataset-stats', selected.id] })
      qc.invalidateQueries({ queryKey: ['dataset-viz', selected.id] })
    },
  })

  const confirmDeleteChannels = useCallback(async () => {
    setIsBulkDeletingChannels(true)
    const ids = channelsToDelete.map((c) => c.id)
    try {
      await Promise.all(ids.map((id) => deleteChannelMut.mutateAsync(id)))
    } finally {
      setIsBulkDeletingChannels(false)
      setChannelsToDelete([])
      setSelectedChannelIds((prev) => {
        const next = new Set(prev)
        ids.forEach((id) => next.delete(id))
        return next
      })
    }
  }, [channelsToDelete, deleteChannelMut])

  // Toggle channel active / inactive — single or bulk
  const toggleActiveMut = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      channelsApi.toggleActive(id, active),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['dataset-channels', selected.id] })
    },
  })

  const bulkSetChannelsActive = useCallback((ids: string[], active: boolean) => {
    ids.forEach((id) => toggleActiveMut.mutate({ id, active }))
  }, [toggleActiveMut])

  // Export — direct CSV download
  const handleExport = useCallback(async () => {
    const res = await datasetsApi.export(selected.id, 'csv')
    const url = URL.createObjectURL(new Blob([res.data], { type: 'text/csv' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `${selected.name.replace(/\s+/g, '_')}_export.csv`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  }, [selected.id, selected.name])

  // `selected` is the row the user clicked — a snapshot held in DatasetPage's
  // local state that no query invalidation ever refreshes. `fullDataset` is the
  // live record. Counts must come from the live one or they freeze at whatever
  // they were when the dataset was selected (deleting every derived channel
  // still showed "+14 derived").
  const liveChannelCount = fullDataset?.n_channels ?? selected.n_channels
  const liveDerivedCount = fullDataset?.n_derived_channels ?? selected.n_derived_channels

  const kpiLabel = fullDataset?.kpi_name ?? selected.kpi_name ?? 'KPI'
  const dsCurrency = fullDataset?.currency ?? selected.currency
  const fmt = useCallback((n: number) => fmtNum(n, dsCurrency), [dsCurrency])

  // ── Memoized chart computations ─────────────────────────────────────────────

  const mediaSeries: Record<string, any> = useMemo(
    () => vizData?.series?.media ?? {},
    [vizData]
  )

  const availableChannels = useMemo(() => Object.keys(mediaSeries), [mediaSeries])

  const kpiSeries = useMemo(
    () =>
      (vizData?.series?.kpi ?? []).map((p: { date: string; value: number }) => ({
        date: fmtDate(p.date),
        kpi: p.value,
      })),
    [vizData]
  )

  const spendByDate = useMemo(() => {
    const map: Record<string, Record<string, number>> = {}
    for (const [chName, metrics] of Object.entries(mediaSeries)) {
      for (const { date, value } of (metrics as any).spend ?? []) {
        const key = fmtDate(date)
        if (!map[key]) map[key] = {}
        map[key][chName] = value
      }
    }
    return map
  }, [mediaSeries])

  const mergedData = useMemo(() => {
    const chArr = [...selectedChannels]
    return kpiSeries.map((row: { date: string; kpi: number }) => {
      const out: Record<string, any> = { date: row.date, kpi: row.kpi }
      for (const ch of chArr) out[ch] = spendByDate[row.date]?.[ch] ?? 0
      return out
    })
  }, [kpiSeries, spendByDate, selectedChannels])

  // Annotated rather than inferred: ChartPanel is generic over its item type,
  // and `filterKey`'s parameter has no contextual type until that generic is
  // resolved. Left to infer, TypeScript hits the circularity and falls back to
  // `unknown`, which makes every field access on a row an error.
  const spendTotals = useMemo<SpendRow[]>(
    () =>
      (stats?.channels ?? [])
        .filter((ch: any) => ch.metric_type === 'spend')
        .sort((a: any, b: any) => b.total - a.total)
        .map((ch: any) => ({
          name: String(ch.channel_name),
          value: Number(ch.total),
          color: CH_COLORS[availableChannels.indexOf(ch.channel_name) % CH_COLORS.length],
        })),
    [stats, availableChannels]
  )

  const groupSpendTotals = useMemo<SpendRow[]>(() => {
    if (!groups.length) return []
    return groups.map((g: any, i: number) => {
      const memberIds = new Set<string>(g.explicit_channel_ids ?? [])
      const memberNames = new Set(channels.filter((c) => memberIds.has(c.id)).map((c) => c.name))
      const total = spendTotals
        .filter((s) => memberNames.has(s.name))
        .reduce((sum, s) => sum + s.value, 0)
      return { name: g.name, value: total, color: CH_COLORS[i % CH_COLORS.length] }
    }).filter((g) => g.value > 0).sort((a, b) => b.value - a.value)
  }, [groups, channels, spendTotals])

  const overlayListChannels = useMemo(
    () =>
      availableChannels
        .filter((ch) => !selectedChannels.has(ch))
        .filter((ch) => !channelSearch || ch.toLowerCase().includes(channelSearch.toLowerCase())),
    [availableChannels, selectedChannels, channelSearch]
  )

  const hasChannels = selectedChannels.size > 0

  // ── Validation helpers ──────────────────────────────────────────────────────

  const severityIcon = (s: Severity) => ({
    ok:      <CheckCircle   className="h-3.5 w-3.5 shrink-0 text-good" />,
    warning: <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning"  />,
    error:   <AlertCircle   className="h-3.5 w-3.5 shrink-0 text-critical"    />,
  }[s])

  const severityText = (s: Severity) => ({
    ok:      'text-text-secondary',
    warning: 'text-warning',
    error:   'text-critical',
  }[s])

  // ── Render ──────────────────────────────────────────────────────────────────

  return (
    <>
      <Card>
        {/* Header */}
        <div className="mb-4 flex items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded bg-accent/10">
              <Database className="h-5 w-5 text-accent" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-text">{selected.name}</h3>
              <p className="text-xs text-text-muted">Imported {formatDate(selected.created_at)}</p>
            </div>
          </div>
          <Button
            variant="secondary"
            size="sm"
            loading={validateMut.isPending}
            onClick={() => validateMut.mutate(selected.id)}
          >
            <CheckCircle className="h-3.5 w-3.5" /> Validate
          </Button>
        </div>

        {/* Action bar */}
        <div className="mb-5 flex flex-wrap items-center gap-2 border-t border-b border-surface-2 py-3">
          <Button variant="secondary" size="sm" onClick={handleExport}>
            <Download className="h-3.5 w-3.5" /> Export CSV
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setShowAppendKpi(true)}>
            <FilePlus className="h-3.5 w-3.5" /> Append KPI
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setShowAppendControls(true)}>
            <Sliders className="h-3.5 w-3.5" /> Append Controls
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setShowEnrich(true)}>
            <Wand2 className="h-3.5 w-3.5" /> Add Transform
          </Button>
        </div>

        {/* Validation report */}
        {validateMut.isError && (
          <div className="mb-4 flex items-center gap-2 rounded bg-critical/10 px-3 py-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-critical" />
            <p className="text-xs text-critical">
              {(validateMut.error as any)?.response?.data?.detail ?? 'Could not run validation — check your connection'}
            </p>
          </div>
        )}
        {validateMut.isSuccess && (() => {
          const report: ValidationReport | undefined = validateMut.data?.data
          if (!report) return null
          const statusCfg = {
            ok:      { bg: 'bg-good/10', text: 'text-good', icon: <CheckCircle   className="h-4 w-4 shrink-0 text-good" />, label: 'All checks passed' },
            warning: { bg: 'bg-warning/10',   text: 'text-warning',   icon: <AlertTriangle className="h-4 w-4 shrink-0 text-warning"  />, label: `${report.summary.warnings} warning${report.summary.warnings !== 1 ? 's' : ''} — review before modelling` },
            error:   { bg: 'bg-critical/10',     text: 'text-critical',     icon: <AlertCircle   className="h-4 w-4 shrink-0 text-critical"    />, label: `${report.summary.errors} error${report.summary.errors !== 1 ? 's' : ''} — fix before modelling` },
          }[report.status]
          return (
            <div className="mb-5 overflow-hidden rounded border border-line">
              <button
                onClick={() => setValidationOpen((o) => !o)}
                className={cn('flex w-full items-center justify-between gap-3 px-3 py-2.5 text-left', statusCfg.bg)}
              >
                <div className="flex items-center gap-2">
                  {statusCfg.icon}
                  <p className={cn('text-xs font-medium', statusCfg.text)}>{statusCfg.label}</p>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-good">{report.summary.ok} ok</span>
                  {report.summary.warnings > 0 && <span className="text-xs text-warning">{report.summary.warnings} warn</span>}
                  {report.summary.errors   > 0 && <span className="text-xs text-critical">{report.summary.errors} err</span>}
                  <ChevronDown className={cn('h-3.5 w-3.5 text-text-muted transition-transform duration-[280ms] ease-instrument', validationOpen && 'rotate-180')} />
                </div>
              </button>
              {validationOpen && (
                <div className="divide-y divide-surface-2">
                  {report.checks.map((c) => (
                    <div key={c.check} className="flex items-start gap-2.5 px-3 py-2">
                      <div className="mt-px">{severityIcon(c.severity)}</div>
                      <div className="min-w-0 flex-1">
                        <span className="text-xs font-medium text-text">
                          {CHECK_LABELS[c.check] ?? c.check}
                        </span>
                        <p className={cn('truncate text-xs', severityText(c.severity))} title={c.message}>
                          {c.message}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )
        })()}

        <div className="space-y-6">
          {/* Stat tiles */}
          <div className="grid grid-cols-3 gap-3">
            {[
              { label: 'Data Points', value: fullDataset?.n_data_points ?? selected.n_data_points },
              {
                label: 'Channels',
                value: liveChannelCount,
                // Shown as a suffix rather than added in: the two are
                // different kinds of thing, and summing them was the bug.
                suffix: liveDerivedCount ? `+${liveDerivedCount} derived` : undefined,
              },
              { label: 'Frequency',   value: selected.frequency },
            ].map(({ label, value, suffix }) => (
              <div key={label} className="rounded bg-surface-2 p-3">
                <p className="text-xs text-text-muted">{label}</p>
                <p className="mt-0.5 text-base font-semibold capitalize text-text">
                  {value}
                  {suffix && (
                    <span className="ml-1.5 text-xs font-normal normal-case text-warning">
                      {suffix}
                    </span>
                  )}
                </p>
              </div>
            ))}
          </div>

          {selected.time_start && (
            <div className="flex items-center gap-1.5 text-xs text-text-muted">
              <Calendar className="h-3.5 w-3.5 shrink-0" />
              {selected.time_start.slice(0, 10)} → {(selected.time_end ?? '').slice(0, 10)}
            </div>
          )}

          {/* Channels — collapsible list with delete for derived */}
          {channels.length > 0 && (
            <div className="overflow-hidden rounded border border-line">
              <button
                onClick={() => setChannelsOpen((o) => !o)}
                className="flex w-full items-center justify-between px-3 py-2.5"
              >
                <div className="flex items-center gap-2">
                  <Database className="h-3.5 w-3.5 text-text-muted" />
                  <span className="text-[11px] font-mono font-medium uppercase tracking-widest text-text-muted">
                    Channels
                  </span>
                  <span className="rounded-full bg-surface-2 px-1.5 py-0.5 text-xs text-text-muted">
                    {channels.length}
                  </span>
                  {channels.filter((c) => c.is_derived).length > 0 && (() => {
                    const derived = channels.filter((c) => c.is_derived)
                    const anyOff = derived.some((c) => !c.is_active)
                    // Derived channels are opt-in and created inactive, so
                    // turning a batch of them on is the common action — doing it
                    // one eye-toggle at a time is the tedious part. Acts on all
                    // of them, independent of the row selection below.
                    return (
                      <>
                        <span className="rounded-full bg-warning/10 px-1.5 py-0.5 text-xs text-warning">
                          {derived.length} derived
                        </span>
                        <span
                          role="button"
                          tabIndex={0}
                          title={
                            anyOff
                              ? 'Make every derived channel available to modelling'
                              : 'Exclude every derived channel from modelling'
                          }
                          onClick={(e) => {
                            e.stopPropagation()
                            bulkSetChannelsActive(derived.map((c) => c.id), anyOff)
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault(); e.stopPropagation()
                              bulkSetChannelsActive(derived.map((c) => c.id), anyOff)
                            }
                          }}
                          className="cursor-pointer rounded px-1.5 py-0.5 text-xs text-accent transition-colors duration-[180ms] ease-instrument hover:bg-accent/10"
                        >
                          {anyOff ? 'include all' : 'exclude all'}
                        </span>
                        <span
                          role="button"
                          tabIndex={0}
                          title="Delete every derived channel and its data points"
                          onClick={(e) => { e.stopPropagation(); setChannelsToDelete(derived) }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault(); e.stopPropagation()
                              setChannelsToDelete(derived)
                            }
                          }}
                          className="cursor-pointer rounded px-1.5 py-0.5 text-xs text-critical transition-colors duration-[180ms] ease-instrument hover:bg-critical/10"
                        >
                          delete all
                        </span>
                      </>
                    )
                  })()}
                  {channels.filter((c) => !c.is_active).length > 0 && (
                    <span className="rounded-full bg-critical/10 px-1.5 py-0.5 text-xs text-critical">
                      {channels.filter((c) => !c.is_active).length} excluded
                    </span>
                  )}
                </div>
                <ChevronDown className={cn('h-3.5 w-3.5 text-text-muted transition-transform duration-[280ms] ease-instrument', channelsOpen && 'rotate-180')} />
              </button>
              {channelsOpen && (
                <div className="border-t border-line">
                  <div className="flex items-center gap-2 px-3 py-2">
                    <Checkbox
                      checked={allFilteredSelected}
                      indeterminate={someFilteredSelected && !allFilteredSelected}
                      onToggle={toggleSelectAllFiltered}
                      title={allFilteredSelected ? 'Deselect all' : 'Select all'}
                    />
                    <Search className="h-3.5 w-3.5 shrink-0 text-text-muted" />
                    <input
                      value={channelListSearch}
                      onChange={(e) => { setChannelListSearch(e.target.value); setChannelListPage(0) }}
                      placeholder="Search channels..."
                      className="w-full bg-transparent text-xs text-text placeholder:text-text-muted outline-none"
                    />
                    {derivedChannels.length > 0 && (
                      // Narrowing to derived is what makes bulk removal safe:
                      // select-all then delete acts on the *filtered* set, so
                      // filtering first is how you delete some without deleting
                      // the ones you want to keep.
                      <div className="flex shrink-0 items-center gap-0.5 rounded border border-line p-0.5">
                        {([
                          ['all', 'All'],
                          ['source', 'Source'],
                          ['derived', 'Derived'],
                        ] as const).map(([kind, label]) => (
                          <button
                            key={kind}
                            type="button"
                            onClick={() => {
                              setChannelKind(kind)
                              setChannelListPage(0)
                              setSelectedChannelIds(new Set())
                            }}
                            title={`Show ${label.toLowerCase()} channels`}
                            className={cn(
                              'rounded px-2 py-0.5 text-xs transition-colors duration-[180ms] ease-instrument',
                              effectiveChannelKind === kind
                                ? 'bg-accent/15 text-accent'
                                : 'text-text-muted hover:bg-surface-2 hover:text-text-secondary',
                            )}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    )}
                    {visibleSelectedIds.length > 0 && (
                      <button
                        onClick={() => setSelectedChannelIds(new Set())}
                        className="shrink-0 whitespace-nowrap rounded bg-accent/10 px-2 py-0.5 text-xs text-accent hover:bg-accent/20"
                      >
                        {visibleSelectedIds.length} selected · clear
                      </button>
                    )}
                  </div>
                  <div className="divide-y divide-surface-2 border-t border-surface-2">
                    {pagedChannels.length === 0 ? (
                      <p className="px-3 py-3 text-center text-xs text-text-muted">
                        {effectiveChannelKind === 'derived'
                          ? 'No derived channels match your search.'
                          : effectiveChannelKind === 'source'
                            ? 'No source channels match your search.'
                            : 'No channels match your search.'}
                      </p>
                    ) : pagedChannels.map((ch) => (
                      <div
                        key={ch.id}
                        onContextMenu={(e) => handleChannelRowContextMenu(e, ch)}
                        className={cn(
                          'group/ch flex items-center gap-2.5 px-3 py-2 transition-colors duration-[180ms] ease-instrument',
                          !ch.is_active && 'opacity-50',
                          selectedChannelIds.has(ch.id) && 'bg-accent/10'
                        )}
                      >
                        <Checkbox
                          checked={selectedChannelIds.has(ch.id)}
                          onToggle={() => toggleChannelSelected(ch.id)}
                        />
                        <div className={cn('h-2 w-2 shrink-0 rounded-full', ch.is_derived ? 'bg-warning' : 'bg-accent')} />
                        <span className={cn('flex-1 truncate text-xs', ch.is_active ? 'text-text' : 'text-text-muted line-through')} title={ch.name}>{ch.name}</span>
                        <div className="flex items-center gap-1">
                          {/* What produced this channel. A derived series is only
                              interpretable with its lineage attached — the amber dot
                              alone said "derived" without saying derived how. */}
                          {ch.is_derived && ch.transformations?.[0] && (
                            <span
                              className="shrink-0 rounded bg-warning/10 px-1.5 py-0.5 font-mono text-[11px] text-warning"
                              title={describeLineage(ch, channels)}
                            >
                              {describeTransform(ch.transformations[0])}
                            </span>
                          )}
                          {ch.metric_types.map((mt) => (
                            <span key={mt} className="rounded bg-surface-sunken px-1.5 py-0.5 text-xs text-text-muted">{mt}</span>
                          ))}
                        </div>
                        {/* Eye toggle — always visible when inactive, hover-reveal when active */}
                        <button
                          onClick={() => toggleActiveMut.mutate({ id: ch.id, active: !ch.is_active })}
                          title={ch.is_active ? 'Exclude from modelling' : 'Re-include in modelling'}
                          className={cn('shrink-0 rounded p-1 transition-[opacity,background-color,border-color,color] duration-[180ms] ease-instrument',
                            ch.is_active
                              ? 'text-line-strong opacity-0 hover:text-text-secondary group-hover/ch:opacity-100'
                              : 'text-warning/80 hover:text-warning'
                          )}
                        >
                          {ch.is_active ? <Eye className="h-3 w-3" /> : <EyeOff className="h-3 w-3" />}
                        </button>
                        {ch.is_derived ? (
                          <button
                            onClick={() => setChannelsToDelete([ch])}
                            className="shrink-0 rounded p-1 text-line-strong opacity-0 transition-[opacity,background-color,border-color,color] duration-[180ms] ease-instrument hover:bg-critical/10 hover:text-critical group-hover/ch:opacity-100"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        ) : (
                          <div className="w-5 shrink-0" />
                        )}
                      </div>
                    ))}
                  </div>
                  {channelPageCount > 1 && (
                    <div className="flex items-center justify-between border-t border-surface-2 px-3 py-1.5">
                      <button
                        disabled={effectiveChannelPage === 0}
                        onClick={() => setChannelListPage(effectiveChannelPage - 1)}
                        className="text-xs text-text-muted hover:text-text disabled:opacity-30 disabled:hover:text-text-muted"
                      >
                        ← Prev
                      </button>
                      <span className="text-xs text-text-muted">
                        Page {effectiveChannelPage + 1} / {channelPageCount}
                      </span>
                      <button
                        disabled={effectiveChannelPage >= channelPageCount - 1}
                        onClick={() => setChannelListPage(effectiveChannelPage + 1)}
                        className="text-xs text-text-muted hover:text-text disabled:opacity-30 disabled:hover:text-text-muted"
                      >
                        Next →
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Channel Groups — collapsible, with create button */}
          <div className="overflow-hidden rounded border border-line">
            <div className="flex items-center justify-between px-3 py-2.5">
              <button
                onClick={() => setGroupsOpen((o) => !o)}
                className="flex items-center gap-2"
              >
                <Layers className="h-3.5 w-3.5 text-text-muted" />
                <span className="text-[11px] font-mono font-medium uppercase tracking-widest text-text-muted">
                  Channel Groups
                </span>
                {groups.length > 0 && (
                  <span className="rounded-full bg-surface-2 px-1.5 py-0.5 text-xs text-text-muted">{groups.length}</span>
                )}
                <ChevronDown className={cn('h-3.5 w-3.5 text-text-muted transition-transform duration-[280ms] ease-instrument', groupsOpen && 'rotate-180')} />
              </button>
              <button
                onClick={() => setShowCreateGroup(true)}
                className="text-xs text-accent transition-colors duration-[180ms] ease-instrument hover:text-accent-hover"
              >
                + New Group
              </button>
            </div>
            {groupsOpen && (
              <div className="border-t border-line">
                {groups.length === 0 ? (
                  <div className="px-3 py-5 text-center">
                    <p className="text-xs text-text-muted">No groups yet</p>
                    <p className="mt-1 text-xs text-line-strong">
                      Group channels to define upper/lower funnel, brand vs. performance, etc.
                    </p>
                  </div>
                ) : (
                  <div className="divide-y divide-surface-2">
                    {groups.map((g: any) => {
                      const names = (g.explicit_channel_ids ?? []).map(
                        (id: string) => channels.find((c) => c.id === id)?.name ?? id
                      )
                      return (
                        <div key={g.id} className="px-3 py-2.5">
                          <div className="flex items-center gap-2">
                            <span className="text-xs font-medium text-text">{g.name}</span>
                            <span className="rounded-full bg-accent/20 px-1.5 py-0.5 text-xs text-accent">
                              {(g.explicit_channel_ids ?? []).length} ch
                            </span>
                          </div>
                          {g.description && (
                            <p className="mt-0.5 text-xs text-text-muted">{g.description}</p>
                          )}
                          <p className="mt-1 truncate text-xs text-line-strong" title={names.join(', ')}>
                            {names.join(' · ')}
                          </p>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Charts */}
          {vizLoading || statsLoading ? (
            <PageLoader />
          ) : (
            <>
              {/* Channel overlay selector — collapsible */}
              {availableChannels.length > 0 && (
                <div className="rounded border border-line">
                  <button
                    onClick={() => setOverlayOpen((o) => !o)}
                    className="flex w-full items-center justify-between px-3 py-2.5 text-left"
                  >
                    <div className="flex items-center gap-2">
                      <p className="text-[11px] font-mono font-medium uppercase tracking-widest text-text-muted">
                        Overlay on chart
                      </p>
                      {selectedChannels.size > 0 && (
                        <span className="rounded-full bg-accent/20 px-1.5 py-0.5 text-xs font-medium text-accent">
                          {selectedChannels.size} active
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      {selectedChannels.size > 0 && (
                        <span
                          role="button"
                          onClick={(e) => { e.stopPropagation(); setSelectedChannels(new Set()) }}
                          className="text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:text-critical"
                        >
                          Clear
                        </span>
                      )}
                      <ChevronDown className={cn('h-3.5 w-3.5 text-text-muted transition-transform duration-[280ms] ease-instrument', overlayOpen && 'rotate-180')} />
                    </div>
                  </button>

                  {selectedChannels.size > 0 && (
                    <div className="flex flex-wrap gap-1.5 border-t border-line px-3 py-2">
                      {[...selectedChannels].map((ch) => {
                        const color = CH_COLORS[availableChannels.indexOf(ch) % CH_COLORS.length]
                        return (
                          <span key={ch} className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs"
                            style={{ borderColor: color, background: `${color}22`, color }}>
                            {ch}
                            <button onClick={() => toggleChannel(ch)} className="opacity-60 hover:opacity-100">
                              <X className="h-2.5 w-2.5" />
                            </button>
                          </span>
                        )
                      })}
                    </div>
                  )}

                  {overlayOpen && (
                    <div className="border-t border-line">
                      <div className="flex items-center gap-2 border-b border-line px-3 py-2">
                        <Search className="h-3 w-3 shrink-0 text-text-muted" />
                        <input
                          autoFocus
                          placeholder="Search channels…"
                          value={channelSearch}
                          onChange={(e) => setChannelSearch(e.target.value)}
                          className="flex-1 bg-transparent text-xs text-text placeholder:text-text-muted"
                        />
                        {channelSearch && (
                          <button onClick={() => setChannelSearch('')}>
                            <X className="h-3 w-3 text-text-muted hover:text-text-secondary" />
                          </button>
                        )}
                      </div>
                      <div className="max-h-40 overflow-y-auto p-1">
                        {(!channelSearch || kpiLabel.toLowerCase().includes(channelSearch.toLowerCase())) && (
                          <div className="flex items-center gap-2 rounded px-2 py-1.5">
                            <div className="h-2 w-2 shrink-0 rounded-full bg-accent" />
                            <span className="text-xs text-accent">{kpiLabel}</span>
                            <span className="ml-auto text-xs text-line-strong">always on</span>
                          </div>
                        )}
                        {overlayListChannels.map((ch) => {
                          const color = CH_COLORS[availableChannels.indexOf(ch) % CH_COLORS.length]
                          return (
                            <button key={ch} onClick={() => toggleChannel(ch)}
                              className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-xs text-text-secondary transition-colors duration-[180ms] ease-instrument hover:bg-surface-2 hover:text-text">
                              <div className="h-2 w-2 shrink-0 rounded-full" style={{ background: color }} />
                              {ch}
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* KPI + channel overlay chart */}
              {kpiSeries.length > 0 && (
                <div>
                  <div className="mb-3 flex items-center justify-between">
                    <p className="text-xs font-semibold text-text-secondary">{kpiLabel} over Time</p>
                    {stats?.kpi?.trend_pct !== undefined && (
                      <span className={cn('flex items-center gap-1 text-xs font-medium',
                        stats.kpi.trend_pct >= 0 ? 'text-good' : 'text-critical')}>
                        <TrendingUp className="h-3 w-3" />
                        {stats.kpi.trend_pct >= 0 ? '+' : ''}{stats.kpi.trend_pct.toFixed(1)}% trend
                      </span>
                    )}
                  </div>
                  <ChartCard filename={`${selected.name}-kpi-over-time`} data={mergedData}>
                    <ResponsiveContainer width="100%" height={200}>
                      <ComposedChart data={mergedData} margin={{ top: 4, right: hasChannels ? 48 : 4, bottom: 0, left: 0 }}>
                        <defs>
                          <linearGradient id="kpiGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%"  stopColor="var(--ch-1)" stopOpacity={0.2} />
                            <stop offset="95%" stopColor="var(--ch-1)" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" vertical={false} />
                        <XAxis dataKey="date" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                        <YAxis yAxisId="kpi" orientation="left"  tick={{ fill: 'var(--text-muted)', fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={fmt} width={48} />
                        {hasChannels && (
                          <YAxis yAxisId="spend" orientation="right" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={fmt} width={48} />
                        )}
                        <Tooltip content={<DarkTooltip />} />
                        <Area yAxisId="kpi" type="monotone" dataKey="kpi" name={kpiLabel} stroke="var(--ch-1)" strokeWidth={2} fill="url(#kpiGrad)" dot={false} activeDot={{ r: 4, fill: 'var(--ch-1)', strokeWidth: 0 }} />
                        {[...selectedChannels].map((ch) => {
                          const color = CH_COLORS[availableChannels.indexOf(ch) % CH_COLORS.length]
                          return (
                            <Line key={ch} yAxisId="spend" type="monotone" dataKey={ch} stroke={color}
                              strokeWidth={1.5} dot={false} activeDot={{ r: 3, fill: color, strokeWidth: 0 }} />
                          )
                        })}
                      </ComposedChart>
                    </ResponsiveContainer>
                  </ChartCard>
                </div>
              )}

              {/* KPI summary tiles */}
              {stats?.kpi && (
                <div className="grid grid-cols-3 gap-2">
                  {(['min', 'mean', 'max'] as const).map((k) => (
                    <div key={k} className="rounded bg-surface-2 p-2.5">
                      <p className="text-xs capitalize text-text-muted">{k}</p>
                      <p className="text-sm font-semibold text-text">{fmt(stats.kpi[k] ?? 0)}</p>
                    </div>
                  ))}
                </div>
              )}

              {/* Spend bar chart — Channels or Groups view */}
              {spendTotals.length > 0 && (
                <ChartPanel
                  title="Total Spend"
                  filename={`${selected.name}-spend-by-${spendView}`}
                  items={spendView === 'channels' ? spendTotals : groupSpendTotals}
                  filterKey={spendView === 'channels' ? (item) => item.name : undefined}
                  pageSize={spendView === 'channels' ? 10 : undefined}
                  resetKey={spendView}
                  exportData={(spendView === 'channels' ? spendTotals : groupSpendTotals).map(({ name, value }) => ({ name, value }))}
                  emptyMessage={spendView === 'groups' ? 'No groups with spend data yet' : undefined}
                  headerActions={
                    <div className="flex overflow-hidden rounded border border-line text-xs">
                      {(['channels', 'groups'] as const).map((v) => (
                        <button key={v} onClick={() => setSpendView(v)}
                          disabled={v === 'groups' && groupSpendTotals.length === 0}
                          className={cn('px-2.5 py-1 capitalize transition-colors duration-[180ms] ease-instrument disabled:cursor-not-allowed disabled:opacity-30',
                            spendView === v ? 'bg-accent/20 text-accent' : 'text-text-muted hover:text-text-secondary')}>
                          {v}
                        </button>
                      ))}
                    </div>
                  }
                >
                  {(pageItems) => {
                    const spendAxisW = categoryAxisWidth(pageItems.map((d) => d.name), { min: 96 })
                    return (
                    <ResponsiveContainer width="100%" height={Math.max(pageItems.length * 36 + 8, 80)}>
                      <BarChart
                        data={pageItems}
                        layout="vertical"
                        margin={{ top: 0, right: 8, bottom: 0, left: 0 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" horizontal={false} />
                        <XAxis type="number" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={fmt} />
                        <YAxis type="category" dataKey="name" tick={<CategoryTick axisWidth={spendAxisW} />} axisLine={false} tickLine={false} width={spendAxisW} />
                        <Tooltip content={<DarkTooltip />} cursor={{ fill: 'var(--surface-2)' }} />
                        <Bar
                          dataKey="value"
                          name={spendView === 'channels' ? 'Spend' : 'Group Spend'}
                          radius={[0, 4, 4, 0]}
                          maxBarSize={20}
                        >
                          {pageItems.map((entry, i) => (
                            <Cell
                              key={i}
                              fill={entry.color}
                              opacity={spendView === 'channels' && selectedChannels.size > 0 && !selectedChannels.has(entry.name) ? 0.2 : 1}
                            />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                    )
                  }}
                </ChartPanel>
              )}
            </>
          )}
        </div>
      </Card>

      {/* Action modals */}
      <EnrichModal
        open={showEnrich}
        onClose={() => setShowEnrich(false)}
        datasetId={selected.id}
        channels={channels}
        groups={groups}
        onDone={() => qc.invalidateQueries({ queryKey: ['dataset-stats', selected.id] })}
      />
      <AppendFileModal
        open={showAppendKpi}
        onClose={() => setShowAppendKpi(false)}
        title="Append KPI Data"
        hint="Long-format CSV with columns: date, value (and optionally geo). Existing KPI rows for matching dates will be replaced."
        datasetId={selected.id}
        mode="kpi"
        onDone={() => {}}
      />
      <AppendFileModal
        open={showAppendControls}
        onClose={() => setShowAppendControls(false)}
        title="Append Control Variables"
        hint="Long-format CSV with columns: date, name, value — plus optional geo and category (price, promo, distribution, weather, holiday, competition, seasonality)."
        datasetId={selected.id}
        mode="controls"
        onDone={() => {}}
      />
      <CreateGroupModal
        open={showCreateGroup}
        onClose={() => setShowCreateGroup(false)}
        datasetId={selected.id}
        channels={channels}
        onDone={() => refetchGroups()}
      />
      {channelContextMenu && (() => {
        const { ids } = channelContextMenu
        const deletableTargets = channels.filter((c) => ids.includes(c.id) && c.is_derived)
        const items: (ContextMenuItem | 'separator')[] = [
          {
            key: 'exclude',
            label: `Exclude Selected (${ids.length})`,
            icon: <EyeOff className="h-3.5 w-3.5 text-warning" />,
            onClick: () => { bulkSetChannelsActive(ids, false); setChannelContextMenu(null) },
          },
          {
            key: 'include',
            label: `Include Selected (${ids.length})`,
            icon: <Eye className="h-3.5 w-3.5 text-text-muted" />,
            onClick: () => { bulkSetChannelsActive(ids, true); setChannelContextMenu(null) },
          },
          'separator',
          {
            key: 'delete',
            label: `Delete Selected (${deletableTargets.length} derived)`,
            icon: <Trash2 className="h-3.5 w-3.5" />,
            variant: 'danger',
            disabled: deletableTargets.length === 0,
            title: deletableTargets.length === 0 ? 'Only derived channels can be deleted' : undefined,
            onClick: () => { setChannelsToDelete(deletableTargets); setChannelContextMenu(null) },
          },
        ]
        return (
          <ContextMenu
            x={channelContextMenu.x}
            y={channelContextMenu.y}
            items={items}
            onClose={() => setChannelContextMenu(null)}
          />
        )
      })()}
      <ConfirmDialog
        open={channelsToDelete.length > 0}
        title={channelsToDelete.length > 1 ? `Delete ${channelsToDelete.length} derived channels?` : 'Delete derived channel?'}
        description={
          channelsToDelete.length > 1
            // Naming a few is reassurance; naming forty is a wall of text that
            // stops anyone reading the "cannot be undone" at the end of it.
            ? `${channelsToDelete.slice(0, 5).map((c) => `"${c.name}"`).join(', ')}${
                channelsToDelete.length > 5 ? ` and ${channelsToDelete.length - 5} more` : ''
              } — ${channelsToDelete.length} derived channels and all their data points will be permanently removed. This cannot be undone.`
            : `"${channelsToDelete[0]?.name}" and all its data points will be permanently removed. This cannot be undone.`
        }
        confirmLabel="Delete"
        variant="danger"
        loading={isBulkDeletingChannels}
        onConfirm={confirmDeleteChannels}
        onClose={() => setChannelsToDelete([])}
      />
    </>
  )
})
