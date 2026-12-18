export function fmtNum(n: number) {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(0)}K`
  return `${Math.round(n)}`
}

export function fmtChartDate(iso: string) {
  if (!iso) return ''
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

export function fmtSpend(n: number) {
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `$${(n / 1_000).toFixed(0)}K`
  return `$${Math.round(n)}`
}

export function metricColor(metric: 'r2' | 'mape' | 'rhat' | 'nrmse', value: number): string {
  if (metric === 'r2') return value >= 0.80 ? 'text-good' : value >= 0.70 ? 'text-warning' : 'text-critical'
  if (metric === 'mape') return value < 5 ? 'text-good' : value < 10 ? 'text-warning' : 'text-critical'
  if (metric === 'rhat') return value < 1.01 ? 'text-good' : 'text-critical'
  if (metric === 'nrmse') return value < 0.10 ? 'text-good' : value < 0.20 ? 'text-warning' : 'text-critical'
  return 'text-text'
}
