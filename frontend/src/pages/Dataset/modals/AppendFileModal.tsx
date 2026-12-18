import { useState, memo } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Upload, X } from 'lucide-react'
import { datasetsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { ErrorBanner } from '@/components/ui/ErrorBanner'

export const AppendFileModal = memo(function AppendFileModal({
  open, onClose, title, hint, datasetId, mode, onDone,
}: {
  open: boolean
  onClose: () => void
  title: string
  hint: string
  datasetId: string
  mode: 'kpi' | 'controls'
  onDone: () => void
}) {
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState('')

  const mut = useMutation({
    mutationFn: () => {
      if (!file) throw new Error('Select a file first')
      return mode === 'kpi'
        ? datasetsApi.appendKpi(datasetId, file)
        : datasetsApi.appendControls(datasetId, file)
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['dataset', datasetId] })
      qc.invalidateQueries({ queryKey: ['dataset-stats', datasetId] })
      qc.invalidateQueries({ queryKey: ['dataset-viz', datasetId] })
      onDone(); handleClose()
    },
    onError: (err: unknown) => setError(getErrorMessage(err, 'Upload failed.')),
  })

  function handleClose() { setFile(null); setError(''); mut.reset(); onClose() }

  return (
    <Modal open={open} onClose={handleClose} title={title} className="max-w-md"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button loading={mut.isPending} disabled={!file} onClick={() => mut.mutate()}>Upload</Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="rounded bg-surface-2 px-3 py-2 text-xs leading-relaxed text-text-muted">{hint}</p>
        <div className="flex flex-col gap-1.5">
          <label className="text-xs font-medium text-text-secondary">CSV File</label>
          <label className={cn(
            'flex cursor-pointer items-center gap-3 rounded border px-3 py-2.5 text-sm transition-colors duration-[180ms] ease-instrument',
            file ? 'border-accent/40 bg-accent/5 text-text'
                 : 'border-dashed border-line text-text-muted hover:border-accent/40 hover:text-text-secondary'
          )}>
            <Upload className={cn('h-4 w-4 shrink-0', file ? 'text-accent' : 'text-text-muted')} />
            <span className="flex-1 truncate">{file ? file.name : 'Click to upload CSV'}</span>
            {file && (
              <button type="button" onClick={(e) => { e.preventDefault(); setFile(null) }}
                className="shrink-0 rounded p-0.5 text-text-muted hover:text-critical">
                <X className="h-3.5 w-3.5" />
              </button>
            )}
            <input type="file" accept=".csv" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
        </div>
        <ErrorBanner message={error} />
      </div>
    </Modal>
  )
})
