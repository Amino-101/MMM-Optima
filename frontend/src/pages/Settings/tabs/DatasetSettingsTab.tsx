import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Checkbox } from '@/components/ui/Checkbox'
import {
  setJsonMappingEnabled,
  useJsonMappingEnabled,
} from '@/pages/Dataset/mapping/mappingPreferences'

export function DatasetSettingsTab() {
  const jsonMapping = useJsonMappingEnabled()

  return (
    <div className="max-w-lg space-y-4">
      <Card>
        <CardHeader><CardTitle>Dataset import</CardTitle></CardHeader>
        <div className="flex items-start gap-3">
          <div className="mt-0.5">
            <Checkbox
              checked={jsonMapping}
              onToggle={() => setJsonMappingEnabled(!jsonMapping)}
              title="Toggle the JSON mapping editor"
            />
          </div>
          <div className="min-w-0">
            <button
              type="button"
              onClick={() => setJsonMappingEnabled(!jsonMapping)}
              className="text-left text-sm font-medium text-text"
            >
              Allow editing the column mapping as JSON
            </button>
            <p className="mt-1 text-xs leading-relaxed text-text-muted">
              Adds an <span className="text-text-secondary">Edit JSON</span> tab
              beside the column pickers when importing a dataset. The pickers stay
              exactly as they are — this only adds a second way in.
            </p>
            <p className="mt-2 text-xs leading-relaxed text-text-muted">
              Worth turning on for the shapes the pickers deliberately don&rsquo;t
              cover: one channel carrying both spend and impressions, a metric
              other than spend, or pasting a mapping you already have. The JSON
              starts pre-filled from whatever the pickers have selected, so it is
              never a blank page.
            </p>
          </div>
        </div>
      </Card>
    </div>
  )
}
