import { useNavigate, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Database, Cpu, TrendingUp, BarChart3, ArrowRight } from 'lucide-react'
import { projectsApi, runsApi, datasetsApi } from '@/lib/api'
import { formatDate } from '@/lib/utils'
import { PageHeader } from '@/components/layout/PageHeader'
import { Card, StatCard } from '@/components/ui/Card'
import { StatusBadge } from '@/components/ui/Badge'
import { PageLoader } from '@/components/ui/Spinner'
import { Button } from '@/components/ui/Button'

export function ProjectOverviewPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()

  const { data: project, isLoading: projLoading } = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => projectsApi.get(projectId!).then((r) => r.data),
  })

  const { data: runsData } = useQuery({
    queryKey: ['runs', projectId],
    queryFn: () => runsApi.list(projectId!).then((r) => r.data),
    enabled: !!projectId,
  })

  const { data: datasetsData } = useQuery({
    queryKey: ['datasets', projectId],
    queryFn: () => datasetsApi.list(projectId!).then((r) => r.data),
    enabled: !!projectId,
  })

  if (projLoading) return <PageLoader />

  const runs = runsData?.runs ?? runsData ?? []
  const datasets = datasetsData?.datasets ?? datasetsData ?? []
  const trainedRuns = runs.filter((r: { status: string }) => r.status === 'trained')
  const latestRun = runs[0]

  const quickLinks = [
    {
      label: 'Dataset',
      description: 'Upload and manage your marketing data',
      icon: Database,
      to: `/projects/${projectId}/dataset`,
      count: datasets.length,
    },
    {
      label: 'Model Runs',
      description: 'Train and review MMM models',
      icon: Cpu,
      to: `/projects/${projectId}/runs`,
      count: runs.length,
    },
    {
      label: 'Forecasting',
      description: 'Simulate scenarios and optimize budget',
      icon: TrendingUp,
      to: `/projects/${projectId}/forecasting`,
      count: trainedRuns.length,
    },
    {
      label: 'Insights',
      description: 'ROI, contributions, and response curves',
      icon: BarChart3,
      to: `/projects/${projectId}/insights`,
      count: trainedRuns.length,
    },
  ]

  return (
    <div>
      <PageHeader
        title={project?.name ?? 'Project'}
        subtitle={project?.description ?? `Created ${formatDate(project?.created_at ?? '')}`}
      />

      <div className="p-6 space-y-6">
        {/* Stats row */}
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <StatCard label="Datasets" value={datasets.length} icon={<Database className="h-5 w-5" />} />
          <StatCard label="Model Runs" value={runs.length} icon={<Cpu className="h-5 w-5" />} />
          <StatCard label="Trained Models" value={trainedRuns.length} icon={<BarChart3 className="h-5 w-5" />} />
          <StatCard label="Project Age" value={project?.created_at ? `${Math.ceil((Date.now() - new Date(project.created_at).getTime()) / 86400000)}d` : '—'} />
        </div>

        {/* Quick links */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {quickLinks.map(({ label, description, icon: Icon, to, count }) => (
            <Card
              key={to}
              className="group cursor-pointer hover:border-accent/40 transition-colors duration-[180ms] ease-instrument"
              onClick={() => navigate(to)}
            >
              <div className="flex items-start justify-between">
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded bg-accent/10 shrink-0">
                    <Icon className="h-5 w-5 text-accent" />
                  </div>
                  <div>
                    <p className="font-semibold text-text text-sm">{label}</p>
                    <p className="text-xs text-text-muted mt-0.5">{description}</p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-text-muted">{count}</span>
                  <ArrowRight className="h-4 w-4 text-text-muted group-hover:text-accent-hover transition-colors duration-[180ms] ease-instrument" />
                </div>
              </div>
            </Card>
          ))}
        </div>

        {/* Latest run */}
        {latestRun && (
          <div>
            <h2 className="mb-3 text-sm font-semibold text-text-secondary">Latest Model Run</h2>
            <Card>
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-medium text-text text-sm">{latestRun.name}</p>
                  <p className="text-xs text-text-muted mt-0.5">{formatDate(latestRun.created_at)}</p>
                </div>
                <div className="flex items-center gap-3">
                  <StatusBadge status={latestRun.status} />
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => navigate(`/projects/${projectId}/runs`)}
                  >
                    View runs
                  </Button>
                </div>
              </div>
            </Card>
          </div>
        )}
      </div>
    </div>
  )
}
