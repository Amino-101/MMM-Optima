import { useRef, useState, type ReactNode, type MouseEvent } from 'react'
import { Image as ImageIcon, FileText, FileSpreadsheet } from 'lucide-react'
import { ContextMenu, type ContextMenuItem } from '@/components/ui/ContextMenu'
import { exportNodeAsPng, exportRowsAsCsv, exportRowsAsXlsx } from './chartExport'

interface ChartCardProps {
  /** Base filename (without extension) used for every export from this chart. */
  filename: string
  /** Flat rows for CSV/Excel export. Omit (or pass []) if this chart has no tabular data to export. */
  data?: object[]
  children: ReactNode
  className?: string
}

/**
 * Right-click wrapper every chart in the app renders through: adds a context
 * menu to export the chart's own data as CSV/Excel and the rendered chart as
 * a PNG. New charts get this for free by wrapping their plot in ChartCard
 * instead of building export behavior per-chart.
 */
export function ChartCard({ filename, data, children, className }: ChartCardProps) {
  const nodeRef = useRef<HTMLDivElement>(null)
  const [menuPos, setMenuPos] = useState<{ x: number; y: number } | null>(null)

  function handleContextMenu(e: MouseEvent<HTMLDivElement>) {
    e.preventDefault()
    setMenuPos({ x: e.clientX, y: e.clientY })
  }

  const hasData = !!data && data.length > 0

  const items: (ContextMenuItem | 'separator')[] = [
    {
      key: 'png',
      label: 'Export chart as PNG',
      icon: <ImageIcon className="h-3.5 w-3.5" />,
      onClick: () => {
        if (nodeRef.current) exportNodeAsPng(nodeRef.current, filename).catch(console.error)
      },
    },
    'separator',
    {
      key: 'csv',
      label: 'Export data as CSV',
      icon: <FileText className="h-3.5 w-3.5" />,
      disabled: !hasData,
      title: hasData ? undefined : 'No data to export',
      onClick: () => { if (data) exportRowsAsCsv(data as unknown as Record<string, unknown>[], filename) },
    },
    {
      key: 'xlsx',
      label: 'Export data as Excel',
      icon: <FileSpreadsheet className="h-3.5 w-3.5" />,
      disabled: !hasData,
      title: hasData ? undefined : 'No data to export',
      onClick: () => { if (data) exportRowsAsXlsx(data as unknown as Record<string, unknown>[], filename) },
    },
  ]

  return (
    <div ref={nodeRef} data-no-focus-ring onContextMenu={handleContextMenu} className={className}>
      {children}
      {menuPos && (
        <ContextMenu x={menuPos.x} y={menuPos.y} items={items} onClose={() => setMenuPos(null)} />
      )}
    </div>
  )
}
