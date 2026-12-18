import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, Database, FlaskConical, Trash2 } from 'lucide-react'
import { datasetsApi } from '@/lib/api'
import { PageHeader } from '@/components/layout/PageHeader'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { PageLoader } from '@/components/ui/Spinner'
import { DatasetDetail } from './components/DatasetDetail'
import { ImportDatasetModal } from './modals/ImportDatasetModal'
import { DummyDataModal } from './modals/DummyDataModal'
import { FREQ_STYLE } from './constants'
import type { Dataset } from './types'

export function DatasetPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const qc = useQueryClient()

  const [selected, setSelected] = useState<Dataset | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Dataset | null>(null)
  const [showImport, setShowImport] = useState(false)
  const [showDummy, setShowDummy] = useState(false)

  const { data: rawData, isLoading } = useQuery({
    queryKey: ['datasets', projectId],
    queryFn: () => datasetsApi.list(projectId!).then((r) => r.data),
  })

  const { data: fullDataset } = useQuery({
    queryKey: ['dataset', selected?.id],
    queryFn: () => datasetsApi.get(selected!.id).then((r) => r.data),
    enabled: !!selected,
    // The list row renders instantly while the full record loads behind it.
    // initialDataUpdatedAt: 0 marks that seed as already-stale, so the real
    // fetch always follows — without it React Query treats initialData as
    // fresh for staleTime (30s) and the panel keeps showing the partial list
    // row, which only corrected itself on a page refresh.
    initialData: selected?.kpi_name ? selected : undefined,
    initialDataUpdatedAt: 0,
  })

  const { data: stats, isLoading: statsLoading } = useQuery({
    queryKey: ['dataset-stats', selected?.id],
    queryFn: () => datasetsApi.stats(selected!.id).then((r) => r.data),
    enabled: !!selected,
  })

  const { data: vizData, isLoading: vizLoading } = useQuery({
    queryKey: ['dataset-viz', selected?.id],
    queryFn: () => datasetsApi.visualize(selected!.id).then((r) => r.data),
    enabled: !!selected,
  })

  const validateMut = useMutation({
    mutationFn: (id: string) => datasetsApi.validate(id),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => datasetsApi.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['datasets', projectId] })
      if (selected?.id === deleteTarget?.id) setSelected(null)
      setDeleteTarget(null)
    },
  })

  const datasets: Dataset[] = rawData?.datasets ?? rawData ?? []

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="Dataset"
        subtitle="Import and manage your marketing data"
        actions={
          <Button size="md" onClick={() => setShowImport(true)}>
            <Plus className="h-3.5 w-3.5" /> Import Dataset
          </Button>
        }
      />

      <div className="min-h-0 flex-1 overflow-hidden p-6">
        {isLoading ? (
          <PageLoader />
        ) : datasets.length === 0 ? (
          <EmptyState
            icon={<Database className="h-12 w-12" />}
            title="No datasets yet"
            description="Import a CSV file or generate a sample dataset to get started"
            action={
              <div className="flex items-center gap-2">
                <Button size="sm" onClick={() => setShowImport(true)}>
                  <Plus className="h-3.5 w-3.5" /> Import Dataset
                </Button>
                <Button size="sm" variant="secondary" onClick={() => setShowDummy(true)}>
                  <FlaskConical className="h-3.5 w-3.5" /> Generate Sample
                </Button>
              </div>
            }
          />
        ) : (
          <div className="grid h-full grid-cols-1 gap-6 lg:grid-cols-3">
            {/* Left: dataset list */}
            <div className="flex flex-col overflow-hidden">
              <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto pr-1">
                {datasets.map((ds) => (
                  <Card
                    key={ds.id}
                    className={`group cursor-pointer transition-colors duration-[180ms] ease-instrument ${
                      selected?.id === ds.id ? 'border-accent/50 bg-accent/5' : 'hover:border-line-strong'
                    }`}
                    onClick={() => { setSelected(ds); validateMut.reset() }}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <Database className="h-4 w-4 shrink-0 text-accent" />
                          <p className="truncate text-sm font-medium text-text">{ds.name}</p>
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <span className={`rounded px-1.5 py-0.5 text-xs font-medium capitalize ${FREQ_STYLE[ds.frequency] ?? 'bg-text-muted/10 text-text-muted'}`}>
                            {ds.frequency}
                          </span>
                          <span className="text-xs text-text-muted">
                            {ds.n_data_points} pts · {ds.n_channels} ch
                          </span>
                        </div>
                        {ds.time_start && (
                          <p className="mt-0.5 text-xs text-text-muted">
                            {ds.time_start.slice(0, 10)} → {(ds.time_end ?? '').slice(0, 10)}
                          </p>
                        )}
                      </div>
                      <button
                        className="shrink-0 rounded p-1 text-text-muted opacity-0 transition-[opacity,background-color,border-color,color] duration-[180ms] ease-instrument hover:bg-critical/10 hover:text-critical group-hover:opacity-100"
                        onClick={(e) => { e.stopPropagation(); setDeleteTarget(ds) }}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </Card>
                ))}
              </div>

              {/* Bottom actions */}
              <div className="mt-2 flex shrink-0 flex-col gap-1.5">
                <button
                  onClick={() => setShowImport(true)}
                  className="flex w-full items-center gap-2 rounded-md border border-dashed border-line px-4 py-2.5 text-sm text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-accent/40 hover:text-accent-hover"
                >
                  <Plus className="h-4 w-4" /> Import Dataset
                </button>
                <button
                  onClick={() => setShowDummy(true)}
                  className="flex w-full items-center gap-2 rounded-md border border-dashed border-line px-4 py-2.5 text-sm text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-accent/40 hover:text-accent-hover"
                >
                  <FlaskConical className="h-4 w-4" /> Generate Sample Data
                </button>
              </div>
            </div>

            {/* Right: detail panel */}
            <div className="overflow-y-auto lg:col-span-2">
              {!selected ? (
                <div className="flex min-h-[200px] items-center justify-center rounded-md border border-dashed border-line">
                  <p className="text-sm text-text-muted">Select a dataset to view details</p>
                </div>
              ) : (
                <DatasetDetail
                  selected={selected}
                  fullDataset={fullDataset}
                  stats={stats}
                  vizData={vizData}
                  statsLoading={statsLoading}
                  vizLoading={vizLoading}
                  validateMut={validateMut}
                />
              )}
            </div>
          </div>
        )}
      </div>

      <ImportDatasetModal
        open={showImport}
        onClose={() => setShowImport(false)}
        projectId={projectId!}
        onImported={(ds) => setSelected(ds)}
      />

      <DummyDataModal
        open={showDummy}
        onClose={() => setShowDummy(false)}
        projectId={projectId!}
        onSuccess={(ds) => setSelected(ds)}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMut.mutate(deleteTarget.id)}
        title={`Delete "${deleteTarget?.name}"?`}
        description="This will remove the dataset and all associated channels. This cannot be undone."
        confirmLabel="Delete dataset"
        loading={deleteMut.isPending}
      />
    </div>
  )
}
