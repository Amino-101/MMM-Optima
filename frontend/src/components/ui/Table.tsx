import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { ArrowUp, ArrowDown, ChevronsUpDown, FileText, FileSpreadsheet } from 'lucide-react'
import { cn } from '@/lib/utils'
import { ContextMenu, type ContextMenuItem } from './ContextMenu'
import { exportRowsAsCsv, exportRowsAsXlsx } from '@/components/charts/chartExport'

export interface TableColumn<T> {
  key: string
  header: string
  align?: 'left' | 'right' | 'center'
  /** Tailwind width class for the column's <col>, e.g. "w-[28%]". Omit to let the browser distribute space evenly. */
  width?: string
  sortable?: boolean
  /** Value compared when sorting by this column. Required for sortable columns. */
  sortValue?: (row: T) => number | string
  /** Value written to CSV/Excel exports. Falls back to sortValue when omitted. */
  exportValue?: (row: T) => string | number
  render: (row: T) => ReactNode
}

interface TableProps<T> {
  columns: TableColumn<T>[]
  rows: T[]
  rowKey: (row: T) => string
  emptyMessage?: string
  /** Enables the right-click "Export as CSV / Excel" menu, using this as the base filename. Omit when an ancestor (e.g. ChartCard) already provides export for the same data. */
  exportFilename?: string
  defaultSort?: { key: string; dir: 'asc' | 'desc' }
  onRowClick?: (row: T) => void
  className?: string
  /** Tighter padding/text size for tables embedded in already-dense layouts. */
  dense?: boolean
  /** Enables built-in pagination, sorted-then-sliced so sort always applies to the full set. */
  pageSize?: number
  /** Bump this (e.g. pass the active search string) to reset back to page 1 when the caller's filter changes. */
  resetKey?: string | number
}

/**
 * Generic sortable data table with an optional right-click CSV/Excel export
 * menu (mirrors ChartCard's export UX) and optional built-in pagination.
 * Callers own filtering — pass the filtered (not yet paginated) rows and
 * this component sorts, paginates, and exports consistently on top of that.
 */
export function Table<T>({
  columns, rows, rowKey, emptyMessage = 'No data', exportFilename, defaultSort, onRowClick, className, dense,
  pageSize, resetKey,
}: TableProps<T>) {
  const [sort, setSort] = useState<{ key: string; dir: 'asc' | 'desc' } | null>(defaultSort ?? null)
  const [menuPos, setMenuPos] = useState<{ x: number; y: number } | null>(null)
  const [page, setPage] = useState(0)

  useEffect(() => { setPage(0) }, [resetKey])

  const sortedRows = useMemo(() => {
    if (!sort) return rows
    const col = columns.find((c) => c.key === sort.key)
    if (!col?.sortValue) return rows
    const dir = sort.dir === 'asc' ? 1 : -1
    return [...rows].sort((a, b) => {
      const av = col.sortValue!(a)
      const bv = col.sortValue!(b)
      if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * dir
      return String(av).localeCompare(String(bv)) * dir
    })
  }, [rows, sort, columns])

  const totalPages = pageSize ? Math.max(1, Math.ceil(sortedRows.length / pageSize)) : 1
  const safePage = Math.min(page, totalPages - 1)
  const pagedRows = pageSize ? sortedRows.slice(safePage * pageSize, (safePage + 1) * pageSize) : sortedRows

  function toggleSort(col: TableColumn<T>) {
    if (!col.sortable) return
    setSort((prev) => {
      if (!prev || prev.key !== col.key) return { key: col.key, dir: 'desc' }
      if (prev.dir === 'desc') return { key: col.key, dir: 'asc' }
      return null
    })
  }

  const buildExportRows = () => sortedRows.map((row) => {
    const out: Record<string, unknown> = {}
    for (const col of columns) {
      const getValue = col.exportValue ?? col.sortValue
      if (getValue) out[col.header] = getValue(row)
    }
    return out
  })

  const menuItems: (ContextMenuItem | 'separator')[] = exportFilename ? [
    {
      key: 'csv', label: 'Export as CSV', icon: <FileText className="h-3.5 w-3.5" />,
      disabled: rows.length === 0,
      title: rows.length === 0 ? 'No data to export' : undefined,
      onClick: () => exportRowsAsCsv(buildExportRows(), exportFilename),
    },
    {
      key: 'xlsx', label: 'Export as Excel', icon: <FileSpreadsheet className="h-3.5 w-3.5" />,
      disabled: rows.length === 0,
      title: rows.length === 0 ? 'No data to export' : undefined,
      onClick: () => exportRowsAsXlsx(buildExportRows(), exportFilename),
    },
  ] : []

  const cellPad = dense ? 'px-3 py-2' : 'px-4 py-3'
  const headPad = dense ? 'px-3 py-2' : 'px-4 py-2.5'
  const textSize = dense ? 'text-xs' : 'text-sm'

  return (
    <div className={className}>
    <div
      data-no-focus-ring
      className="overflow-x-auto rounded border border-line"
      onContextMenu={exportFilename ? (e) => { e.preventDefault(); setMenuPos({ x: e.clientX, y: e.clientY }) } : undefined}
    >
      <table className={cn('w-full min-w-max', columns.some((c) => c.width) && 'table-fixed', textSize)}>
        {columns.some((c) => c.width) && (
          <colgroup>
            {columns.map((c) => <col key={c.key} className={c.width} />)}
          </colgroup>
        )}
        <thead>
          <tr className="border-b border-line bg-surface-sunken">
            {columns.map((c) => (
              <th
                key={c.key}
                onClick={() => toggleSort(c)}
                className={cn(
                  'truncate text-[11px] font-mono font-medium uppercase tracking-wide text-text-muted',
                  headPad,
                  c.align === 'right' ? 'text-right' : c.align === 'center' ? 'text-center' : 'text-left',
                  c.sortable && 'cursor-pointer select-none transition-colors duration-[180ms] ease-instrument hover:text-text-secondary'
                )}
              >
                <span className={cn('inline-flex items-center gap-1', c.align === 'right' && 'flex-row-reverse')}>
                  {c.header}
                  {c.sortable && (
                    sort?.key === c.key
                      ? sort.dir === 'desc' ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />
                      : <ChevronsUpDown className="h-3 w-3 opacity-30" />
                  )}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {pagedRows.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className={cn('text-center text-xs text-text-muted', cellPad)}>{emptyMessage}</td>
            </tr>
          ) : pagedRows.map((row) => (
            <tr
              key={rowKey(row)}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              className={cn('border-b border-surface-3 transition-colors duration-[180ms] ease-instrument hover:bg-surface-2', onRowClick && 'cursor-pointer')}
            >
              {columns.map((c) => (
                <td
                  key={c.key}
                  className={cn('truncate', cellPad, c.align === 'right' ? 'text-right' : c.align === 'center' ? 'text-center' : 'text-left')}
                >
                  {c.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {menuPos && exportFilename && (
        <ContextMenu x={menuPos.x} y={menuPos.y} items={menuItems} onClose={() => setMenuPos(null)} />
      )}
    </div>
    {pageSize && totalPages > 1 && (
      <div className="mt-2 flex items-center justify-between">
        <span className="text-xs text-text-muted">Page {safePage + 1} of {totalPages}</span>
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
    </div>
  )
}
