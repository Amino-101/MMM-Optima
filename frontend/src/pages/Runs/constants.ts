import { Zap, Building2, Brain, Rocket } from 'lucide-react'
import type { ProfileId } from './types'
import { SERIES } from '@/components/charts/series'

// ---------------------------------------------------------------------------
// Industry-calibrated media type priors (Meridian / MMM literature)
// ---------------------------------------------------------------------------

// Slope capped at 1.0 for all types: Meridian's own shipped default fixes
// slope_m at exactly 1.0 (Deterministic, not even a free parameter) — verified
// against PriorDistribution() in the installed package. Values above 1.0 are
// silently re-centered by meridian_runner.py, so hints must never exceed it.
export const MEDIA_TYPE_HINTS: Record<string, {
  label: string; alpha: number; maxLag: number; ec: number; slope: number
}> = {
  tv:      { label: 'TV',      alpha: 0.70, maxLag: 13, ec: 0.60, slope: 0.80 },
  ooh:     { label: 'OOH',     alpha: 0.65, maxLag: 10, ec: 0.55, slope: 0.85 },
  radio:   { label: 'Radio',   alpha: 0.60, maxLag: 8,  ec: 0.50, slope: 0.90 },
  digital: { label: 'Display', alpha: 0.30, maxLag: 4,  ec: 0.40, slope: 1.00 },
  search:  { label: 'Search',  alpha: 0.20, maxLag: 2,  ec: 0.35, slope: 1.00 },
  social:  { label: 'Social',  alpha: 0.35, maxLag: 5,  ec: 0.45, slope: 1.00 },
}

// ---------------------------------------------------------------------------
// Profile definitions — match backend PRESET_PROFILES exactly
// ---------------------------------------------------------------------------

export const PROFILES: {
  id: ProfileId; label: string; icon: React.ElementType
  chains: number; samples: number; warmup: number; targetAccept: number; treeDepth: number
  chAlpha: number; chMaxLag: number; chEc: number; chSlope: number
  time: string; color: string; border: string; bg: string; detail: string
  when: string
}[] = [
  {
    id: 'quick', label: 'Quick', icon: Zap,
    chains: 2, samples: 300, warmup: 150, targetAccept: 0.75, treeDepth: 10,
    chAlpha: 0.4, chMaxLag: 6, chEc: 0.5, chSlope: 1.0, time: '~2 min',
    color: 'text-good', border: 'border-good', bg: 'bg-good/10',
    detail: 'Fast exploration. Not for final deliverables — R̂ and ESS thresholds may not be met.',
    when: 'Use for: data sanity checks, channel QA, prior sensitivity exploration.',
  },
  {
    id: 'default', label: 'Default', icon: Rocket,
    chains: 4, samples: 1000, warmup: 500, targetAccept: 0.80, treeDepth: 10,
    chAlpha: 0.5, chMaxLag: 8, chEc: 0.5, chSlope: 1.0, time: '~10 min',
    color: 'text-accent', border: 'border-accent', bg: 'bg-accent/10',
    detail: 'Balanced for most projects. Meets R̂ < 1.01 on 50–200 weekly periods with 5–15 channels.',
    when: 'Use for: standard client deliverables, well-curated datasets.',
  },
  {
    id: 'big_company', label: 'Big Company', icon: Building2,
    chains: 4, samples: 2000, warmup: 1000, targetAccept: 0.85, treeDepth: 12,
    chAlpha: 0.6, chMaxLag: 13, chEc: 0.5, chSlope: 0.9, time: '~20 min',
    color: 'text-warning', border: 'border-warning', bg: 'bg-warning/10',
    detail: 'Production-grade. Longer carry-over window suits TV-heavy and multi-geo campaigns.',
    when: 'Use for: 15+ channels, TV/OOH-heavy mix, multi-country datasets, when Default shows R̂ > 1.01.',
  },
  {
    id: 'expert', label: 'Expert', icon: Brain,
    chains: 8, samples: 4000, warmup: 2000, targetAccept: 0.90, treeDepth: 12,
    chAlpha: 0.5, chMaxLag: 8, chEc: 0.5, chSlope: 1.0, time: '~45 min',
    color: 'text-critical', border: 'border-critical', bg: 'bg-critical/10',
    detail: '8 independent chains for robust R̂ diagnostics. Full posterior — minimum ESS > 1,000.',
    when: 'Use for: publications, regulatory filings, high-stakes budget decisions.',
  },
]

export const CH_COLORS = SERIES
