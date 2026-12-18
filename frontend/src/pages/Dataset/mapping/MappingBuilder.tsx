import { useEffect, useMemo, useState } from 'react'
import { Search, X, AlertTriangle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Select } from '@/components/ui/Select'
import { Checkbox, CheckboxIndicator } from '@/components/ui/Checkbox'
import {
  buildMapping,
  candidatesFor,
  emptyDraft,
  mappingProblems,
  unassignedColumns,
} from './buildMapping'
import { useJsonMappingEnabled } from './mappingPreferences'
import {
  CONTROL_CATEGORIES,
  type ColumnProfile,
  type MappingDraft,
  type SourcePreview,
  type WireMapping,
} from './types'

/**
 * What the modal needs back: a mapping to submit, and why it cannot be
 * submitted yet. Deliberately hides *how* it was produced, so the picker and
 * the JSON editor are interchangeable from the caller's side.
 */
export interface MappingResult {
  mapping: WireMapping | null
  problems: string[]
}

interface MappingBuilderProps {
  preview: SourcePreview
  onChange: (result: MappingResult) => void
}

/**
 * Pick which column plays which role.
 *
 * Nothing starts selected. The server describes the columns and proposes no
 * mapping, because which column is a channel and which is a control is a
 * modelling decision a column *name* cannot settle — so it is made here,
 * explicitly, and the outstanding choices are listed until it is complete.
 *
 * The draft lives here rather than in the modal on purpose: the modal remounts
 * this component whenever the source changes (via `key`), so "reset the draft"
 * needs no explicit reset logic and a slow inspect for a source the user has
 * already moved on from cannot overwrite anything.
 */
