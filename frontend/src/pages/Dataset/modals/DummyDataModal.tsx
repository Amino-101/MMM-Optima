import { useState, memo } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { datasetsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Checkbox'
import { ErrorBanner } from '@/components/ui/ErrorBanner'
import type { Dataset } from '../types'

export const DummyDataModal = memo(function DummyDataModal({
  open, onClose, projectId, onSuccess,
}: {
  open: boolean
  onClose: () => void
  projectId: string
  onSuccess: (ds: Dataset) => void
}) {
  const qc = useQueryClient()
  const [name, setName] = useState('Sample MMM Dataset')
  const [duration, setDuration] = useState('104')
  const [noiseLevel, setNoiseLevel] = useState('0.05')
  const [useSeed, setUseSeed] = useState(false)
  const [seed, setSeed] = useState('42')
  const [error, setError] = useState('')

  const mut = useMutation({
    mutationFn: () =>
      datasetsApi.dummy(projectId, {
        name: name.trim() || 'Sample MMM Dataset',
        frequency: 'weekly',
        n_periods: parseInt(duration),
        noise: parseFloat(noiseLevel),
        ...(useSeed ? { seed: parseInt(seed) } : {}),
      }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['datasets', projectId] })
      onSuccess(res.data)
      handleClose()
    },
    onError: (err: unknown) => setError(getErrorMessage(err, 'Generation failed.')),
  })

  function handleClose() {
    setName('Sample MMM Dataset'); setDuration('104'); setNoiseLevel('0.05')
    setUseSeed(false); setSeed('42'); setError(''); mut.reset(); onClose()
  }

  return (
    <Modal open={open} onClose={handleClose} title="Generate Sample Dataset" className="max-w-md"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button loading={mut.isPending} onClick={() => mut.mutate()}>Generate</Button>
        </>
      }
    >
      <div className="space-y-4 pb-2">
        <p className="rounded bg-surface-2 px-3 py-2 text-xs leading-relaxed text-text-muted">
          Creates a synthetic MMM dataset with 6 channels (TV Brand, TV DR, Meta, Google Search,
          Programmatic Display, Influencer) and known ground-truth adstock, saturation, and ROI parameters.
          Ideal for testing model behaviour before using real data.
        </p>
        <Input label="Dataset Name" value={name} onChange={(e) => setName(e.target.value)}
          placeholder="Sample MMM Dataset" />
        <Select
          label="Duration"
          value={duration}
          onChange={setDuration}
          options={[
            { value: '52',  label: '1 year (52 weeks)' },
            { value: '104', label: '2 years (104 weeks) — recommended' },
            { value: '156', label: '3 years (156 weeks)' },
            { value: '208', label: '4 years (208 weeks)' },
          ]}
        />
        <Select
          label="Noise Level"
          value={noiseLevel}
          onChange={setNoiseLevel}
          options={[
            { value: '0.02', label: 'Low (2%) — clean signal' },
            { value: '0.05', label: 'Medium (5%) — realistic' },
            { value: '0.10', label: 'High (10%) — noisy data' },
          ]}
        />
        {/* Custom checkbox row */}
        <div className="flex items-center gap-3">
          <Checkbox checked={useSeed} onToggle={() => setUseSeed((s) => !s)} />
          <span
            onClick={() => setUseSeed((s) => !s)}
            className="cursor-pointer select-none text-xs text-text-secondary"
          >
            Fix random seed (reproducible)
          </span>
          {useSeed && (
            <input type="number" value={seed} onChange={(e) => setSeed(e.target.value)}
              className="w-20 rounded border border-control-border bg-surface-1 px-2 py-1.5 text-sm text-text focus-visible:border-accent" />
          )}
        </div>
        <ErrorBanner message={error} />
      </div>
    </Modal>
  )
})
