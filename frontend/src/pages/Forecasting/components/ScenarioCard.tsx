import { useState } from 'react'
import { Trash2, Download } from 'lucide-react'
import { Card } from '@/components/ui/Card'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { formatCurrency, formatNumber } from '@/lib/utils'
import type { Scenario } from '../types'

interface ScenarioCardProps {
  scenario: Scenario
  selected: boolean
  onView: () => void
  onToggleCompare: (id: string) => void
  onDelete: (id: string) => void
  onOptimize: (totalSpend: number) => void
  onExport?: (id: string) => Promise<void>
}

export function ScenarioCard({
  scenario, selected, onView, onToggleCompare, onDelete, onOptimize, onExport,
}: ScenarioCardProps) {
  const [showDelete, setShowDelete] = useState(false)
  const [exporting, setExporting] = useState(false)

  async function handleExport(e: React.MouseEvent) {
    e.stopPropagation()
    if (!onExport || exporting) return
    setExporting(true)
    try {
      await onExport(scenario.id)
    } finally {
      setExporting(false)
    }
  }

  return (
    <>
      <ConfirmDialog
        open={showDelete}
        title="Delete scenario?"
        description={`"${scenario.name}" will be permanently removed.`}
        confirmLabel="Delete" cancelLabel="Cancel" variant="danger"
        onConfirm={() => { onDelete(scenario.id); setShowDelete(false) }}
        onClose={() => setShowDelete(false)}
      />
      <Card className={`relative flex flex-col transition-colors duration-[180ms] ease-instrument cursor-pointer ${selected ? 'border-accent/60 bg-accent/5' : 'hover:border-line-strong'}`} onClick={onView}>
        <div className="flex items-start justify-between mb-3">
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-text truncate">{scenario.name}</h3>
            {scenario.description && <p className="text-xs text-text-muted mt-0.5 truncate">{scenario.description}</p>}
          </div>
          <div className="ml-2 shrink-0 flex items-center gap-0.5">
            {onExport && (
              <button
                className={`p-1.5 rounded transition-[opacity,background-color,border-color,color] duration-[180ms] ease-instrument ${exporting ? 'text-accent' : 'text-text-muted hover:text-accent-hover hover:bg-accent/10'}`}
                onClick={handleExport}
                title="Export full scenario data (CSV)"
                disabled={exporting}
              >
                <Download className={`h-3.5 w-3.5 ${exporting ? 'animate-pulse' : ''}`} />
              </button>
            )}
            <button
              className="p-1.5 rounded text-text-muted hover:text-critical hover:bg-critical/10 transition-[opacity,background-color,border-color,color] duration-[180ms] ease-instrument"
              onClick={(e) => { e.stopPropagation(); setShowDelete(true) }}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 mb-3">
          <div className="rounded bg-surface-2 p-2.5">
            <p className="text-xs text-text-muted">Predicted KPI</p>
            <p data-numeric className="text-sm font-semibold text-text">{formatNumber(scenario.total_predicted_kpi ?? 0, true)}</p>
          </div>
          <div className="rounded bg-surface-2 p-2.5">
            <p className="text-xs text-text-muted">Media ROI</p>
            <p data-numeric className="text-sm font-semibold text-text">{(scenario.roi ?? 0).toFixed(2)}x</p>
          </div>
          <div className="rounded bg-surface-2 p-2.5">
            <p className="text-xs text-text-muted">Total Spend</p>
            <p data-numeric className="text-sm font-semibold text-text">{formatCurrency(scenario.total_spend ?? 0, true)}</p>
          </div>
          <div className="rounded bg-surface-2 p-2.5">
            <p className="text-xs text-text-muted">Periods</p>
            <p className="text-sm font-semibold text-text">{scenario.n_periods}w</p>
          </div>
        </div>

        <div className="mt-auto flex gap-2" onClick={(e) => e.stopPropagation()}>
          <button
            onClick={() => onToggleCompare(scenario.id)}
            className={`flex-1 rounded border py-1.5 text-xs font-medium transition-colors duration-[180ms] ease-instrument ${
              selected ? 'border-accent text-accent bg-accent/10' : 'border-line text-text-muted hover:border-line-strong hover:text-text'
            }`}
          >
            {selected ? '✓ Compare' : 'Compare'}
          </button>
          <button
            onClick={() => onOptimize(scenario.total_spend ?? 0)}
            className="flex-1 rounded border border-line py-1.5 text-xs font-medium text-text-muted hover:border-accent/60 hover:text-accent-hover hover:bg-accent/10 transition-colors duration-[180ms] ease-instrument"
          >
            Optimize →
          </button>
        </div>
      </Card>
    </>
  )
}
