import { Check, Minus } from 'lucide-react'
import { cn } from '@/lib/utils'

interface CheckboxIndicatorProps {
  checked: boolean
  indeterminate?: boolean
  className?: string
}

/** Visual-only box (checked / indeterminate / empty) — no click handling.
 *  Use this when the checkbox is embedded inside a larger clickable row. */
export function CheckboxIndicator({ checked, indeterminate, className }: CheckboxIndicatorProps) {
  return (
    <div className={cn(
      'flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors duration-[180ms] ease-instrument',
      checked || indeterminate
        ? 'border-accent bg-accent'
        : 'border-line bg-surface-1 hover:border-line-strong',
      className
    )}>
      {indeterminate ? (
        <Minus className="h-2.5 w-2.5 text-[var(--accent-ink)]" />
      ) : checked ? (
        <Check className="h-2.5 w-2.5 text-[var(--accent-ink)]" />
      ) : null}
    </div>
  )
}

interface CheckboxProps extends CheckboxIndicatorProps {
  onToggle: () => void
  title?: string
}

/** Standalone clickable checkbox — stops click propagation so it can sit
 *  inside a row that has its own onClick without triggering it. */
export function Checkbox({ checked, indeterminate, onToggle, title, className }: CheckboxProps) {
  return (
    <button
      type="button"
      title={title}
      onClick={(e) => { e.stopPropagation(); onToggle() }}
      className="flex shrink-0 items-center justify-center p-0.5"
    >
      <CheckboxIndicator checked={checked} indeterminate={indeterminate} className={className} />
    </button>
  )
}
