/** Shapes returned by `POST /datasets/inspect` and `/integrations/{p}/inspect`. */

export type ColumnDtype = 'date' | 'number' | 'text' | 'empty'
export type ColumnRole = 'date' | 'geo' | 'kpi' | 'media' | 'control'

export interface ColumnProfile {
  /** Normalised — this is what a mapping addresses the column by. */
  name: string
  /** The header exactly as written in the source; what the user sees. */
  label: string
  dtype: ColumnDtype
  sample_values: string[]
  null_count: number
  notes: string[]
}

/**
 * What the source is, not what to do with it. The server describes the columns
 * and proposes no mapping — every role is selected by the user.
 */
export interface SourcePreview {
  columns: ColumnProfile[]
  row_count: number
  sampled_rows: number
  warnings: string[]
  truncated: boolean
}

/**
 * The nested shape the API consumes. Kept deliberately close to the server's
 * own vocabulary — `buildMapping` is the only place that constructs it, so the
 * flat editing state below never leaks out of this folder.
 */
export interface WireMapping {
  date_col: string
  geo_col: string | null
  kpi_col: string | null
  media_cols: Record<string, Record<string, string>>
  control_cols: Record<string, { col: string; category: string }>
}

/**
 * What the pickers actually edit: one entry per column, flat.
 *
 * Flat because every rule the UI enforces is per-column ("this one is the
 * date", "this one is a channel called X"), and because a nested draft would
 * have to be rebuilt on every keystroke in a channel-name field.
 */
export interface MappingDraft {
  dateCol: string
  geoCol: string
  kpiCol: string
  /** column name -> channel display name */
  media: Record<string, string>
  /** column name -> control name + category */
  controls: Record<string, { name: string; category: string }>
}

export const CONTROL_CATEGORIES = [
  'price',
  'promo',
  'distribution',
  'weather',
  'holiday',
  'competition',
  'seasonality',
  'other',
] as const
