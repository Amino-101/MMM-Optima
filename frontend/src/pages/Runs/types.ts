export interface Run {
  id: string; name: string; status: string; created_at: string
  r_squared?: number; mape?: number; dataset_id?: string
  profile?: string; n_channels?: number; converged?: boolean
  model_file_path?: string
}

export interface ChannelOverride {
  enabled: boolean
  mediaType: string
  adstockAlpha: number; adstockMaxLag: number
  satEc: number; satSlope: number
  roiMean: number; roiStd: number
  include: boolean
}

export interface ChannelROI {
  channel_id: string; channel_name: string
  roi_mean: number; roi_std: number
  roi_p5: number; roi_p25: number; roi_p75: number; roi_p95: number
  mroi: number; total_spend: number; total_contribution: number; contribution_pct: number
}

export interface BaselineStats { mean: number; std: number; contribution_pct: number }
export interface FitMetrics { r_squared: number; mape: number; rmse: number; nrmse: number }
export interface McmcDiagnostics {
  rhat_max: number | null; rhat_mean: number | null
  ess_bulk_min: number | null; ess_tail_min: number | null
  n_divergences: number | null; n_chains: number | null; n_samples: number | null
  converged: boolean | null; inference_method: string
}
export interface DecompositionRow {
  date: string; kpi_actual: number; kpi_predicted: number
  baseline: number; trend: number; channels: Record<string, number>; residual: number
}
export interface ResponseCurvePoint { spend: number; response: number; marginal_response: number }
export interface ChannelResponseCurve {
  channel_id: string; channel_name: string
  points: ResponseCurvePoint[]
  current_spend_mean: number; current_response: number; saturation_pct: number
}

export type ProfileId = 'quick' | 'default' | 'big_company' | 'expert'
