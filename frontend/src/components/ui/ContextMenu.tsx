import { useEffect, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

export interface ContextMenuItem {
  key: string
  label: string
  icon?: ReactNode
  onClick: () => void
  disabled?: boolean
  title?: string
  variant?: 'default' | 'danger'
}

interface ContextMenuProps {
  x: number
  y: number
  items: (ContextMenuItem | 'separator')[]
  onClose: () => void
}

/** Right-click menu positioned at a viewport (x, y). Closes on outside
 *  click, Escape, or scroll — caller owns the open/closed state and just
 *  stops rendering this when it should disappear. */
export function ContextMenu({ x, y, items, onClose }: ContextMenuProps) {
  useEffect(() => {
    const handleDismiss = () => onClose()
    const handleEsc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('click', handleDismiss)
    document.addEventListener('keydown', handleEsc)
    document.addEventListener('scroll', handleDismiss, true)
    return () => {
      document.removeEventListener('click', handleDismiss)
      document.removeEventListener('keydown', handleEsc)
      document.removeEventListener('scroll', handleDismiss, true)
    }
  }, [onClose])

  const left = Math.min(x, window.innerWidth - 220)
  const top = Math.min(y, window.innerHeight - 160)

  return (
    <div
      onClick={(e) => e.stopPropagation()}
      onContextMenu={(e) => e.preventDefault()}
      style={{ top, left }}
      className="fixed z-50 min-w-[200px] rounded border border-line bg-surface-1 py-1 shadow-xl"
    >
      {items.map((item, i) =>
        item === 'separator' ? (
          <div key={`separator-${i}`} className="my-1 h-px bg-surface-2" />
        ) : (
          <button
            key={item.key}
            disabled={item.disabled}
            title={item.title}
            onClick={() => { if (!item.disabled) item.onClick() }}
            className={cn(
              'flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs transition-colors duration-[180ms] ease-instrument',
              item.variant === 'danger'
                ? 'text-critical hover:bg-critical/10'
                : 'text-text hover:bg-surface-2',
              'disabled:cursor-not-allowed disabled:text-text-muted disabled:hover:bg-transparent'
            )}
          >
            {item.icon}
            {item.label}
          </button>
        )
      )}
    </div>
  )
}
