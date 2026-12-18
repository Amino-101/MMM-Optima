/**
 * Categorical channel ink. Data only — never chrome, and never `--accent` or
 * `--signal`, which are reserved for structure and for marginal return.
 *
 * The order is not cosmetic. It was chosen by enumerating orderings and
 * running a colour-blind separation check against these exact surfaces:
 * worst adjacent CVD ΔE 13.0, worst normal-vision ΔE 19.3, every slot
 * clearing 3:1 on `--surface-1`. Reordering or substituting a hue breaks
 * that, so assign in this fixed order.
 *
 * Orange is deliberately absent so `--signal` stays reserved.
 */
export const SERIES = [
  'var(--ch-1)', // blue
  'var(--ch-2)', // aqua
  'var(--ch-3)', // violet
  'var(--ch-4)', // green
  'var(--ch-5)', // magenta
  'var(--ch-6)', // yellow
] as const
