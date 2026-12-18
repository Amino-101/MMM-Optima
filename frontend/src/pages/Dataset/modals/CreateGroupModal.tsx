import { useState, memo } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { datasetsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { cn } from '@/lib/utils'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { CheckboxIndicator } from '@/components/ui/Checkbox'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import type { ChannelSummary } from '../types'

export const CreateGroupModal = memo(function CreateGroupModal({
  open, onClose, datasetId, channels, onDone,
}: {
  open: boolean
  onClose: () => void
  datasetId: string
  channels: ChannelSummary[]
  onDone: () => void
}) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [error, setError] = useState('')

  const mut = useMutation({
    mutationFn: () => {
      if (!name.trim()) throw new Error('Enter a group name')
      if (picked.size === 0) throw new Error('Select at least one channel')
      return datasetsApi.createGroup(datasetId, { name: name.trim(), explicit_channel_ids: [...picked] })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['dataset-groups', datasetId] })
      onDone(); handleClose()
    },
    onError: (err: unknown) => setError(getErrorMessage(err, 'Failed to create group.')),
  })

  function handleClose() { setName(''); setPicked(new Set()); setError(''); mut.reset(); onClose() }

  function toggle(id: string) {
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <Modal open={open} onClose={handleClose} title="Create Channel Group" className="max-w-lg"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button loading={mut.isPending} disabled={!name.trim() || picked.size === 0} onClick={() => mut.mutate()}>
            Create Group
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Input label="Group Name" value={name} onChange={(e) => setName(e.target.value)}
          placeholder="e.g. Upper Funnel, Social Media" />
        <div>
          <p className="mb-2 text-xs font-medium text-text-secondary">
            Channels <span className="text-text-muted">({picked.size} selected)</span>
          </p>
          <div className="max-h-56 divide-y divide-surface-2 overflow-y-auto rounded border border-line">
            {channels.map((ch) => {
              const on = picked.has(ch.id)
              return (
                <button key={ch.id} type="button" onClick={() => toggle(ch.id)}
                  className={cn('flex w-full items-center gap-3 px-3 py-2.5 text-left transition-colors duration-[180ms] ease-instrument',
                    on ? 'bg-accent/10' : 'hover:bg-surface-2')}>
                  <CheckboxIndicator checked={on} />
                  <span className={cn('flex-1 truncate text-xs', on ? 'text-accent' : 'text-text-secondary')}>{ch.name}</span>
                  {ch.is_derived && <span className="shrink-0 text-xs text-text-muted">derived</span>}
                </button>
              )
            })}
          </div>
        </div>
        <ErrorBanner message={error} />
      </div>
    </Modal>
  )
})
