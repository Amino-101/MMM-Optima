import { type ReactNode } from 'react'
import { cn } from '@/lib/utils'

interface CardProps {
  children: ReactNode
  className?: string
  onClick?: () => void
}

export function Card({ children, className, onClick }: CardProps) {
  return (
    <div
      className={cn(
        'rounded-md border border-line bg-surface-1 p-5',
        onClick && 'cursor-pointer hover:border-line-strong transition-colors duration-[180ms] ease-instrument',
        className
      )}
      onClick={onClick}
    >
      {children}
    </div>
  )
}

export function CardHeader({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('mb-4 flex items-center justify-between', className)}>{children}</div>
}

export function CardTitle({ children, className }: { children: ReactNode; className?: string }) {
  return <h3 className={cn('text-sm font-semibold text-text', className)}>{children}</h3>
}

export function StatCard({
  label,
  value,
  sub,
  icon,
  trend,
  className,
}: {
  label: string
  value: string | number
  sub?: string
  icon?: ReactNode
  trend?: number
  className?: string
}) {
  return (
    <Card className={className}>
      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs text-text-muted mb-1">{label}</p>
          <p data-numeric className="text-2xl font-semibold text-text">{value}</p>
          {sub && <p className="text-xs text-text-muted mt-1">{sub}</p>}
          {trend !== undefined && (
            <p data-numeric className={cn('text-xs mt-1', trend >= 0 ? 'text-good' : 'text-critical')}>
              {trend >= 0 ? '↑' : '↓'} {Math.abs(trend).toFixed(1)}%
            </p>
          )}
        </div>
        {icon && <div className="text-text-muted">{icon}</div>}
      </div>
    </Card>
  )
}
