import { AlertTriangle } from 'lucide-react'

export function SliderRow({ label, desc, value, min, max, step, fmt, onChange, warn }: {
  label: string; desc?: string; value: number; min: number; max: number
  step: number; fmt?: (v: number) => string; onChange: (v: number) => void; warn?: string
}) {
  return (
    <div className="px-4 py-2.5">
      <div className="flex items-center gap-3">
        <span className="w-44 shrink-0 text-xs text-text-secondary">{label}</span>
        <input type="range" min={min} max={max} step={step} value={value}
          onChange={(e) => onChange(parseFloat(e.target.value))}
          className="flex-1 cursor-pointer accent-[var(--accent)]" style={{ height: '4px' }} />
        <span className="w-12 shrink-0 text-right font-mono text-xs text-accent">
          {fmt ? fmt(value) : value}
        </span>
      </div>
      {desc && <p className="mt-1 text-xs leading-relaxed text-text-muted">{desc}</p>}
      {warn && (
        <div className="mt-1 flex items-start gap-1">
          <AlertTriangle className="mt-px h-3 w-3 shrink-0 text-warning" />
          <p className="text-xs text-warning">{warn}</p>
        </div>
      )}
    </div>
  )
}
