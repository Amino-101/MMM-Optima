import { cn } from '@/lib/utils'

interface BadgeProps {
  children: React.ReactNode
  variant?: 'default' | 'success' | 'warning' | 'danger' | 'info' | 'muted'
  className?: string
}

const variants = {
  default: 'bg-accent/10 text-accent',
  success: 'bg-good/10 text-good',
  warning: 'bg-warning/10 text-warning',
  danger: 'bg-critical/10 text-critical',
  info: 'bg-accent/10 text-accent',
  muted: 'bg-surface-2 text-text-muted',
}

export function Badge({ children, variant = 'default', className }: BadgeProps) {
  return (
    <span className={cn('inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium', variants[variant], className)}>
      {children}
    </span>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, BadgeProps['variant']> = {
    trained: 'success',
    training: 'warning',
    pending: 'info',
    failed: 'danger',
    created: 'muted',
  }
  return <Badge variant={map[status] ?? 'muted'}>{status}</Badge>
}
