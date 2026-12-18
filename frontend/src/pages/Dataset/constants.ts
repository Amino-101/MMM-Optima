import { SERIES } from '@/components/charts/series'

export const CHECK_LABELS: Record<string, string> = {
  kpi_present:          'KPI Present',
  minimum_periods:      'Minimum Periods',
  frequency_match:      'Frequency Match',
  time_gaps:            'Time Gaps',
  channel_geo_coverage: 'Channel Coverage',
  zero_spend_streaks:   'Zero-Spend Streaks',
  kpi_alignment:        'KPI Alignment',
  outlier_detection:    'Outlier Detection',
  controls_present:     'Controls Present',
  multicollinearity:    'Multicollinearity',
}

export const FREQ_STYLE: Record<string, string> = {
  weekly:  'bg-accent/10 text-accent',
  monthly: 'bg-good/10 text-good',
  daily:   'bg-warning/10 text-warning',
}

export const CH_COLORS = SERIES

