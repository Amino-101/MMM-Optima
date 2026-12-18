export function Stepper({ value, min, max, step = 1, onChange }: {
  value: number; min: number; max: number; step?: number; onChange: (v: number) => void
}) {
  return (
    <div className="flex items-center gap-1">
      <button type="button" onClick={() => onChange(Math.max(min, +(value - step).toFixed(10)))}
        className="flex h-6 w-6 shrink-0 items-center justify-center rounded border border-line bg-surface-2 text-xs text-text-secondary hover:bg-line">−</button>
      <span className="w-14 text-center font-mono text-xs text-text">{value}</span>
      <button type="button" onClick={() => onChange(Math.min(max, +(value + step).toFixed(10)))}
        className="flex h-6 w-6 shrink-0 items-center justify-center rounded border border-line bg-surface-2 text-xs text-text-secondary hover:bg-line">+</button>
    </div>
  )
}
