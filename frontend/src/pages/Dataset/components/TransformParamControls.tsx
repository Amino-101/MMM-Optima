import { memo } from 'react'
import { Minus, Plus } from 'lucide-react'
import { cn } from '@/lib/utils'
import { CheckboxIndicator } from '@/components/ui/Checkbox'
import type { TransformParam } from '../types'

/** Controls for whatever parameters a transform declares.
 *
 *  Rendered from the backend registry rather than written per transform, so a
 *  new transform arrives with working, correctly-bounded controls and no change
 *  here. The bounds are the registry's: the old modal hardcoded α up to 1.0,
 *  which is a cumulative running total rather than carry-over — the registry
 *  caps it at 0.95 and this slider inherits that.
 *
 *  Every control is full-width and `h-9`, matching `Select` and `Input`, so a
 *  row of parameters reads as one form rather than a set of odd little widgets.
 */
export const TransformParamControls = memo(function TransformParamControls({
  params, values, onChange,
}: {
  params: TransformParam[]
  values: Record<string, number | boolean>
  onChange: (name: string, value: number | boolean) => void
}) {
  if (params.length === 0) {
    return (
      <div className="flex h-9 items-center rounded border border-line bg-surface-sunken px-3">
        <p className="text-xs text-text-muted">This transformation takes no parameters.</p>
      </div>
    )
  }

  // One per row, each spanning the full width: two columns left the slider and
  // the stepper at different widths, which is exactly the ragged look this is
  // meant to avoid. Every control below is `h-9` and `w-full`.
  return (
    <div className="min-w-0 space-y-4">
      {params.map((p) => {
        const value = values[p.name] ?? p.default

        if (p.kind === 'bool') {
          return (
            <Field key={p.name} label={p.label} help={p.help}>
              <button
                type="button"
                onClick={() => onChange(p.name, !value)}
                className={cn(
                  'flex h-9 w-full items-center gap-2.5 rounded border px-3 text-left',
                  'transition-colors duration-[180ms] ease-instrument',
                  value
                    ? 'border-accent/40 bg-accent/5'
                    : 'border-control-border bg-surface-1 hover:bg-surface-2',
                )}
              >
                <CheckboxIndicator checked={Boolean(value)} />
                <span className={cn('flex-1 truncate text-xs', value ? 'text-accent' : 'text-text-secondary')}>
                  {value ? 'On' : 'Off'}
                </span>
              </button>
            </Field>
          )
        }

        if (p.kind === 'int') {
          const n = Number(value)
          const min = p.minimum ?? 1
          const max = p.maximum ?? 999
          return (
            <Field key={p.name} label={p.label} help={p.help}>
              {/* Full-width stepper shaped like a Select, so it lines up with
                  the rest of the form instead of sitting as a small island. */}
              <div className="flex h-9 w-full items-stretch overflow-hidden rounded border border-control-border bg-surface-1">
                <StepButton
                  onClick={() => onChange(p.name, Math.max(min, n - 1))}
                  disabled={n <= min} label={`Decrease ${p.label}`}
                >
                  <Minus className="h-3.5 w-3.5" />
                </StepButton>
                {/* Number only: the registry declares no unit, so naming one
                    here would be a guess that breaks the moment a transform
                    adds an int parameter that is not a count of periods. */}
                <div className="flex flex-1 items-center justify-center border-x border-control-border px-2">
                  <span data-numeric className="text-sm font-semibold text-text">{n}</span>
                </div>
                <StepButton
                  onClick={() => onChange(p.name, Math.min(max, n + 1))}
                  disabled={n >= max} label={`Increase ${p.label}`}
                >
                  <Plus className="h-3.5 w-3.5" />
                </StepButton>
              </div>
            </Field>
          )
        }

        // float — a slider when the registry bounds it on both sides.
        const n = Number(value)
        const bounded = p.minimum != null && p.maximum != null
        const step = bounded && p.maximum! - p.minimum! <= 2 ? 0.05 : 0.1
        return (
          <Field
            key={p.name} label={p.label} help={p.help}
            trailing={<span data-numeric className="text-xs font-semibold text-accent">{n.toFixed(2)}</span>}
          >
            {bounded ? (
              <div className="flex h-9 w-full items-center gap-3 rounded border border-control-border bg-surface-1 px-3">
                <span data-numeric className="shrink-0 text-[11px] text-text-muted">
                  {p.minimum!.toFixed(2)}
                </span>
                <input
                  type="range"
                  min={p.minimum!} max={p.maximum!} step={step} value={n}
                  onChange={(e) => onChange(p.name, Number(e.target.value))}
                  aria-label={p.label}
                  className="h-1 flex-1 cursor-pointer accent-[var(--accent)]"
                />
                <span data-numeric className="shrink-0 text-[11px] text-text-muted">
                  {p.maximum!.toFixed(2)}
                </span>
              </div>
            ) : (
              <input
                type="number" step={step} value={n}
                onChange={(e) => onChange(p.name, Number(e.target.value))}
                aria-label={p.label}
                className="h-9 w-full rounded border border-control-border bg-surface-1 px-3 text-sm text-text transition-colors duration-[180ms] ease-instrument"
              />
            )}
          </Field>
        )
      })}
    </div>
  )
})

function Field({ label, help, trailing, children }: {
  label: string
  help?: string
  trailing?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex min-w-0 items-baseline justify-between gap-2">
        <label className="min-w-0 truncate text-xs font-medium text-text-secondary" title={help || label}>
          {label}
        </label>
        {trailing && <span className="shrink-0">{trailing}</span>}
      </div>
      {children}
      {help && <p className="text-xs leading-relaxed text-text-muted">{help}</p>}
    </div>
  )
}

function StepButton({ onClick, disabled, label, children }: {
  onClick: () => void
  disabled: boolean
  label: string
  children: React.ReactNode
}) {
  return (
    <button
      type="button" onClick={onClick} disabled={disabled} aria-label={label} title={label}
      className={cn(
        'flex w-10 shrink-0 items-center justify-center text-text-muted',
        'transition-colors duration-[180ms] ease-instrument',
        'hover:bg-surface-2 hover:text-text active:bg-line',
        'disabled:pointer-events-none disabled:opacity-30',
      )}
    >
      {children}
    </button>
  )
}
