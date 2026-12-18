import { useState, useMemo, useEffect, useRef, type ReactNode, type MouseEvent } from 'react'
import { Search, Image as ImageIcon, FileText, FileSpreadsheet } from 'lucide-react'
import { ContextMenu, type ContextMenuItem } from '@/components/ui/ContextMenu'
import { exportNodeAsPng, exportRowsAsCsv, exportRowsAsXlsx } from './chartExport'

/**
 * Centralised chart container — wraps every chart in the app that needs any
 * combination of: channel filter, pagination, log-scale toggle, and right-
 * click export (PNG / CSV / Excel).
 *
 * Items-based usage (bar charts with one row per channel/entity):
 *   Pass `items`, `filterKey`, `pageSize`.
 *   The component filters + paginates internally and passes `pageItems` to
 *   the render child. Filter resets page automatically.
 *
 * Log scale toggle:
 *   Pass `isLog` + `onLogChange` together to show the LOG button. The caller
 *   owns the state so it can conditionally show/hide the toggle (e.g. hide it
 *   when a metric switch makes log meaningless). When both are undefined the
 *   button is simply not rendered.
 *
 * Header extras:
 *   Pass `headerActions` to inject anything between the title row and the
 *   subtitle (e.g. metric-switch tab pills).
 *
 * Export:
 *   Right-click anywhere on the chart body for PNG / CSV / Excel. Pass
 *   `exportData` (flat row array) to enable CSV/Excel; PNG is always available.
 */

interface ChartPanelProps<T> {
  title: string
  subtitle?: string
  /** Rendered between the title row and the subtitle (e.g. metric-switch tabs). */
  headerActions?: ReactNode

  // ── Export ───────────────────────────────────────────────────────────────
  filename: string
  exportData?: object[]

  // ── Items (filter + pagination) ──────────────────────────────────────────
  items: T[]
  /** Enables the search input; return the string to match the filter against. */
  filterKey?: (item: T) => string
  /** Enables pagination with N items per page; omit for no pagination. */
  pageSize?: number
  /**
   * Bump this value to reset page (and filter) when the item set semantically
   * changes — e.g. when a metric switch reorders `items`.
   */
  resetKey?: string | number

  // ── Log scale (controlled by caller) ─────────────────────────────────────
  /** Current log-scale state. Provide together with `onLogChange` to show the LOG button. */
  isLog?: boolean
  /** Called when the user clicks the LOG button. Provide together with `isLog`. */
  onLogChange?: (next: boolean) => void

  // ── Chart renderer ───────────────────────────────────────────────────────
  /**
   * Render the chart given the already-filtered-and-paged items and the
   * current log-scale flag. The log flag is `false` when the toggle is hidden.
   */
  children: (pageItems: T[], isLog: boolean) => ReactNode

  /** Shown when the items list is empty or all items are filtered out. */
  emptyMessage?: string

  className?: string
}

