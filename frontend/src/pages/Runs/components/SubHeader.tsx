import { type ReactNode } from 'react'

export function SubHeader({ children }: { children: ReactNode }) {
  return (
    <div className="bg-surface-sunken px-4 py-2">
      <p className="text-[11px] font-mono font-medium uppercase tracking-wider text-text-muted">{children}</p>
    </div>
  )
}
