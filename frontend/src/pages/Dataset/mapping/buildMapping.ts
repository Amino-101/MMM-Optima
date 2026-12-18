import type { ColumnProfile, MappingDraft, WireMapping } from './types'

/**
 * Translation between what the pickers edit (flat, one entry per column) and
 * what the API consumes (nested, keyed by channel name).
 *
 * Kept as pure functions rather than living inside the component so the rules
 * are readable in one place: which column plays which role, and what makes a
 * draft incomplete. The server validates all of this again — these checks
 * exist to disable the Import button with a reason, not to be the only guard.
 */

/**
 * A blank draft. Nothing is pre-selected: the mapping is what the user chose,
 * so the form starts empty and `mappingProblems` says what is still missing.
 */
export function emptyDraft(): MappingDraft {
  return { dateCol: '', geoCol: '', kpiCol: '', media: {}, controls: {} }
}

export function buildMapping(draft: MappingDraft): WireMapping {
  const media_cols: WireMapping['media_cols'] = {}
  for (const [column, name] of Object.entries(draft.media)) {
    media_cols[name.trim() || column] = { spend: column }
  }

  const control_cols: WireMapping['control_cols'] = {}
  for (const [column, spec] of Object.entries(draft.controls)) {
    control_cols[spec.name.trim() || column] = {
      col: column,
      category: spec.category || 'other',
    }
  }

  return {
    date_col: draft.dateCol,
    geo_col: draft.geoCol || null,
    kpi_col: draft.kpiCol || null,
    media_cols,
    control_cols,
  }
}

/**
 * Why the mapping is not ready yet, in the order a user would hit them.
 * Empty means it can be submitted.
 */
export function mappingProblems(draft: MappingDraft): string[] {
  const problems: string[] = []
  if (!draft.dateCol) problems.push('Choose the date column.')
  if (Object.keys(draft.media).length === 0) {
    problems.push('Choose at least one media channel column.')
  }

  const blank = Object.entries(draft.media).filter(([, name]) => !name.trim())
  if (blank.length) problems.push('Every selected channel needs a name.')

  // Channel names become the stored channel records, so two that differ only
  // by case would read as one everywhere in the app.
  const seen = new Map<string, string>()
  for (const name of Object.values(draft.media)) {
    const key = name.trim().toLowerCase()
    if (!key) continue
    if (seen.has(key)) {
      problems.push(`Two channels are both called "${name.trim()}".`)
      break
    }
    seen.set(key, name)
  }
  return problems
}

/** Columns the user has not assigned — surfaced so nothing is silently dropped. */
export function unassignedColumns(
  columns: ColumnProfile[],
  draft: MappingDraft,
): ColumnProfile[] {
  const used = new Set(
    [
      draft.dateCol,
      draft.geoCol,
      draft.kpiCol,
      ...Object.keys(draft.media),
      ...Object.keys(draft.controls),
    ].filter(Boolean),
  )
  return columns.filter((c) => !used.has(c.name))
}

/**
 * Every column, with the ones that suit the role first.
 *
 * Deliberately not a filter. A date column with one malformed value types as
 * `text`, and filtering would then leave the date dropdown *empty* with no
 * explanation — the column would simply be missing and there would be no way
 * to pick it. Ordering surfaces the likely answer while leaving every column
 * reachable; the dtype is shown on each row so an odd choice is a visible one.
 */
export function candidatesFor(
  columns: ColumnProfile[],
  role: 'date' | 'kpi' | 'geo',
): ColumnProfile[] {
  const wanted = role === 'date' ? 'date' : role === 'kpi' ? 'number' : 'text'
  const fits = columns.filter((c) => c.dtype === wanted)
  const rest = columns.filter((c) => c.dtype !== wanted && c.dtype !== 'empty')
  return [...fits, ...rest]
}
