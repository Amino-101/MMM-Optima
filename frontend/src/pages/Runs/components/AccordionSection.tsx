import { type ReactNode } from 'react'
import { ChevronDown } from 'lucide-react'
import { cn } from '@/lib/utils'

export function AccordionSection({ title, badge, open, onToggle, children }: {
  title: string; badge?: string; open: boolean; onToggle: () => void; children: ReactNode
}) {
  return (
    <div className="overflow-hidden rounded border border-line">
      <button type="button" onClick={onToggle}
        className="flex w-full items-center justify-between px-4 py-3 text-left transition-colors duration-[180ms] ease-instrument hover:bg-surface-2">
        <span className="text-xs font-semibold text-text">{title}</span>
        <div className="flex items-center gap-2">
          {badge && <span className="text-xs font-medium text-accent">{badge}</span>}
          <ChevronDown className={cn('h-3.5 w-3.5 text-text-muted transition-transform duration-[280ms] ease-instrument', open && 'rotate-180')} />
        </div>
      </button>
      {open && <div className="divide-y divide-surface-2 border-t border-surface-2">{children}</div>}
    </div>
  )
}
