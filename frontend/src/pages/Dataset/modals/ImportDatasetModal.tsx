import { useState, useEffect, useMemo, memo } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Upload, X, FileSpreadsheet, Table2, Search } from 'lucide-react'
import { datasetsApi, integrationsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import { MappingBuilder, type MappingResult } from '../mapping/MappingBuilder'
import type { SourcePreview } from '../mapping/types'
import type { Dataset } from '../types'

interface RemoteResource {
  id: string
  name: string
  kind: string
  group?: string | null
  modified_at?: string | null
  size?: string | null
}

interface ProviderProject {
  id: string
  name: string
}

interface IntegrationStatus {
  provider: string
  display_name: string
  connected: boolean
  browsable: boolean
  resource_noun: string
  supports_sql: boolean
  display_metadata: Record<string, unknown>
}

// The upload path isn't a provider, so the source is either this sentinel or
// a provider id straight from the API — that's what keeps a newly added
// backend provider from needing any change here.
const UPLOAD = 'upload'

// A provider that scopes its resources (BigQuery's GCP projects) advertises
// them in display_metadata. Keyed off the data rather than the provider name
// so any future scoped provider gets the picker for free.
function projectsOf(integration: IntegrationStatus | null): ProviderProject[] {
  const raw = integration?.display_metadata?.projects
  return Array.isArray(raw) ? (raw as ProviderProject[]) : []
}

function defaultProjectOf(integration: IntegrationStatus | null): string {
  const stored = integration?.display_metadata?.project_id
  if (typeof stored === 'string' && stored) return stored
  return projectsOf(integration)[0]?.id ?? ''
}

// Keeps the resource query off the wire while the user is still typing —
// the query key is the debounced value, so keystrokes don't each refetch.
function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(t)
  }, [value, delay])
  return debounced
}

interface ImportDatasetModalProps {
  open: boolean
  onClose: () => void
  projectId: string
  onImported: (dataset: Dataset) => void
}

