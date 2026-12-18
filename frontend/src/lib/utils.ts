import { type ClassValue, clsx } from 'clsx'

export function cn(...inputs: ClassValue[]) {
  return clsx(inputs)
}

export function formatCurrency(value: number, compact = false): string {
  if (compact && Math.abs(value) >= 1_000_000) {
    return `$${(value / 1_000_000).toFixed(1)}M`
  }
  if (compact && Math.abs(value) >= 1_000) {
    return `$${(value / 1_000).toFixed(0)}K`
  }
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(value)
}

export function formatNumber(value: number, compact = false): string {
  if (compact && Math.abs(value) >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1)}M`
  }
  if (compact && Math.abs(value) >= 1_000) {
    return `${(value / 1_000).toFixed(0)}K`
  }
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(value)
}

export function formatPct(value: number, decimals = 1): string {
  return `${value >= 0 ? '+' : ''}${value.toFixed(decimals)}%`
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
}

export function statusColor(status: string): string {
  const map: Record<string, string> = {
    trained: 'text-good',
    training: 'text-warning',
    pending: 'text-accent',
    failed: 'text-critical',
    created: 'text-text-muted',
  }
  return map[status] ?? 'text-text-muted'
}

export function statusBg(status: string): string {
  const map: Record<string, string> = {
    trained: 'bg-good/10 text-good',
    training: 'bg-warning/10 text-warning',
    pending: 'bg-accent/10 text-accent',
    failed: 'bg-critical/10 text-critical',
    created: 'bg-text-muted/10 text-text-muted',
  }
  return map[status] ?? 'bg-text-muted/10 text-text-muted'
}
