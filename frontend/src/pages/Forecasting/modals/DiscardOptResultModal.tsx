import { useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'

interface DiscardOptResultModalProps {
  open: boolean
  saving: boolean
  onCancel: () => void
  onDiscard: () => void
  onSaveAndSwitch: (name: string) => Promise<void>
}

export function DiscardOptResultModal({
  open,
  saving,
  onCancel,
  onDiscard,
  onSaveAndSwitch,
}: DiscardOptResultModalProps) {
  const [saveName, setSaveName] = useState('')

  function handleClose() {
    setSaveName('')
    onCancel()
  }

  async function handleSave() {
    if (!saveName.trim()) return
    await onSaveAndSwitch(saveName.trim())
    setSaveName('')
  }

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Unsaved optimization result"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>
            Cancel
          </Button>
          <Button variant="secondary" onClick={onDiscard}>
            Discard &amp; Switch
          </Button>
          <Button disabled={!saveName.trim()} loading={saving} onClick={handleSave}>
            Save &amp; Switch
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-text-secondary">
          You have an optimized allocation that hasn't been saved as a scenario yet. If you switch the
          reference scenario now, this result will be lost.
        </p>
        <div>
          <label className="mb-1.5 block text-xs font-medium text-text-secondary">
            Save it first <span className="font-normal text-text-muted">(optional)</span>
          </label>
          <input
            type="text"
            placeholder="Name this optimized scenario…"
            value={saveName}
            onChange={(e) => setSaveName(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') handleSave() }}
            className="w-full rounded border border-control-border bg-surface-sunken px-3 py-2 text-sm text-text placeholder:text-text-muted"
          />
          <p className="mt-1 text-xs text-text-muted">
            Fill in a name and click "Save &amp; Switch" — or click "Discard &amp; Switch" to lose the result.
          </p>
        </div>
      </div>
    </Modal>
  )
}
