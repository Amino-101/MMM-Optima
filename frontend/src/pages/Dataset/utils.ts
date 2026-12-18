export function fmtNum(n: number, currency?: string) {
  const prefix = !currency ? '' : currency === 'USD' ? '$' : `${currency} `
  if (n >= 1_000_000) return `${prefix}${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${prefix}${(n / 1_000).toFixed(0)}K`
  return `${prefix}${Math.round(n)}`
}

export function fmtDate(iso: string) {
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}
