import { useState, useEffect } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, Cpu, Activity, AlertTriangle } from 'lucide-react'
import { runsApi } from '@/lib/api'
import { cn, formatDate } from '@/lib/utils'
import { PageHeader } from '@/components/layout/PageHeader'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { StatusBadge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { PageLoader } from '@/components/ui/Spinner'
import { RunDetail } from './components/RunDetail'
import { CreateRunModal } from './modals/CreateRunModal'
import { metricColor } from './utils'
import type { Run } from './types'

export function RunsPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()
  const qc = useQueryClient()

  const [showCreate, setShowCreate] = useState(false)
  const [selectedRun, setSelectedRun] = useState<Run | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['runs', projectId],
    queryFn: () => runsApi.list(projectId!).then((r) => r.data),
    refetchInterval: (q) => {
      const runs = q.state.data?.runs ?? q.state.data ?? []
      return runs.some((r: Run) => r.status === 'training' || r.status === 'pending') ? 5000 : false
    },
  })

  useEffect(() => {
    const runs: Run[] = data?.runs ?? data ?? []
    if (runs.length === 0) return
    if (!selectedRun) { setSelectedRun(runs[0]); return }
    const fresh = runs.find((r: Run) => r.id === selectedRun.id)
    if (fresh && fresh.status !== selectedRun.status) setSelectedRun(fresh)
  }, [data]) // eslint-disable-line react-hooks/exhaustive-deps

  const deleteMut = useMutation({
    mutationFn: (id: string) => runsApi.delete(id),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['runs', projectId] }); setSelectedRun(null) },
  })

  const runs: Run[] = data?.runs ?? data ?? []

  return (
    <>
      <PageHeader
        title="Model Runs"
        subtitle="Train and manage your MMM models"
        actions={<Button size="md" onClick={() => setShowCreate(true)}><Plus className="h-3.5 w-3.5" /> New Run</Button>}
      />

      <div className="overflow-hidden p-6" style={{ height: 'calc(100vh - 4rem)' }}>
        {isLoading ? <PageLoader /> : runs.length === 0 ? (
          <EmptyState icon={<Cpu className="h-12 w-12" />} title="No model runs yet"
            description="Create a run to start training your MMM model with Google Meridian"
            action={<Button size="sm" onClick={() => setShowCreate(true)}><Plus className="h-3.5 w-3.5" /> New run</Button>} />
        ) : (
          <div className="grid h-full grid-cols-1 gap-6 lg:grid-cols-3">

            {/* Left: scrollable run list */}
            <div className="flex flex-col overflow-hidden">
              <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto pr-1">
                {runs.map((run) => (
                  <Card key={run.id}
                    className={`cursor-pointer transition-colors duration-[180ms] ease-instrument ${selectedRun?.id === run.id ? 'border-accent/50 bg-accent/5' : 'hover:border-line-strong'}`}
                    onClick={() => setSelectedRun(run)}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <Cpu className="h-4 w-4 text-accent shrink-0" />
                        <div className="min-w-0">
                          <p className="text-sm font-medium text-text truncate">{run.name}</p>
                          <p className="text-xs text-text-muted">{formatDate(run.created_at)}</p>
                        </div>
                      </div>
                      <div className="flex items-center gap-1">
                        {run.status === 'trained' && run.converged === false && (
                          <span title="Convergence gate not met — open the run for details">
                            <AlertTriangle className="h-3.5 w-3.5 text-warning" />
                          </span>
                        )}
                        <StatusBadge status={run.status} />
                      </div>
                    </div>
                    {run.profile && <p className="mt-1 text-xs text-text-muted capitalize">{run.profile.replace(/_/g, ' ')} profile</p>}
                    {(run.status === 'training' || run.status === 'pending') && (
                      <div className="mt-2 flex items-center gap-1.5 text-xs text-warning">
                        <Activity className="h-3 w-3 animate-pulse" /> Sampling…
                      </div>
                    )}
                    {run.status === 'trained' && run.r_squared != null && (
                      <p className={cn('mt-1 text-xs', metricColor('r2', run.r_squared))}>
                        R² {(run.r_squared * 100).toFixed(1)}%
                        {run.converged === false && <span className="ml-1.5 text-warning">· convergence warning</span>}
                      </p>
                    )}
                  </Card>
                ))}
              </div>
              <div className="mt-2 shrink-0">
                <button onClick={() => setShowCreate(true)}
                  className="flex w-full items-center gap-2 rounded-md border border-dashed border-line px-4 py-2.5 text-sm text-text-muted transition-colors duration-[180ms] ease-instrument hover:border-accent/40 hover:text-accent-hover">
                  <Plus className="h-4 w-4" /> New Run
                </button>
              </div>
            </div>

            {/* Right: run detail */}
            <div className="overflow-y-auto lg:col-span-2">
              {selectedRun ? (
                <RunDetail run={selectedRun} projectId={projectId!}
                  onDelete={() => deleteMut.mutate(selectedRun.id)}
                  onNavigate={() => navigate(`/projects/${projectId}/insights?run=${selectedRun.id}`)}
                  onForecast={() => navigate(`/projects/${projectId}/forecasting`)} />
              ) : (
                <div className="flex min-h-[200px] items-center justify-center rounded-md border border-dashed border-line">
                  <p className="text-sm text-text-muted">Select a run to view details</p>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      <CreateRunModal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        projectId={projectId!}
      />
    </>
  )
}
