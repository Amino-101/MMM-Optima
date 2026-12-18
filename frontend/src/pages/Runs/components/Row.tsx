import { type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'

export function Row({ label, desc, children, warn }: { label: string; desc?: string; children: ReactNode; warn?: string }) {
  return (
    <div className="flex items-start justify-between gap-4 px-4 py-2.5">
      <div className="min-w-0 flex-1">
        <p className="text-xs text-text-secondary">{label}</p>
        {desc && <p className="mt-0.5 text-xs leading-relaxed text-text-muted">{desc}</p>}
        {warn && (
          <div className="mt-1 flex items-start gap-1">
            <AlertTriangle className="mt-px h-3 w-3 shrink-0 text-warning" />
            <p className="text-xs text-warning">{warn}</p>
          </div>
        )}
      </div>
      <div className="shrink-0 pt-0.5">{children}</div>
    </div>
  )
}
