export type Tab = 'scenarios' | 'optimize'

export interface SpendEntry {
  channel_id: string
  channel_name: string
  spend: number
  // Advanced (optional) per-channel overrides — omitted unless the user
  // opens the "Advanced" panel for that channel in CreateScenarioModal.
  costInflationRate?: number
  weight?: number
  rampEnabled?: boolean
  startSpend?: number
  endSpend?: number
  // Explicit per-period schedule imported from CSV — takes precedence over
  // rampEnabled/startSpend/endSpend when present.
  scheduleOverride?: number[]
}

// Every non-spend assumption behind a scenario's simulation — explicit and
// self-contained on the scenario itself (see app/schemas/forecasting/scenario.py
// ScenarioAssumptions) rather than a mutable account-level profile, so two
// scenarios only ever differ by what their spend plans actually test.
export interface ScenarioAssumptions {
  baseline_method: 'auto' | 'flat'
  min_seasonal_cycles_required: number
  baseline_growth_rate: number
  adstock_carryover_enabled: boolean
  default_cost_inflation_rate: number
  default_channel_weight: number
  long_horizon_warning_multiplier: number
}

export const DEFAULT_SCENARIO_ASSUMPTIONS: ScenarioAssumptions = {
  baseline_method: 'auto',
  min_seasonal_cycles_required: 2,
  baseline_growth_rate: 0,
  adstock_carryover_enabled: true,
  default_cost_inflation_rate: 0,
  default_channel_weight: 1,
  long_horizon_warning_multiplier: 2,
}

export interface Scenario {
  id: string
  name: string
  description?: string
  n_periods: number
  // ScenarioSummary fields (flat — from list endpoint)
  total_predicted_kpi?: number
  total_spend?: number
  roi?: number
}

export interface ScenarioDetail {
  id: string
  name: string
  description?: string
  n_periods: number
  created_at: string
  spend_plan: Array<{ channel_id: string; spend_per_period: number }>
  assumptions?: ScenarioAssumptions
  result: {
    total_predicted_kpi: number
    total_spend: number
    roi: number
    baseline_contribution: number
    media_contribution: number
    n_periods: number
    baseline_method?: 'trend_seasonal' | 'flat'
    long_horizon_warning?: string | null
    by_channel: Array<{
      channel_id: string
      channel_name: string
      spend_per_period: number
      total_spend: number
      contribution_per_period: number
      total_contribution: number
      roi: number
      vs_current_spend_pct: number
      weight?: number
      cost_inflation_rate?: number
    }>
    by_period?: Array<{
      period: number
      baseline: number
      media_total: number
      total_kpi: number
      channels?: Record<string, number>
      date?: string
    }>
    prediction_intervals: Record<string, { lower: number; upper: number }>
  }
}

export interface CompareResultData {
  ranked_scenarios: Array<{
    scenario_id: string
    name: string
    total_predicted_kpi: number
    total_spend: number
    roi: number
    uplift_vs_best_pct: number
  }>
  best_kpi_scenario_id: string
  best_roi_scenario_id: string
}

export interface OptimizeScenarioResult {
  total_predicted_kpi: number
  total_spend: number
  roi: number
  baseline_contribution: number
  media_contribution: number
  n_periods: number
  baseline_method?: 'trend_seasonal' | 'flat'
  long_horizon_warning?: string | null
  by_channel?: Array<{
    channel_id: string
    channel_name: string
    spend_per_period: number
    total_spend: number
    contribution_per_period: number
    total_contribution: number
    roi: number
    vs_current_spend_pct: number
    weight?: number
    cost_inflation_rate?: number
  }>
  by_period: Array<{
    period: number
    baseline: number
    media_total: number
    total_kpi: number
    channels: Record<string, number>
    date?: string
  }>
  prediction_intervals: Record<string, { lower: number; upper: number }>
}

export interface OptimizeResultData {
  objective: string
  optimizer_converged: boolean
  equimarginal_cv: number
  n_periods: number
  current_total_kpi: number
  optimal_total_kpi: number
  uplift_pct: number
  current_total_spend: number
  optimal_total_spend: number
  spend_delta_pct: number
  optimal_allocations: Array<{
    channel_id: string
    channel_name: string
    optimal_spend_per_period: number
    optimal_spend_total: number
    current_spend_per_period: number
    current_spend_total: number
    change_pct: number
    expected_roi: number
    marginal_roi_at_optimum: number
    weight?: number
  }>
  scenarios: Array<{ name: 'current' | 'optimized' } & OptimizeScenarioResult>
}
