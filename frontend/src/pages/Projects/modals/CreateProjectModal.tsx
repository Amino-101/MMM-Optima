import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { projectsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { Modal } from '@/components/ui/Modal'
import { Input } from '@/components/ui/Input'
import { Button } from '@/components/ui/Button'
import { ErrorBanner } from '@/components/ui/ErrorBanner'

interface CreateProjectModalProps {
  open: boolean
  onClose: () => void
  onCreated: (projectId: string) => void
}

export function CreateProjectModal({ open, onClose, onCreated }: CreateProjectModalProps) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [createError, setCreateError] = useState('')

  function handleClose() {
    onClose()
    setCreateError('')
  }

  const createMut = useMutation({
    mutationFn: () => projectsApi.create({ name, description }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['projects'] })
      setName('')
      setDescription('')
      setCreateError('')
      onCreated(res.data.id)
    },
    onError: (err: unknown) => {
      setCreateError(getErrorMessage(err, 'Failed to create project. Please try again.'))
    },
  })

  return (
    <Modal open={open} onClose={handleClose} title="New Project">
      <div className="space-y-4">
        <Input
          label="Project name"
          placeholder="e.g. Q1 2025 Brand Campaign"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Input
          label="Description (optional)"
          placeholder="Brief description of this MMM project"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        <ErrorBanner message={createError} />
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="secondary" onClick={handleClose}>
            Cancel
          </Button>
          <Button
            loading={createMut.isPending}
            disabled={!name.trim()}
            onClick={() => createMut.mutate()}
          >
            Create project
          </Button>
        </div>
      </div>
    </Modal>
  )
}
