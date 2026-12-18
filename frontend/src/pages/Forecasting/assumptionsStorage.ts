import { DEFAULT_SCENARIO_ASSUMPTIONS, type ScenarioAssumptions } from './types'

// Purely a browser-local "remember what I typed last time" convenience —
// never sent anywhere, never shared across accounts/devices. Each scenario/
// optimisation still stores exactly what was actually submitted for it; this
// only pre-fills form fields that stay fully visible and editable before
// submit. Shared between CreateScenarioModal and the Optimizer tab so both
// remember the same last-used assumptions.
const ASSUMPTIONS_STORAGE_KEY = 'mmm-optima:last-scenario-assumptions'

export function loadLastAssumptions(): ScenarioAssumptions {
  try {
    const raw = localStorage.getItem(ASSUMPTIONS_STORAGE_KEY)
    if (raw) return { ...DEFAULT_SCENARIO_ASSUMPTIONS, ...JSON.parse(raw) }
  } catch {
    // ignore malformed/inaccessible storage — fall back to schema defaults
  }
  return DEFAULT_SCENARIO_ASSUMPTIONS
}

// Rates are stored as fractions (0.03) but edited as percentages (3). The
// round-trip through /100 and *100 is not exact in binary floating point, so
// typing "3" would redisplay as 3.0000000000000004. Round at the display edge.
export function rateToPercent(rate: number): number {
  return Math.round(rate * 1e6) / 1e4
}

export function percentToRate(percent: string | number): number {
  const n = typeof percent === 'number' ? percent : parseFloat(percent)
  if (!Number.isFinite(n)) return 0
  return Math.round(n * 1e4) / 1e6
}

export function saveLastAssumptions(assumptions: ScenarioAssumptions): void {
  try {
    localStorage.setItem(ASSUMPTIONS_STORAGE_KEY, JSON.stringify(assumptions))
  } catch {
    // best-effort convenience only — fine if storage is unavailable
  }
}
