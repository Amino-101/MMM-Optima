import { memo } from 'react'
import { Plus, Trash2, ArrowUp, ArrowDown, CornerDownRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Select } from '@/components/ui/Select'
import { Button } from '@/components/ui/Button'
import { TransformParamControls } from './TransformParamControls'
import type { Transformation, TransformStep } from '../types'

/** How many steps the backend accepts. Kept in sync with `MAX_CHAIN_LENGTH` in
 *  `app/schemas/data_management/enrich.py`; beyond this each step compounds the
 *  last into something nobody can interpret. */
export const MAX_CHAIN_LENGTH = 5

/** An ordered list of transformations, each fed the previous one's output.
 *
 *  The single-transform case is just a chain of length one, so there is one
 *  control here rather than a "simple" and an "advanced" mode that drift apart.
 *  Order is explicit and reorderable because it changes the result: a moving
 *  average of a lagged series is not a lagged moving average.
 */
export const TransformChainBuilder = memo(function TransformChainBuilder({
  steps, catalog, onChange,
}: {
  steps: TransformStep[]
  catalog: Transformation[]
  onChange: (steps: TransformStep[]) => void
}) {
  const options = catalog.map((t) => ({ value: t.id, label: t.label, hint: t.family }))

  function defaultsFor(id: string): Record<string, number | boolean> {
    const t = catalog.find((x) => x.id === id)
    return Object.fromEntries((t?.params ?? []).map((p) => [p.name, p.default]))
  }

  function setStep(i: number, next: TransformStep) {
    onChange(steps.map((s, j) => (j === i ? next : s)))
  }

  function addStep() {
    // Default to something usable in a model rather than the first id
    // alphabetically, which is `adstock` — the one the model already fits.
    const pick = catalog.find((t) => t.model_fit === 'control_ready') ?? catalog[0]
    if (!pick) return
    onChange([...steps, { transformation: pick.id, params: defaultsFor(pick.id) }])
  }

  function removeStep(i: number) {
    onChange(steps.filter((_, j) => j !== i))
  }

  function move(i: number, delta: number) {
    const j = i + delta
    if (j < 0 || j >= steps.length) return
    const next = [...steps]
    ;[next[i], next[j]] = [next[j], next[i]]
    onChange(next)
  }

  return (
    <div className="min-w-0 space-y-3">
      {steps.map((step, i) => {
        const t = catalog.find((x) => x.id === step.transformation)
        return (
          <div key={i} className="min-w-0 rounded border border-line bg-surface-sunken">
            <div className="flex min-w-0 items-center gap-2 border-b border-line px-3 py-2">
              <span className="shrink-0 font-mono text-[11px] uppercase tracking-widest text-text-muted">
                {i === 0 ? 'Step 1' : `Step ${i + 1}`}
              </span>
              {i > 0 && (
                <span
                  className="flex shrink-0 items-center gap-1 text-xs text-text-muted"
                  title="This step runs on the output of the step above it."
                >
                  <CornerDownRight className="h-3 w-3" />
                  on the result above
                </span>
              )}
              <div className="flex-1" />
              <IconButton
                label="Move up" disabled={i === 0} onClick={() => move(i, -1)}
              >
                <ArrowUp className="h-3.5 w-3.5" />
              </IconButton>
              <IconButton
                label="Move down" disabled={i === steps.length - 1} onClick={() => move(i, 1)}
              >
                <ArrowDown className="h-3.5 w-3.5" />
              </IconButton>
              <IconButton
                label="Remove step"
                disabled={steps.length === 1}
                title={steps.length === 1 ? 'A chain needs at least one step' : 'Remove step'}
                onClick={() => removeStep(i)}
                danger
              >
                <Trash2 className="h-3.5 w-3.5" />
              </IconButton>
            </div>

            <div className="min-w-0 space-y-4 px-3 py-3">
              <Select
                value={step.transformation}
                onChange={(id) => setStep(i, { transformation: id, params: defaultsFor(id) })}
                options={options}
              />
              {t && (
                <p className="rounded bg-surface-2 px-3 py-2 text-xs leading-relaxed text-text-muted">
                  {t.description}
                </p>
              )}
              {t && (
                <TransformParamControls
                  params={t.params}
                  values={step.params}
                  onChange={(name, value) =>
                    setStep(i, { ...step, params: { ...step.params, [name]: value } })
                  }
                />
              )}
            </div>
          </div>
        )
      })}

      <div className="min-w-0 space-y-2">
        <Button
          variant="secondary" size="sm"
          className="w-full"
          disabled={steps.length >= MAX_CHAIN_LENGTH}
          title={
            steps.length >= MAX_CHAIN_LENGTH
              ? `A chain may have at most ${MAX_CHAIN_LENGTH} steps`
              : 'Apply another transformation to the result above'
          }
          onClick={addStep}
        >
          <Plus className="mr-1.5 h-3.5 w-3.5" />
          Add step
        </Button>
        {steps.length > 1 && (
          <p className="min-w-0 text-center text-xs text-text-muted">
            Applied top to bottom — reordering generally changes the result.
          </p>
        )}
      </div>
    </div>
  )
})

function IconButton({ label, title, disabled, danger, onClick, children }: {
  label: string
  title?: string
  disabled?: boolean
  danger?: boolean
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <button
      type="button" onClick={onClick} disabled={disabled}
      aria-label={label} title={title ?? label}
      className={cn(
        'flex h-7 w-7 shrink-0 items-center justify-center rounded text-text-muted',
        'transition-colors duration-[180ms] ease-instrument',
        danger ? 'hover:bg-critical/10 hover:text-critical' : 'hover:bg-surface-2 hover:text-text',
        'disabled:pointer-events-none disabled:opacity-30',
      )}
    >
      {children}
    </button>
  )
}