export const ImportDatasetModal = memo(function ImportDatasetModal({
  open, onClose, projectId, onImported,
}: ImportDatasetModalProps) {
  const qc = useQueryClient()
  const [source, setSource] = useState<string>(UPLOAD)
  const [dsName, setDsName] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [resource, setResource] = useState<RemoteResource | null>(null)
  const [resourceSearch, setResourceSearch] = useState('')
  const [scopeProject, setScopeProject] = useState('')
  const [sqlMode, setSqlMode] = useState(false)
  const [sql, setSql] = useState('')
  const [kpiName, setKpiName] = useState('')
  const [frequency, setFrequency] = useState('weekly')
  const [currency, setCurrency] = useState('USD')
  const [description, setDescription] = useState('')
  // Whatever the mapping step produced — column pickers or, when Settings
  // allows it, the JSON editor. The modal deliberately can't tell which.
  const [mapping, setMapping] = useState<MappingResult | null>(null)
  const [importError, setImportError] = useState('')
  // SQL cannot be inspected on every keystroke, so previewing is explicit.
  // The nonce lets "Preview" re-run after an error on unchanged SQL, which an
  // unchanged query key would otherwise serve from cache.
  const [sqlSubmitted, setSqlSubmitted] = useState(false)
  const [sqlNonce, setSqlNonce] = useState(0)
  // Whether the name field holds something the user typed. Only an untouched
  // field gets auto-filled, so a suggestion can never overwrite a real name --
  // and clearing the field by hand opts back in.
  const [nameTouched, setNameTouched] = useState(false)

  const debouncedSearch = useDebounced(resourceSearch)

  const integrationsQuery = useQuery({
    queryKey: ['integrations'],
    queryFn: () => integrationsApi.list().then((r) => r.data as IntegrationStatus[]),
    enabled: open,
    // Always re-check on open. Connecting happens on a different page, so a
    // cached "not connected" from before would gate the whole picker off
    // (the resource query is enabled on it) until a full page reload cleared
    // the cache. The call is tiny; correctness wins here.
    staleTime: 0,
    refetchOnMount: 'always',
  })

  const sources = useMemo(
    () => (integrationsQuery.data ?? []).filter((i) => i.browsable && i.connected),
    [integrationsQuery.data],
  )
  // Derived, not stored: a provider disconnected elsewhere drops out of
  // `sources`, and treating an unresolvable id as "upload" keeps that from
  // stranding the form on a source with no button.
  const active = sources.find((i) => i.provider === source) ?? null
  const isUpload = !active
  const noun = active?.resource_noun ?? 'file'
  const projects = projectsOf(active)
  const canSql = !!active?.supports_sql

  // Switching source resets what only made sense for the previous one. Done
  // on the click rather than in an effect so it can't cascade a re-render.
  function selectSource(next: string, integration: IntegrationStatus | null) {
    setSource(next)
    setScopeProject(defaultProjectOf(integration))
    setResource(null)
    setResourceSearch('')
    setSqlMode(false)
    // A suggestion carried over from the previous source would be misleading.
    if (!nameTouched) setDsName('')
  }

  const resourcesQuery = useQuery({
    queryKey: ['provider-resources', source, debouncedSearch, scopeProject],
    queryFn: () => integrationsApi
      .listResources(source, {
        search: debouncedSearch || undefined,
        project: scopeProject || undefined,
      })
      .then((r) => r.data as RemoteResource[]),
    enabled: open && !!active && !sqlMode,
    // A missing scope 403s every time — retrying just delays the message.
    retry: false,
    // The provider is external state: something added since the last open
    // must show up without a page reload.
    staleTime: 0,
    refetchOnMount: 'always',
  })
  const resources = useMemo(() => resourcesQuery.data ?? [], [resourcesQuery.data])

  // One derived key describing *what would be imported*. Everything that
  // invalidates a mapping -- switching source, picking another table, changing
  // the BigQuery project, choosing a different file, editing the SQL -- changes
  // this string, which both refetches the preview and remounts the builder.
  // `lastModified` is in the file key so re-uploading an edited file with the
  // same name re-inspects rather than serving a stale preview.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const sourceKey = useMemo(() => {
    if (isUpload) return file ? `upload:${file.name}:${file.size}:${file.lastModified}` : ''
    if (sqlMode) return sql.trim() ? `sql:${source}:${scopeProject}:${sqlNonce}` : ''
    return resource ? `table:${source}:${scopeProject}:${resource.id}` : ''
  }, [isUpload, file, sqlMode, sql, source, scopeProject, resource, sqlNonce])

  const inspectQuery = useQuery({
    queryKey: ['source-inspect', sourceKey],
    queryFn: async () => {
      if (isUpload && file) {
        const fd = new FormData()
        fd.append('file', file)
        return datasetsApi.inspect(fd).then((r) => r.data as SourcePreview)
      }
      const options: Record<string, string> = {}
      if (scopeProject) options.project = scopeProject
      if (sqlMode) options.sql = sql
      return integrationsApi
        .inspectResource(source, {
          resource_id: sqlMode ? '' : (resource?.id ?? ''),
          options,
        })
        .then((r) => r.data as SourcePreview)
    },
    // Gate SQL on the explicit Preview press; a query is too expensive to run
    // while it is still being typed.
    enabled: open && !!sourceKey && (!sqlMode || sqlSubmitted),
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  })
  const preview = inspectQuery.data ?? null
  const inspectError = inspectQuery.isError
    ? getErrorMessage(inspectQuery.error, "Couldn't read that source's columns.")
    : ''

  // Prefer the backend's own message: it distinguishes "not connected" from
  // "connected but access was never granted", which the user has to fix on
  // the provider's consent screen, not here.
  const resourcesError = resourcesQuery.isError
    ? getErrorMessage(resourcesQuery.error, `Couldn't load your ${noun}s. Please try again.`)
    : ''

  // Providers with a hierarchy (BigQuery dataset.table) send `group`; Drive
  // sends none, and must not render an empty header.
  const groups = useMemo(() => {
    const byGroup = new Map<string, RemoteResource[]>()
    for (const r of resources) {
      const key = r.group ?? ''
      const bucket = byGroup.get(key)
      if (bucket) bucket.push(r)
      else byGroup.set(key, [r])
    }
    return [...byGroup.entries()]
  }, [resources])

  // The source's own name is almost always the name the dataset wants. Drop a
  // file extension; leave an identifier like `mmm_data_weekly` alone rather
  // than prettifying it into something that no longer matches the source.
  function suggestName(raw: string | null | undefined): string {
    return (raw ?? '').replace(/\.(csv|tsv|txt|xlsx?|json)$/i, '')
  }

  function chooseResource(r: RemoteResource) {
    // Second click on the selected row clears it.
    const next = resource?.id === r.id ? null : r
    setResource(next)
    if (!nameTouched) setDsName(suggestName(next?.name))
  }

  function chooseFile(f: File | null) {
    setFile(f)
    if (!nameTouched) setDsName(suggestName(f?.name))
  }

  function resetForm() {
    setSource(UPLOAD)
    setNameTouched(false)
    setDsName(''); setFile(null); setResource(null); setResourceSearch('')
    setScopeProject(''); setSqlMode(false); setSql('')
    setSqlSubmitted(false); setSqlNonce(0); setMapping(null)
    setKpiName(''); setFrequency('weekly')
    setCurrency('USD'); setDescription(''); setImportError('')
    // Drop cached previews: they reference a File that is about to be GC'd.
    qc.removeQueries({ queryKey: ['source-inspect'] })
  }

  const importMut = useMutation({
    mutationFn: () => {
      const columnMapping = mapping?.mapping ?? undefined
      if (active) {
        const options: Record<string, string> = {}
        if (scopeProject) options.project = scopeProject
        if (sqlMode) options.sql = sql
        return datasetsApi.importFromProvider(active.provider, projectId, {
          // A query fully describes what to fetch, so there's no resource to
          // name — the backend accepts an empty id in that case.
          resource_id: sqlMode ? '' : (resource?.id ?? ''),
          name: dsName,
          file_type: 'combined',
          frequency,
          kpi_name: kpiName,
          currency,
          description: description || undefined,
          column_mapping: columnMapping,
          options,
        })
      }
      if (!file) throw new Error('Select a file first')
      const fd = new FormData()
      fd.append('file', file)
      fd.append('name', dsName)
      fd.append('kpi_name', kpiName)
      fd.append('frequency', frequency)
      fd.append('currency', currency)
      fd.append('file_type', 'combined')
      if (description) fd.append('description', description)
      if (columnMapping) fd.append('column_mapping', JSON.stringify(columnMapping))
      return datasetsApi.import(projectId, fd)
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['datasets', projectId] })
      if (res.data?.id) onImported(res.data)
      resetForm()
      onClose()
    },
    onError: (err: unknown) => {
      setImportError(getErrorMessage(err, 'Import failed. Check your file and column mapping.'))
    },
  })

  function handleClose() { onClose(); resetForm() }

  const sourceReady = isUpload
    ? !!file
    : sqlMode ? !!sql.trim() : !!resource
  // A mapping the editor itself rejects would fail server-side anyway --
  // better to say so now than after a 60-second provider round trip.
  const mappingReady = !!mapping?.mapping && mapping.problems.length === 0
  const canImport = !!dsName.trim() && sourceReady && mappingReady && !inspectError

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Import Dataset"
      className="max-w-xl"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button loading={importMut.isPending} disabled={!canImport} onClick={() => importMut.mutate()}>
            Import
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <Input label="Dataset name" placeholder="e.g. 2024 Weekly Media Data"
          value={dsName}
          onChange={(e) => {
            setDsName(e.target.value)
            // Emptying the field by hand hands it back to the suggestion.
            setNameTouched(e.target.value.trim() !== '')
          }} />

        <div className="flex flex-col gap-1.5">
          <label className="text-xs font-medium text-text-secondary">Source</label>
          {/* A grid rather than flex-wrap: with three or more connected
              providers, flex-1 items reflow into uneven rows of different
              widths. Fixed columns keep every source the same size however
              many providers exist. */}
          <div className="grid grid-cols-2 gap-2">
            <button type="button"
              className={cn(
                'truncate rounded border px-3 py-2 text-sm transition-colors duration-[180ms] ease-instrument',
                isUpload ? 'border-accent/40 bg-accent/10 text-text'
                         : 'border-line text-text-secondary hover:border-accent/30'
              )}
              onClick={() => selectSource(UPLOAD, null)}
            >
              Upload a file
            </button>
            {sources.map((i) => (
              <button key={i.provider} type="button"
                title={i.display_name}
                className={cn(
                  'truncate rounded border px-3 py-2 text-sm transition-colors duration-[180ms] ease-instrument',
                  source === i.provider ? 'border-accent/40 bg-accent/10 text-text'
                                        : 'border-line text-text-secondary hover:border-accent/30'
                )}
                onClick={() => selectSource(i.provider, i)}
              >
                {i.display_name}
              </button>
            ))}
          </div>
          {sources.length === 0 && !integrationsQuery.isLoading && (
            <p className="text-xs text-text-muted">
              Connect a data source under{' '}
              <span className="text-text-secondary">Settings → Connections</span> to import from it directly.
            </p>
          )}
        </div>

        {isUpload ? (
          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-text-secondary">CSV File</label>
            <label className={cn(
              'flex cursor-pointer items-center gap-3 rounded border px-3 py-2.5 text-sm transition-colors duration-[180ms] ease-instrument',
              file ? 'border-accent/40 bg-accent/5 text-text'
                   : 'border-dashed border-line text-text-muted hover:border-accent/40 hover:text-text-secondary'
            )}>
              <Upload className={cn('h-4 w-4 shrink-0', file ? 'text-accent' : 'text-text-muted')} />
              <span className="flex-1 truncate">{file ? file.name : 'Click to upload a CSV'}</span>
              {file && (
                <button type="button" className="shrink-0 rounded p-0.5 text-text-muted hover:text-critical"
                  onClick={(e) => { e.preventDefault(); chooseFile(null) }}>
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
              <input type="file" accept=".csv" className="hidden" onChange={(e) => chooseFile(e.target.files?.[0] ?? null)} />
            </label>
          </div>
        ) : (
          <div className="flex flex-col gap-2.5">
            {projects.length > 0 && (
              <Select
                label="Project"
                value={scopeProject}
                onChange={setScopeProject}
                options={projects.map((p) => ({ value: p.id, label: p.name }))}
              />
            )}

            {canSql && (
              <div className="flex gap-2">
                <button type="button"
                  className={cn(
                    'flex-1 rounded border px-3 py-1.5 text-xs transition-colors duration-[180ms] ease-instrument',
                    !sqlMode ? 'border-accent/40 bg-accent/10 text-text'
                             : 'border-line text-text-secondary hover:border-accent/30'
                  )}
                  onClick={() => setSqlMode(false)}
                >
                  Browse {noun}s
                </button>
                <button type="button"
                  className={cn(
                    'flex-1 rounded border px-3 py-1.5 text-xs transition-colors duration-[180ms] ease-instrument',
                    sqlMode ? 'border-accent/40 bg-accent/10 text-text'
                            : 'border-line text-text-secondary hover:border-accent/30'
                  )}
                  onClick={() => setSqlMode(true)}
                >
                  Write SQL
                </button>
              </div>
            )}

            {sqlMode ? (
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-medium text-text-secondary">SQL query</label>
                <textarea
                  className="w-full resize-none rounded border border-control-border bg-surface-sunken px-3 py-2.5 font-mono text-xs leading-relaxed text-text focus-visible:border-accent"
                  rows={6}
                  placeholder={'SELECT week, channel, spend, revenue\nFROM `project.dataset.table`\nWHERE week >= \'2023-01-01\''}
                  value={sql}
                  onChange={(e) => { setSql(e.target.value); setSqlSubmitted(false) }}
                  spellCheck={false}
                />
                <div className="flex items-center gap-2">
                  <Button variant="secondary" size="sm"
                    disabled={!sql.trim() || inspectQuery.isFetching}
                    onClick={() => { setSqlNonce((n) => n + 1); setSqlSubmitted(true) }}>
                    Preview query
                  </Button>
                  {!sqlSubmitted && sql.trim() && (
                    <span className="text-xs text-text-muted">
                      Run it once to map its columns.
                    </span>
                  )}
                </div>
                <p className="text-xs text-text-muted">
                  Read-only — SELECT (or WITH … SELECT) queries only. The result becomes the dataset.
                </p>
              </div>
            ) : (
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-medium text-text-secondary">
                  {active.display_name} {noun}
                </label>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-text-muted" />
                  <input
                    className="w-full rounded border border-control-border bg-surface-sunken py-2 pl-9 pr-3 text-sm text-text focus-visible:border-accent"
                    placeholder={`Search ${noun}s...`}
                    value={resourceSearch}
                    onChange={(e) => setResourceSearch(e.target.value)}
                  />
                </div>
                {resourcesError && (
                  <div className="rounded border border-critical/40 bg-[var(--critical-soft)] px-3 py-2 text-xs text-critical">
                    <p>{resourcesError}</p>
                    <button
                      type="button"
                      onClick={() => resourcesQuery.refetch()}
                      className="mt-1.5 underline underline-offset-2 hover:text-text"
                    >
                      Try again
                    </button>
                  </div>
                )}
                <div role="group" aria-label={`Choose a ${noun}`}
                  className="max-h-48 overflow-y-auto rounded border border-line">
                  {resourcesQuery.isLoading ? (
                    <div className="px-3 py-4 text-center text-xs text-text-muted">Loading {noun}s…</div>
                  ) : resourcesError ? (
                    // Never fall through to the empty state on failure — that's
                    // what made a permissions error look like an empty account.
                    <div className="px-3 py-4 text-center text-xs text-text-muted">Couldn't load {noun}s.</div>
                  ) : resources.length === 0 ? (
                    <div className="px-3 py-4 text-center text-xs text-text-muted">
                      No {noun}s found.
                      {noun === 'file' && (
                        <span className="mt-1 block text-xs text-text-muted">
                          Excel (.xlsx) files aren't listed — convert to Google Sheets or CSV.
                        </span>
                      )}
                    </div>
                  ) : (
                    groups.map(([group, items]) => (
                      <div key={group || '__flat__'}>
                        {group && (
                          <p className="sticky top-0 bg-surface-1 px-3 py-1 text-[11px] font-mono font-medium uppercase tracking-wide text-text-muted">
                            {group}
                          </p>
                        )}
                        {items.map((r) => {
                          const Icon = r.kind === 'file' ? FileSpreadsheet : Table2
                          const selected = resource?.id === r.id
                          return (
                            <button key={r.id} type="button"
                              // A toggle, not a radio: clicking the selected
                              // row clears it. aria-pressed says exactly that,
                              // where role="radio" would promise a group that
                              // can never return to empty.
                              aria-pressed={selected}
                              className={cn(
                                'flex w-full items-center gap-2.5 border-b border-surface-2 px-3 py-2 text-left text-sm last:border-b-0 transition-colors duration-[180ms] ease-instrument',
                                selected ? 'bg-accent/10 text-text' : 'text-text-secondary hover:bg-surface-2'
                              )}
                              onClick={() => chooseResource(r)}
                            >
                              {/* One of these is going to be imported, so the row
                                  needs the affordance that says so. Without it the
                                  list reads as a report of what exists rather than
                                  a control, and the tint alone is too quiet to
                                  register as the selected state. */}
                              <span
                                aria-hidden
                                className={cn(
                                  'flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full border transition-colors duration-[180ms] ease-instrument',
                                  selected ? 'border-accent' : 'border-control-border'
                                )}
                              >
                                {selected && <span className="h-1.5 w-1.5 rounded-full bg-accent" />}
                              </span>
                              <Icon className={cn('h-4 w-4 shrink-0', selected ? 'text-accent' : 'text-text-muted')} />
                              <span className="flex-1 truncate">{r.name}</span>
                              {r.kind === 'view' && (
                                <span className="shrink-0 text-xs text-text-muted">view</span>
                              )}
                            </button>
                          )
                        })}
                      </div>
                    ))
                  )}
                </div>
                {resources.length > 0 && (
                  <p className="text-xs text-text-muted">
                    {resource
                      ? <>Importing <span className="font-mono text-text-secondary">{resource.group ? `${resource.group}.` : ''}{resource.name}</span></>
                      : <>Pick the {noun} to import.</>}
                  </p>
                )}
              </div>
            )}
          </div>
        )}

        <div className="grid grid-cols-2 gap-4">
          <Input label="KPI display name" placeholder="revenue" value={kpiName}
            onChange={(e) => setKpiName(e.target.value)} />
          <Select label="Frequency" value={frequency} onChange={setFrequency}
            options={[
              { value: 'weekly',  label: 'Weekly'  },
              { value: 'monthly', label: 'Monthly' },
              { value: 'daily',   label: 'Daily'   },
            ]}
          />
        </div>

        <div className="grid grid-cols-2 gap-4">
          <Input label="Currency" placeholder="USD" value={currency} onChange={(e) => setCurrency(e.target.value)} />
          <Input label="Description (optional)" placeholder="Short note" value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>

        {inspectQuery.isFetching && (
          <p className="text-xs text-text-muted">Reading the source&rsquo;s columns…</p>
        )}
        {inspectError && <ErrorBanner message={inspectError} />}
        {preview && !inspectQuery.isFetching && (
          // Remounting on sourceKey *is* the draft-reset rule: a preview that
          // arrives for a source the user has already moved on from cannot
          // overwrite the mapping they are editing.
          <MappingBuilder key={sourceKey} preview={preview} onChange={setMapping} />
        )}

        <ErrorBanner message={importError} />
      </div>
    </Modal>
  )
})