export function MappingBuilder({ preview, onChange }: MappingBuilderProps) {
  const jsonAllowed = useJsonMappingEnabled()
  const [draft, setDraft] = useState<MappingDraft>(emptyDraft)
  const [mediaSearch, setMediaSearch] = useState('')
  const [jsonMode, setJsonMode] = useState(false)
  const [jsonText, setJsonText] = useState('')
  // Same "don't clobber what the user typed" rule used for the dataset name:
  // re-seed from the pickers only while the JSON is still untouched.
  const [jsonTouched, setJsonTouched] = useState(false)

  const pickerResult = useMemo<MappingResult>(
    () => ({ mapping: buildMapping(draft), problems: mappingProblems(draft) }),
    [draft],
  )
  const jsonResult = useMemo<MappingResult>(() => parseJsonMapping(jsonText), [jsonText])
  const active = jsonMode ? jsonResult : pickerResult

  // Turning the setting off while the JSON tab is open must not strand the
  // form on an editor that is no longer reachable.
  useEffect(() => {
    if (!jsonAllowed && jsonMode) setJsonMode(false)
  }, [jsonAllowed, jsonMode])

  useEffect(() => {
    onChange(active)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active.mapping, active.problems.join('|')])

  function update(next: MappingDraft) {
    setDraft(next)
    if (!jsonTouched) setJsonText(JSON.stringify(buildMapping(next), null, 2))
  }

  function openJson() {
    // Never a blank page: start from whatever the pickers currently say.
    if (!jsonTouched) setJsonText(JSON.stringify(buildMapping(draft), null, 2))
    setJsonMode(true)
  }

  const byName = useMemo(
    () => Object.fromEntries(preview.columns.map((c) => [c.name, c])),
    [preview.columns],
  )

  const numeric = useMemo(
    () => preview.columns.filter((c) => c.dtype === 'number'),
    [preview.columns],
  )
  const ignored = unassignedColumns(preview.columns, draft)

  const filteredMedia = useMemo(() => {
    const needle = mediaSearch.trim().toLowerCase()
    return numeric.filter(
      (c) =>
        c.name !== draft.kpiCol &&
        !draft.controls[c.name] &&
        (!needle || c.label.toLowerCase().includes(needle)),
    )
  }, [numeric, mediaSearch, draft.kpiCol, draft.controls])

  const controlCandidates = useMemo(
    () => numeric.filter((c) => c.name !== draft.kpiCol && !draft.media[c.name]),
    [numeric, draft.kpiCol, draft.media],
  )

  const mediaAllSelected =
    filteredMedia.length > 0 && filteredMedia.every((c) => c.name in draft.media)
  const mediaSomeSelected = filteredMedia.some((c) => c.name in draft.media)
  const controlsAllSelected =
    controlCandidates.length > 0 && controlCandidates.every((c) => c.name in draft.controls)
  const controlsSomeSelected = controlCandidates.some((c) => c.name in draft.controls)

  // Select-all acts on the *filtered* set, not the whole list — searching then
  // "select all" is how you pick a subset, and the count next to the header
  // says exactly what it will act on.
  function setAllMedia(columns: ColumnProfile[], on: boolean) {
    const media = { ...draft.media }
    for (const c of columns) {
      if (on) media[c.name] ??= defaultChannelName(c.label)
      else delete media[c.name]
    }
    update({ ...draft, media })
  }

  function setAllControls(columns: ColumnProfile[], on: boolean) {
    const controls = { ...draft.controls }
    for (const c of columns) {
      if (on) controls[c.name] ??= { name: c.name, category: 'other' }
      else delete controls[c.name]
    }
    update({ ...draft, controls })
  }

  function toggleMedia(column: ColumnProfile) {
    const media = { ...draft.media }
    if (media[column.name]) delete media[column.name]
    else media[column.name] = defaultChannelName(column.label)
    update({ ...draft, media })
  }

  function toggleControl(column: ColumnProfile) {
    const controls = { ...draft.controls }
    if (controls[column.name]) delete controls[column.name]
    else controls[column.name] = { name: column.name, category: 'other' }
    update({ ...draft, controls })
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-baseline justify-between">
        <label className="text-xs font-medium text-text-secondary">Column mapping</label>
        <span className="text-xs text-text-muted" data-numeric>
          {preview.columns.length} columns · {preview.row_count.toLocaleString()} rows
        </span>
      </div>

      {/* Only when Settings → Dataset allows it. Same two-button idiom as the
          Browse / Write SQL switch above. */}
      {jsonAllowed && (
        <div className="flex gap-2">
          <ModeTab active={!jsonMode} onClick={() => setJsonMode(false)}>Pick columns</ModeTab>
          <ModeTab active={jsonMode} onClick={openJson}>Edit JSON</ModeTab>
        </div>
      )}

      {!jsonMode && preview.warnings.map((w) => (
        <div key={w} className="flex items-start gap-2 rounded border border-warning/30 bg-[var(--warning-soft)] px-3 py-2">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
          <p className="text-xs leading-relaxed text-warning">{w}</p>
        </div>
      ))}

      {jsonMode ? (
        <div className="flex flex-col gap-1.5">
          <textarea
            className="w-full resize-none rounded border border-control-border bg-surface-sunken px-3 py-2.5 font-mono text-xs leading-relaxed text-text focus-visible:border-accent"
            rows={14}
            value={jsonText}
            onChange={(e) => { setJsonText(e.target.value); setJsonTouched(true) }}
            spellCheck={false}
            aria-label="Column mapping JSON"
          />
          <p className="text-xs leading-relaxed text-text-muted">
            Column names must match the source exactly as inspected — lowercase,
            outer spaces trimmed. Available:{' '}
            <span className="font-mono text-text-secondary">
              {preview.columns.map((c) => c.name).join(', ')}
            </span>
          </p>
          <p className="text-xs leading-relaxed text-text-muted">
            This is submitted as written. The server validates it and names any
            column that isn&rsquo;t in the source.
          </p>
        </div>
      ) : (
      <>
      <div className="grid grid-cols-1 gap-x-4 gap-y-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
        <Select
          label="Date column"
          value={draft.dateCol}
          onChange={(v) => update({ ...draft, dateCol: v })}
          options={optionsFor(candidatesFor(preview.columns, 'date'))}
          placeholder="Select the date column"
        />
        <ColumnNotes column={byName[draft.dateCol]} />
        </div>
        <div className="flex flex-col gap-1.5">
        <Select
          label="KPI column"
          value={draft.kpiCol}
          onChange={(v) => update({ ...draft, kpiCol: v })}
          options={optionsFor(candidatesFor(preview.columns, 'kpi'))}
          placeholder="Select the KPI column"
        />
        <ColumnNotes column={byName[draft.kpiCol]} />
        </div>
        <div className="sm:col-span-2">
          <Select
            label="Geo column (optional)"
            value={draft.geoCol}
            onChange={(v) => update({ ...draft, geoCol: v })}
            options={[
              { value: '', label: 'None — one national series' },
              ...optionsFor(candidatesFor(preview.columns, 'geo')),
            ]}
            placeholder="None — one national series"
          />
        </div>
      </div>

      {/* ---- media channels ------------------------------------------- */}
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Checkbox
              checked={mediaAllSelected}
              indeterminate={mediaSomeSelected && !mediaAllSelected}
              onToggle={() => setAllMedia(filteredMedia, !mediaAllSelected)}
              title={mediaAllSelected ? 'Deselect all' : 'Select all'}
            />
            <label className="text-xs font-medium text-text-secondary">
              Media channels
            </label>
          </div>
          <span className="text-xs text-text-muted" data-numeric>
            {Object.keys(draft.media).length} of {numeric.length} selected
          </span>
        </div>
        <div className="overflow-hidden rounded border border-line">
          <div className="relative border-b border-line">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-text-muted" />
            <input data-filter
              className="w-full bg-surface-sunken py-2 pl-9 pr-8 text-xs text-text placeholder:text-text-muted"
              placeholder="Search columns…"
              value={mediaSearch}
              onChange={(e) => setMediaSearch(e.target.value)}
            />
            {mediaSearch && (
              <button
                type="button"
                onClick={() => setMediaSearch('')}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-secondary"
                aria-label="Clear search"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
          <div className="max-h-56 divide-y divide-surface-2 overflow-y-auto">
            {filteredMedia.length === 0 && (
              <p className="px-3 py-4 text-center text-xs text-text-muted">
                No numeric columns left to choose from.
              </p>
            )}
            {filteredMedia.map((c) => {
              const selected = c.name in draft.media
              return (
                <div
                  key={c.name}
                  className={cn(
                    'flex h-9 items-center gap-2.5 px-3 transition-colors duration-[180ms] ease-instrument',
                    selected ? 'bg-accent/10' : 'hover:bg-surface-2',
                  )}
                >
                  <button
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleMedia(c)}
                    title={c.label}
                    className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                  >
                    <CheckboxIndicator checked={selected} />
                    <span className={cn('truncate text-xs', selected ? 'text-text' : 'text-text-secondary')}>
                      {c.label}
                    </span>
                  </button>
                  {selected ? (
                    <input
                      value={draft.media[c.name]}
                      onChange={(e) =>
                        update({ ...draft, media: { ...draft.media, [c.name]: e.target.value } })
                      }
                      aria-label={`Channel name for ${c.label}`}
                      title={`Channel name for ${c.label}`}
                      className="w-36 shrink-0 rounded border border-control-border bg-surface-1 px-2 py-1 text-xs text-text"
                    />
                  ) : (
                    <span
                      className="w-36 shrink-0 truncate text-right font-mono text-xs text-text-muted"
                      title={c.sample_values.join(', ')}
                      data-numeric
                    >
                      {c.sample_values[0] ?? ''}
                    </span>
                  )}
                </div>
              )
            })}
          </div>
        </div>
        <p className="text-xs leading-relaxed text-text-muted">
          Each selected column becomes one channel, read as spend. The name is what
          every ROI figure will be labelled with.
        </p>
      </div>

      {/* ---- controls -------------------------------------------------- */}
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Checkbox
              checked={controlsAllSelected}
              indeterminate={controlsSomeSelected && !controlsAllSelected}
              onToggle={() => setAllControls(controlCandidates, !controlsAllSelected)}
              title={controlsAllSelected ? 'Deselect all' : 'Select all'}
            />
            <label className="text-xs font-medium text-text-secondary">
              Control columns (optional)
            </label>
          </div>
          <span className="text-xs text-text-muted" data-numeric>
            {Object.keys(draft.controls).length} of {controlCandidates.length} selected
          </span>
        </div>
        <div className="max-h-56 divide-y divide-surface-2 overflow-y-auto rounded border border-line">
          {controlCandidates.length === 0 && (
            <p className="px-3 py-4 text-center text-xs text-text-muted">
              No columns available — they are all mapped as channels or the KPI.
            </p>
          )}
          {controlCandidates.map((c) => {
            const selected = c.name in draft.controls
            return (
              <div
                key={c.name}
                className={cn(
                  'flex h-9 items-center gap-2.5 px-3 transition-colors duration-[180ms] ease-instrument',
                  selected ? 'bg-accent/10' : 'hover:bg-surface-2',
                )}
              >
                <button
                  type="button"
                  aria-pressed={selected}
                  onClick={() => toggleControl(c)}
                  title={c.label}
                  className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                >
                  <CheckboxIndicator checked={selected} />
                  <span className={cn('truncate text-xs', selected ? 'text-text' : 'text-text-secondary')}>
                    {c.label}
                  </span>
                </button>
                {selected ? (
                  // The app's own Select, not a bare <select>: a native one
                  // renders with the OS chrome and ignores the theme entirely.
                  // `sm` so the control does not set the row height.
                  <Select
                    size="sm"
                    className="w-36 shrink-0"
                    value={draft.controls[c.name].category}
                    onChange={(category) =>
                      update({
                        ...draft,
                        controls: {
                          ...draft.controls,
                          [c.name]: { ...draft.controls[c.name], category },
                        },
                      })
                    }
                    options={CONTROL_CATEGORIES.map((cat) => ({
                      value: cat,
                      label: cat.charAt(0).toUpperCase() + cat.slice(1),
                    }))}
                  />
                ) : (
                  <span
                    className="w-36 shrink-0 truncate text-right font-mono text-xs text-text-muted"
                    title={c.sample_values.join(', ')}
                    data-numeric
                  >
                    {c.sample_values[0] ?? ''}
                  </span>
                )}
              </div>
            )
          })}
        </div>
      </div>

      {/* ---- what is being left out ------------------------------------ */}
      {ignored.length > 0 && ignored.length < preview.columns.length && (
        <p
          className="text-xs leading-relaxed text-text-muted"
          title={ignored.map((c) => c.label).join(', ')}
        >
          <span className="text-text-secondary">Not imported:</span>{' '}
          {ignored.map((c) => c.label).join(', ')}
        </p>
      )}
      </>
      )}

      {active.problems.length > 0 && (
        <ul className="flex flex-col gap-1">
          {active.problems.map((p) => (
            <li key={p} className="text-xs text-warning">{p}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

function ModeTab({
  active, onClick, children,
}: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        'flex-1 rounded border px-3 py-1.5 text-xs transition-colors duration-[180ms] ease-instrument',
        active
          ? 'border-accent/40 bg-accent/10 text-text'
          : 'border-line text-text-secondary hover:border-accent/30',
      )}
    >
      {children}
    </button>
  )
}

/**
 * Parse the hand-edited mapping, reporting *why* it is unusable.
 *
 * The old textarea swallowed a JSON syntax error and silently sent nothing,
 * which is how a typo became a confusing server-side failure. Shape checks
 * stop at the structural minimum on purpose: the point of this editor is
 * reaching mappings the pickers cannot express, so the server stays the
 * authority on what is semantically valid.
 */
function parseJsonMapping(text: string): MappingResult {
  if (!text.trim()) return { mapping: null, problems: ['The mapping is empty.'] }
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch (err) {
    return { mapping: null, problems: [`Not valid JSON: ${(err as Error).message}`] }
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return { mapping: null, problems: ['The mapping must be a JSON object.'] }
  }
  const m = parsed as Partial<WireMapping>
  const problems: string[] = []
  if (!m.date_col) problems.push('"date_col" is required.')
  if (!m.media_cols || Object.keys(m.media_cols).length === 0) {
    problems.push('"media_cols" needs at least one channel.')
  }
  return { mapping: problems.length ? null : (parsed as WireMapping), problems }
}

/** The dtype rides along as a hint so the list explains itself. */
/** What inspection measured about the chosen column — spacing, parse risks. */
function ColumnNotes({ column }: { column?: ColumnProfile }) {
  if (!column?.notes.length) return null
  return (
    <ul className="flex flex-col gap-0.5">
      {column.notes.map((n) => (
        <li key={n} className="text-xs leading-relaxed text-text-muted">{n}</li>
      ))}
    </ul>
  )
}

function optionsFor(columns: ColumnProfile[]) {
  return columns.map((c) => ({ value: c.name, label: c.label, hint: c.dtype }))
}

/** `TV_Spend` -> `TV_Brand`-ish. Only a starting point; the field is editable. */
function defaultChannelName(label: string): string {
  const stem = label.replace(/[_\s](spend|cost|budget|investment)$/i, '')
  return stem || label
}

export { buildMapping }
