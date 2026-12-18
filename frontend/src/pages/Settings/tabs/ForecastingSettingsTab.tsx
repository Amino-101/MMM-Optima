import { Card, CardHeader, CardTitle } from '@/components/ui/Card'

export function ForecastingSettingsTab() {
  return (
    <div className="max-w-lg space-y-4">
      <Card>
        <CardHeader><CardTitle>Forecasting</CardTitle></CardHeader>
        <p className="text-xs text-text-muted">
          Scenario assumptions — baseline extrapolation method, organic/macro
          growth rate, media cost inflation, channel weighting, adstock
          carry-over — are configured per-scenario in the "New Scenario"
          modal instead of here. Each scenario stores its own full set of
          assumptions so it stays reproducible and comparable, independent
          of what any other scenario used.
        </p>
      </Card>
    </div>
  )
}
