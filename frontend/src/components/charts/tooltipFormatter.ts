import type { ComponentProps, ReactNode } from 'react'
import type { Tooltip } from 'recharts'

/**
 * Adapt a chart's narrow tooltip formatter to the signature Recharts declares.
 *
 * Recharts v3 types `formatter` as
 * `(value: ValueType, name: NameType, item, index, payload) => ReactNode | [ReactNode, ReactNode]`,
 * where `ValueType` is `number | string | Array<…> | undefined`. Every chart in
 * this app plots numbers and wants to write `(v) => [v.toFixed(1), name]`,
 * which is narrower than what Recharts promises to pass — so each one was a
 * type error.
 *
 * Coercing here rather than casting at seventeen call sites means the
 * assumption ("these series are numeric") is stated once, and a series that
 * turns out not to be numeric yields `NaN` in one place instead of throwing
 * from whichever chart happened to be on screen.
 */
type TooltipFormatter = NonNullable<ComponentProps<typeof Tooltip>['formatter']>

/**
 * The per-series entry Recharts passes third. Only `payload` — the original
 * row — is ever read here, so that is all this promises; anything else stays
 * `unknown` rather than pretending to a shape Recharts may change.
 */
export interface TooltipEntry {
  payload?: Record<string, unknown>
  [key: string]: unknown
}

export function numericTooltip(
  render: (value: number, name: string, item: TooltipEntry) => [ReactNode, ReactNode],
): TooltipFormatter {
  return ((value: unknown, name: unknown, item: unknown) =>
    render(
      toNumber(value),
      name == null ? '' : String(name),
      (item ?? {}) as TooltipEntry,
    )) as TooltipFormatter
}

function toNumber(value: unknown): number {
  if (typeof value === 'number') return value
  // Recharts hands stacked/range series through as a tuple; the last entry is
  // the one the row is labelled with.
  if (Array.isArray(value)) return toNumber(value[value.length - 1])
  const n = Number(value)
  return Number.isFinite(n) ? n : NaN
}