export function ChartPanel<T>({
  title, subtitle, headerActions,
  filename, exportData,
  items, filterKey, pageSize, resetKey,
  isLog, onLogChange,
  children,
  emptyMessage,
  className,
}: ChartPanelProps<T>) {
  const nodeRef = useRef<HTMLDivElement>(null)
  const [menuPos, setMenuPos] = useState<{ x: number; y: number } | null>(null)
  const [filter, setFilter] = useState('')
  const [page, setPage] = useState(0)

  // Reset page (and filter) when the caller signals the item set changed.
  useEffect(() => { setPage(0); setFilter('') }, [resetKey])

  function handleFilterChange(v: string) {
    setFilter(v)
    setPage(0)
  }

  const filtered = useMemo(() => {
    if (!filterKey || !filter.trim()) return items
    const q = filter.toLowerCase()
    return items.filter((item) => filterKey(item).toLowerCase().includes(q))
  }, [items, filterKey, filter])

  const totalPages = pageSize ? Math.max(1, Math.ceil(filtered.length / pageSize)) : 1
  const safePage   = Math.min(page, Math.max(0, totalPages - 1))
  const pageItems  = pageSize ? filtered.slice(safePage * pageSize, (safePage + 1) * pageSize) : filtered

  // ── Export context menu ───────────────────────────────────────────────────
  const hasData = !!exportData && exportData.length > 0
  const menuItems: (ContextMenuItem | 'separator')[] = [
    {
      key: 'png', label: 'Export chart as PNG',
      icon: <ImageIcon className="h-3.5 w-3.5" />,
      onClick: () => { if (nodeRef.current) exportNodeAsPng(nodeRef.current, filename).catch(console.error) },
    },
    'separator',
    {
      key: 'csv', label: 'Export data as CSV',
      icon: <FileText className="h-3.5 w-3.5" />,
      disabled: !hasData,
      title: hasData ? undefined : 'No tabular data to export',
      onClick: () => { if (exportData) exportRowsAsCsv(exportData as Record<string, unknown>[], filename) },
    },
    {
      key: 'xlsx', label: 'Export data as Excel',
      icon: <FileSpreadsheet className="h-3.5 w-3.5" />,
      disabled: !hasData,
      title: hasData ? undefined : 'No tabular data to export',
      onClick: () => { if (exportData) exportRowsAsXlsx(exportData as Record<string, unknown>[], filename) },
    },
  ]

  function handleContextMenu(e: MouseEvent<HTMLDivElement>) {
    e.preventDefault()
    setMenuPos({ x: e.clientX, y: e.clientY })
  }

  const showLog    = isLog !== undefined && onLogChange !== undefined
  const showFilter = filterKey !== undefined
  const showPager  = pageSize !== undefined && totalPages > 1

  return (
    <div className={`rounded-md border border-line bg-surface-1 ${className ?? ''}`}>

      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <div className="px-5 pt-5 pb-4">
        <div className="flex items-center justify-between gap-3">
          {/* Left: title only */}
          <h3 className="shrink-0 text-sm font-semibold text-text">{title}</h3>
          {/* Right: action tabs + LOG toggle + filter input */}
          <div className="flex shrink-0 items-center gap-2">
            {headerActions && <div className="flex items-center">{headerActions}</div>}
            {showLog && (
              <button
                type="button"
                onClick={() => onLogChange!(!isLog)}
                className={`select-none rounded px-1.5 py-0.5 text-[11px] font-mono transition-colors duration-[180ms] ease-instrument ${
                  isLog
                    ? 'bg-accent/20 text-accent ring-1 ring-accent/30'
                    : 'text-text-muted hover:bg-surface-2 hover:text-text-secondary'
                }`}
                title={isLog ? 'Switch to linear scale' : 'Switch to logarithmic scale'}
              >
                LOG
              </button>
            )}
            {showFilter && (
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-text-muted" />
                <input
                  type="text"
                  data-filter
                  placeholder="Filter channels…"
                  value={filter}
                  onChange={(e) => handleFilterChange(e.target.value)}
                  className="w-36 rounded border border-control-border bg-surface-sunken py-1 pl-6 pr-2 text-xs text-text placeholder:text-text-muted"
                />
              </div>
            )}
          </div>
        </div>
        {subtitle && <p className="mt-1 text-xs text-text-muted">{subtitle}</p>}
      </div>

      {/* ── Chart body (right-click → export) ─────────────────────────────── */}
      <div ref={nodeRef} data-no-focus-ring onContextMenu={handleContextMenu} className="px-5 pb-5">
        {filtered.length === 0 ? (
          <p className="py-8 text-center text-xs text-text-muted">{emptyMessage ?? 'No channels match your filter.'}</p>
        ) : (
          children(pageItems, isLog ?? false)
        )}
      </div>

      {/* ── Pagination — inside card, Table-style ──────────────────────────── */}
      {showPager && filtered.length > 0 && (
        <div className="flex items-center justify-between border-t border-surface-3 px-5 py-3">
          <span className="text-xs text-text-muted">
            Page {safePage + 1} of {totalPages}
          </span>
          <div className="flex gap-1">
            <button
              type="button"
              disabled={safePage === 0}
              onClick={() => setPage(safePage - 1)}
              className="rounded border border-line px-2 py-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text disabled:cursor-not-allowed disabled:opacity-30"
            >
              ← Prev
            </button>
            <button
              type="button"
              disabled={safePage >= totalPages - 1}
              onClick={() => setPage(safePage + 1)}
              className="rounded border border-line px-2 py-1 text-xs text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-line-strong hover:text-text disabled:cursor-not-allowed disabled:opacity-30"
            >
              Next →
            </button>
          </div>
        </div>
      )}

      {menuPos && (
        <ContextMenu x={menuPos.x} y={menuPos.y} items={menuItems} onClose={() => setMenuPos(null)} />
      )}
    </div>
  )
}
