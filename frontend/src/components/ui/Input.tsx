import { forwardRef, type InputHTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string
  error?: string
}

export const Input = forwardRef<HTMLInputElement, InputProps>(
  ({ className, label, error, ...props }, ref) => (
    <div className="flex flex-col gap-1.5">
      {label && <label className="text-xs font-medium text-text-secondary">{label}</label>}
      <input
        ref={ref}
        className={cn(
          'w-full rounded border border-control-border bg-surface-1 px-3 py-2 text-sm text-text',
          'placeholder:text-text-muted',
          'focus-visible:border-accent',
          'disabled:opacity-50 disabled:cursor-not-allowed',
          // Hide native number spinners
          '[appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none',
          // Recolor the native date/time picker icon — browsers render it
          // near-black by default, invisible against this dark theme.
          '[&::-webkit-calendar-picker-indicator]:invert [&::-webkit-calendar-picker-indicator]:opacity-60 [&::-webkit-calendar-picker-indicator]:hover:opacity-100 [&::-webkit-calendar-picker-indicator]:cursor-pointer',
          // Override browser autofill white/yellow background
          '[&:-webkit-autofill]:bg-surface-1 [&:-webkit-autofill]:[box-shadow:0_0_0_1000px_var(--surface-1)_inset] [&:-webkit-autofill]:[-webkit-text-fill-color:var(--text)]',
          '[&:-webkit-autofill:hover]:[box-shadow:0_0_0_1000px_var(--surface-1)_inset]',
          '[&:-webkit-autofill:focus]:[box-shadow:0_0_0_1000px_var(--surface-1)_inset]',
          error && 'border-critical',
          className
        )}
        {...props}
      />
      {error && <p className="text-xs text-critical">{error}</p>}
    </div>
  )
)
Input.displayName = 'Input'
