import { memo } from 'react'
import { fmtNum } from '../utils'
import type { ChannelROI } from '../types'

export const ChannelBarTooltip = memo(function ChannelBarTooltip({
  active, payload, channels,
}: { active?: boolean; payload?: any[]; channels?: ChannelROI[] }) {
  if (!active || !payload?.length || !channels) return null
  const fullName: string = payload[0]?.payload?.fullName ?? ''
  const ch = channels.find((c) => c.channel_name === fullName)
  if (!ch) return null
  return (
    <div className="rounded border border-line bg-surface-sunken px-3 py-2.5 shadow-xl">
      <p className="mb-1.5 text-xs font-medium text-text-secondary">{ch.channel_name}</p>
      <div className="space-y-0.5">
        <p className="text-xs text-text-muted">ROI mean: <span data-numeric className="text-text">{ch.roi_mean.toFixed(2)}x</span></p>
        <p className="text-xs text-text-muted">mROI: <span data-numeric className="text-text">{ch.mroi.toFixed(2)}x</span></p>
        <p className="text-xs text-text-muted">90% CI: <span data-numeric className="text-text">[{ch.roi_p5.toFixed(2)}, {ch.roi_p95.toFixed(2)}]</span></p>
        <p className="text-xs text-text-muted">50% CI: <span data-numeric className="text-text">[{ch.roi_p25.toFixed(2)}, {ch.roi_p75.toFixed(2)}]</span></p>
        <p className="text-xs text-text-muted">Contribution: <span data-numeric className="text-text">{ch.contribution_pct.toFixed(1)}%</span></p>
        <p className="text-xs text-text-muted">Spend: <span data-numeric className="text-text">{fmtNum(ch.total_spend)}</span></p>
      </div>
    </div>
  )
})
