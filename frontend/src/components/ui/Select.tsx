import { useState, useRef, useEffect, useCallback, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'
import { cn } from '@/lib/utils'

export interface SelectOption {
  value: string
  label: string
  /** Dimmer text on the right of the row — a type, a sample, a unit. */
  hint?: ReactNode
  disabled?: boolean
}

interface SelectProps {
  label?: string
  value: string
  onChange: (value: string) => void
  options: SelectOption[]
  placeholder?: string
  error?: string
  disabled?: boolean
  className?: string
  /** Shown in place of the list when there is nothing to choose from. */
  emptyMessage?: string
  /** `sm` for a select nested inside a list row, where a full-height control
   *  would set the row height and make the list twice as tall as it needs. */
  size?: 'sm' | 'md'
}

/**
 * Single-select dropdown.
 *
 * The list renders in a portal, positioned against the trigger, rather than as
 * an absolutely-positioned child. That is not a style preference: `Modal`'s
 * body is `overflow-y-auto`, which clips absolutely-positioned descendants, so
 * an in-flow popover was being cut off — invisible for a field near the bottom
 * of a dialog, and scrolling away from its own trigger otherwise. Every Select
 * in the app sits inside a modal or a scrolling panel somewhere, so this is
 * fixed once here.
 */
export function Select({
  label,
  value,
  onChange,
  options,
  placeholder = 'Select…',
  error,
  disabled,
  className,
  emptyMessage = 'Nothing to choose from',
  size = 'md',
}: SelectProps) {
  const [open, setOpen] = useState(false)
  const [rect, setRect] = useState<DOMRect | null>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const listRef = useRef<HTMLDivElement>(null)

  const place = useCallback(() => {
    if (triggerRef.current) setRect(triggerRef.current.getBoundingClientRect())
  }, [])

  useEffect(() => {
    if (!open) return
    place()

    function onPointerDown(e: MouseEvent) {
      const target = e.target as Node
      // The list is portalled out of the trigger's subtree, so "outside" has
      // to be tested against both.
      if (triggerRef.current?.contains(target) || listRef.current?.contains(target)) return
      setOpen(false)
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKey)
    // Follow the trigger while the dialog behind it scrolls; `true` catches
    // scrolls on any ancestor, not just the window.
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [open, place])

  const selected = options.find((o) => o.value === value)

  // Flip above the trigger when the space below cannot hold the list.
  const MAX_LIST = 224 // matches max-h-56
  const below = rect ? window.innerHeight - rect.bottom - 8 : 0
  const above = rect ? rect.top - 8 : 0
  const flip = rect != null && below < Math.min(MAX_LIST, 160) && above > below

  return (
    <div className={cn('flex flex-col gap-1.5', className)}>
      {label && <label className="text-xs font-medium text-text-secondary">{label}</label>}
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        title={selected?.label ?? placeholder}
        className={cn(
          'flex w-full items-center justify-between gap-2 rounded border border-control-border bg-surface-1 transition-colors duration-[180ms] ease-instrument',
          size === 'sm' ? 'px-2 py-1 text-xs' : 'px-3 py-2 text-sm',
          'focus-visible:border-accent',
          'disabled:cursor-not-allowed disabled:opacity-50',
          selected ? 'text-text' : 'text-text-muted',
          error && 'border-critical',
        )}
      >
        <span className="truncate">{selected?.label ?? placeholder}</span>
        <ChevronDown
          className={cn(
            'shrink-0 text-text-muted transition-transform duration-[280ms] ease-instrument',
            size === 'sm' ? 'h-3 w-3' : 'h-3.5 w-3.5',
            open && 'rotate-180',
          )}
        />
      </button>

      {open && rect && createPortal(
        <div
          ref={listRef}
          role="listbox"
          style={{
            position: 'fixed',
            left: rect.left,
            width: rect.width,
            ...(flip
              ? { bottom: window.innerHeight - rect.top + 4 }
              : { top: rect.bottom + 4 }),
            maxHeight: Math.max(120, Math.min(MAX_LIST, flip ? above : below)),
          }}
          className="z-[100] overflow-y-auto rounded border border-line bg-surface-1 shadow-2xl"
        >
          {options.length === 0 ? (
            <p className="px-3 py-3 text-center text-xs text-text-muted">{emptyMessage}</p>
          ) : (
            options.map((o) => {
              const isSelected = o.value === value
              return (
                <button
                  key={o.value}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  disabled={o.disabled}
                  // The list is only as wide as its trigger, so a long column
                  // name truncates; hovering has to be able to show it.
                  title={typeof o.label === 'string' ? o.label : undefined}
                  onClick={() => {
                    onChange(o.value)
                    setOpen(false)
                  }}
                  className={cn(
                    'flex w-full items-center gap-2 text-left transition-colors duration-[180ms] ease-instrument',
                    size === 'sm' ? 'px-2 py-1.5 text-xs' : 'px-3 py-2 text-sm',
                    'disabled:cursor-not-allowed disabled:opacity-40',
                    isSelected ? 'bg-accent/10 text-accent' : 'text-text hover:bg-surface-2',
                  )}
                >
                  <Check
                    className={cn(
                      'shrink-0',
                      size === 'sm' ? 'h-3 w-3' : 'h-3.5 w-3.5',
                      isSelected ? 'opacity-100' : 'opacity-0',
                    )}
                  />
                  <span className="min-w-0 flex-1 truncate">{o.label}</span>
                  {o.hint && (
                    <span className="shrink-0 text-xs text-text-muted">{o.hint}</span>
                  )}
                </button>
              )
            })
          )}
        </div>,
        document.body,
      )}

      {error && <p className="text-xs text-critical">{error}</p>}
    </div>
  )
}
