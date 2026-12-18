import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, FolderOpen, Trash2, ArrowRight } from 'lucide-react'
import { projectsApi } from '@/lib/api'
import { formatDate } from '@/lib/utils'
import { PageHeader } from '@/components/layout/PageHeader'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { PageLoader } from '@/components/ui/Spinner'
import { CreateProjectModal } from './modals/CreateProjectModal'

interface Project {
  id: string
  name: string
  description?: string
  created_at: string
}

export function ProjectsPage() {
  const navigate = useNavigate()
  const qc = useQueryClient()

  const [showCreate, setShowCreate] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['projects'],
    queryFn: () => projectsApi.list().then((r) => r.data),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => projectsApi.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['projects'] })
      setDeleteTarget(null)
    },
  })

  const projects: Project[] = data?.projects ?? data ?? []

  return (
    <div className="h-full">
      <PageHeader
        title="Projects"
        subtitle="Manage your MMM projects"
        actions={
          <Button onClick={() => setShowCreate(true)}>
            <Plus className="h-4 w-4" /> New Project
          </Button>
        }
      />

      <div className="p-6">
        {isLoading ? (
          <PageLoader />
        ) : projects.length === 0 ? (
          <EmptyState
            icon={<FolderOpen className="h-12 w-12" />}
            title="No projects yet"
            description="Create your first MMM project to get started"
            action={
              <Button size="sm" onClick={() => setShowCreate(true)}>
                <Plus className="h-3.5 w-3.5" /> Create project
              </Button>
            }
          />
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((p: Project) => (
              <Card
                key={p.id}
                className="group relative hover:border-accent/50 transition-colors duration-[180ms] ease-instrument cursor-pointer"
                onClick={() => navigate(`/projects/${p.id}`)}
              >
                <div className="mb-3 flex items-start justify-between">
                  <div className="flex h-9 w-9 items-center justify-center rounded bg-accent/15">
                    <FolderOpen className="h-4 w-4 text-accent" />
                  </div>
                  <button
                    className="opacity-0 group-hover:opacity-100 p-1.5 rounded text-text-muted hover:text-critical hover:bg-critical/10 transition-[opacity,background-color,border-color,color] duration-[180ms] ease-instrument"
                    onClick={(e) => {
                      e.stopPropagation()
                      setDeleteTarget(p)
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
                <h3 className="font-semibold text-text">{p.name}</h3>
                {p.description && (
                  <p className="mt-1 text-xs text-text-muted line-clamp-2">{p.description}</p>
                )}
                <div className="mt-3 flex items-center justify-between text-xs text-text-muted">
                  <span>{formatDate(p.created_at)}</span>
                  <ArrowRight className="h-3.5 w-3.5 opacity-0 group-hover:opacity-100 transition-opacity duration-[180ms] ease-instrument" />
                </div>
              </Card>
            ))}
          </div>
        )}
      </div>

      <CreateProjectModal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        onCreated={(id) => navigate(`/projects/${id}`)}
      />

      {/* Delete confirmation */}
      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMut.mutate(deleteTarget.id)}
        title={`Delete "${deleteTarget?.name}"?`}
        description="This will permanently remove the project and all its data. This action cannot be undone."
        confirmLabel="Delete project"
        loading={deleteMut.isPending}
      />
    </div>
  )
}
