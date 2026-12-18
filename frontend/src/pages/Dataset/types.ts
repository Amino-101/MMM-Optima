export type Severity = 'ok' | 'warning' | 'error'

export interface CheckResult {
  check: string
  severity: Severity
  message: string
  details: Record<string, any>
}

export interface ValidationReport {
  dataset_id: string
  status: Severity
  checks: CheckResult[]
  summary: { total_checks: number; ok: number; warnings: number; errors: number }
  validated_at: string
}

export interface ChannelSummary {
  id: string
  name: string
  is_derived: boolean
  is_active: boolean
  metric_types: string[]
  /** Present on derived channels: which channel this was transformed from. */
  source_channel_id?: string | null
  /** Lineage. `version` matters — the adstock maths changed, so values stored
   *  under an older version are not comparable with new ones. */
  transformations?: { type: string; params: Record<string, number>; version: number }[]
}

/** One parameter of one transform, as described by the backend registry. */
export interface TransformParam {
  name: string
  kind: 'float' | 'int' | 'bool'
  default: number | boolean
  minimum: number | null
  maximum: number | null
  label: string
  help: string
}

/** How a transform relates to what the model already fits.
 *  - `control_ready`         — no structural objection; judge on correlation
 *  - `duplicates_model`      — competes with a curve both runners fit
 *  - `collinear_with_source` — an affine copy; r = 1.0 by construction */
export type ModelFit = 'control_ready' | 'duplicates_model' | 'collinear_with_source'

export interface Transformation {
  id: string
  label: string
  family: string
  description: string
  params: TransformParam[]
  model_fit: ModelFit
  model_fit_reason: string
  use_instead?: string | null
}

/** One link in a transformation chain. */
export interface TransformStep {
  transformation: string
  params: Record<string, number | boolean>
}

export interface TransformPreview {
  dates: string[]
  source_values: number[]
  transformed_values: number[]
  source_total: number
  transformed_total: number
  /** transformed / source. 1.0 means the level is preserved. */
  total_ratio: number | null
  /** Measured on this channel's real data, not assumed from the transform. */
  correlation_with_source: number | null
  /** For a chain, the *worst* classification among its steps — a chain is only
   *  as safe as its least safe link. */
  model_fit: ModelFit
  model_fit_reason: string
  use_instead?: string | null
  notes: string[]
  /** The chain in order, e.g. `["lag(periods=2)", "moving_avg(window=4)"]`. */
  steps_applied: string[]
}

export interface Dataset {
  id: string
  name: string
  project_id: string
  frequency: string
  time_start?: string
  time_end?: string
  n_channels: number
  /** Counted apart from `n_channels`: a derived channel is an analytical
   *  artefact, not another media channel. */
  n_derived_channels?: number
  n_data_points: number
  created_at: string
  description?: string
  kpi_name?: string
  currency?: string
}
