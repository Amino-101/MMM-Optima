import { memo } from 'react'

/**
 * Labels for a Recharts category axis (the channel/scenario names down the
 * left of every horizontal bar chart).
 *
 * A category label is anchored at its end and grows *leftwards* into the axis
 * gutter, so anything wider than that gutter is clipped by the plot edge —
 * you lose the first letters, not the last, which reads as a rendering fault
 * rather than as truncation. Recharts' default tick does not truncate at all,
 * so every one of these axes had the same exposure.
 *
 * The fix is to derive the character budget from the width the axis actually
 * reserves, so a label is ellipsised before it can reach the edge, and to
 * hang the full name off a <title> so nothing is lost.
 *
 * IBM Plex Mono is monospaced at 0.6em, so "how many glyphs fit" is
 * arithmetic here rather than a guess. Change the face and ADVANCE changes
 * with it — that constant is the only thing tying these two together.
 */
const ADVANCE = 0.6
const GUTTER = 8 // breathing room between the label and the plot area

export const CATEGORY_FONT_SIZE = 11

/** Widest label that fits, clamped. Pass the same result to the axis's
 *  `width` and to the tick's `axisWidth` so the two cannot drift apart. */
export function categoryAxisWidth(
  labels: readonly (string | null | undefined)[],
  { min = 80, max = 160, fontSize = CATEGORY_FONT_SIZE }: { min?: number; max?: number; fontSize?: number } = {},
): number {
  const longest = labels.reduce<number>((n, l) => Math.max(n, (l ?? '').length), 0)
  return Math.round(Math.min(max, Math.max(min, longest * fontSize * ADVANCE + GUTTER)))
}

interface CategoryTickProps {
  x?: number
  y?: number
  payload?: { value?: string }
  /** The axis's own `width`. Everything past what it holds is ellipsised. */
  axisWidth?: number
  fontSize?: number
}

export const CategoryTick = memo(function CategoryTick({
  x, y, payload, axisWidth = 160, fontSize = CATEGORY_FONT_SIZE,
}: CategoryTickProps) {
  const name = payload?.value ?? ''
  // -1 leaves room for the ellipsis itself.
  const max = Math.max(4, Math.floor((axisWidth - GUTTER) / (fontSize * ADVANCE)) - 1)
  const truncated = name.length > max
  const display = truncated ? name.slice(0, max) + '…' : name
  return (
    <g transform={`translate(${x},${y})`}>
      {truncated && <title>{name}</title>}
      <text x={0} y={0} dy={4} textAnchor="end" fill="var(--text-secondary)" fontSize={fontSize}>
        {display}
      </text>
    </g>
  )
})
