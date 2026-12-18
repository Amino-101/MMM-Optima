import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { PageHeader } from '@/components/layout/PageHeader'
import type { SettingsTab } from './types'
import { GeneralSettingsTab } from './tabs/GeneralSettingsTab'
import { ProjectsSettingsTab } from './tabs/ProjectsSettingsTab'
import { DatasetSettingsTab } from './tabs/DatasetSettingsTab'
import { ModelRunsSettingsTab } from './tabs/ModelRunsSettingsTab'
import { ForecastingSettingsTab } from './tabs/ForecastingSettingsTab'
import { InsightsSettingsTab } from './tabs/InsightsSettingsTab'
import { ConnectionsSettingsTab } from './tabs/ConnectionsSettingsTab'

const TABS: { id: SettingsTab; label: string }[] = [
  { id: 'general', label: 'General' },
  { id: 'projects', label: 'Projects' },
  { id: 'dataset', label: 'Dataset' },
  { id: 'runs', label: 'Model Runs' },
  { id: 'forecasting', label: 'Forecasting' },
  { id: 'insights', label: 'Insights' },
  { id: 'connections', label: 'Connections' },
]

export function SettingsPage() {
  const [searchParams] = useSearchParams()
  // Google's OAuth callback redirects back to /settings?connections=... --
  // land on the Connections tab automatically so the result is visible,
  // instead of defaulting to General and hiding the banner.
  const [tab, setTab] = useState<SettingsTab>(() =>
    searchParams.has('connections') ? 'connections' : 'general'
  )

  return (
    <div>
      <PageHeader title="Settings" subtitle="Account and platform settings" />

      <div className="flex h-11 items-center gap-1 border-b border-line px-6">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`flex h-full items-center px-4 text-sm font-medium transition-colors duration-[180ms] ease-instrument border-b-2 ${
              tab === t.id
                ? 'border-accent text-accent'
                : 'border-transparent text-text-muted hover:text-text'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="p-6">
        {tab === 'general' && <GeneralSettingsTab />}
        {tab === 'projects' && <ProjectsSettingsTab />}
        {tab === 'dataset' && <DatasetSettingsTab />}
        {tab === 'runs' && <ModelRunsSettingsTab />}
        {tab === 'forecasting' && <ForecastingSettingsTab />}
        {tab === 'insights' && <InsightsSettingsTab />}
        {tab === 'connections' && <ConnectionsSettingsTab />}
      </div>
    </div>
  )
}
