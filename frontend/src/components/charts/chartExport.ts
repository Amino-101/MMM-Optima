import { toPng } from 'html-to-image'
import * as XLSX from 'xlsx'

function triggerDownload(url: string, filename: string) {
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
}

function slugify(name: string): string {
  return name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '') || 'chart'
}

/**
 * html-to-image rasterises into a detached document, so a `var()` passed as
 * the canvas background never resolves. Read the token off the live document
 * instead of restating its value here — the theme stays single-sourced.
 */
function token(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}

export async function exportNodeAsPng(node: HTMLElement, filename: string): Promise<void> {
  const dataUrl = await toPng(node, { backgroundColor: token('--surface-1', 'transparent'), pixelRatio: 2 })
  triggerDownload(dataUrl, `${slugify(filename)}.png`)
}

export function exportRowsAsCsv(rows: Record<string, unknown>[], filename: string): void {
  if (rows.length === 0) return
  const columns = Object.keys(rows[0])
  const escape = (v: unknown) => {
    const s = v == null ? '' : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const lines = [columns.join(','), ...rows.map((r) => columns.map((c) => escape(r[c])).join(','))]
  // Leading BOM so Excel/Numbers detect UTF-8 instead of guessing a legacy codepage.
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8;' })
  triggerDownload(URL.createObjectURL(blob), `${slugify(filename)}.csv`)
}

export function exportRowsAsXlsx(rows: Record<string, unknown>[], filename: string): void {
  if (rows.length === 0) return
  const ws = XLSX.utils.json_to_sheet(rows)
  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, ws, 'Data')
  XLSX.writeFile(wb, `${slugify(filename)}.xlsx`)
}

// Return the Monday of the ISO week containing `date`, then advance by `weekOffset` weeks.
// MMM data is always anchored to week-start Mondays so each row gets the correct ISO date.
function weekStartDate(date: Date, weekOffset: number): string {
  const d = new Date(date)
  const day = d.getDay()                          // 0 Sun … 6 Sat
  d.setDate(d.getDate() - (day === 0 ? 6 : day - 1) + weekOffset * 7)
  return d.toISOString().split('T')[0]            // YYYY-MM-DD
}

export function exportScenarioAsXlsx(scenario: {
  name: string
  n_periods: number
  created_at?: string
  spend_plan?: Array<{ channel_id: string; spend_per_period: number }>
  result: {
    total_predicted_kpi: number
    total_spend: number
    roi: number
    baseline_contribution: number
    media_contribution: number
    n_periods?: number
    by_channel?: Array<{
      channel_id?: string
      channel_name: string
      spend_per_period: number
      total_spend: number
      contribution_per_period: number
      total_contribution: number
      roi: number
      vs_current_spend_pct?: number
    }>
    by_period?: Array<{
      period: number
      baseline: number
      media_total: number
      total_kpi: number
      channels?: Record<string, number>
    }>
    prediction_intervals?: Record<string, { lower: number; upper: number }>
  }
}): void {
  const r = scenario.result
  const n = r.n_periods ?? scenario.n_periods

  // Week anchor — Monday of the creation week is Week 1.
  const anchor = scenario.created_at ? new Date(scenario.created_at) : null

  // Channel list ordered by total_contribution desc (biggest drivers first).
  type ChEntry = { name: string; spend: number; contrib: number }
  const channels: ChEntry[] = r.by_channel?.length
    ? [...r.by_channel]
        .sort((a, b) => (b.total_contribution ?? 0) - (a.total_contribution ?? 0))
        .map((ch) => ({ name: ch.channel_name, spend: ch.spend_per_period, contrib: ch.contribution_per_period }))
    : (scenario.spend_plan ?? []).map((e) => ({ name: e.channel_id, spend: e.spend_per_period, contrib: 0 }))

  // One row per simulated week.
  // Columns: Week | Date | {Ch} Spend … | Total Spend | Baseline | {Ch} Contrib … | Media Total | Total KPI
  const rows = Array.from({ length: n }, (_, i) => {
    const periodData = r.by_period?.[i]
    const row: Record<string, unknown> = { Week: i + 1 }
    if (anchor) row['Date (w/c)'] = weekStartDate(anchor, i)

    // Spend — uniform across all weeks for a scenario
    let totalSpend = 0
    for (const ch of channels) {
      row[`${ch.name} Spend`] = ch.spend
      totalSpend += ch.spend
    }
    row['Total Spend'] = Number(totalSpend.toFixed(2))

    // Contributions — use actual per-period simulation data when available
    const baseline = periodData?.baseline ?? (n > 0 ? r.baseline_contribution / n : 0)
    row['Baseline'] = Number(baseline.toFixed(4))
    let mediaTotal = 0
    for (const ch of channels) {
      const contrib = periodData?.channels?.[ch.name] ?? ch.contrib
      row[`${ch.name} Contrib`] = Number(contrib.toFixed(4))
      mediaTotal += contrib
    }
    row['Media Total'] = Number((periodData?.media_total ?? mediaTotal).toFixed(4))
    row['Total KPI']  = Number((periodData?.total_kpi  ?? (baseline + mediaTotal)).toFixed(4))

    return row
  })

  const ws = XLSX.utils.json_to_sheet(rows)
  if (rows.length) {
    ws['!cols'] = Object.keys(rows[0]).map((k) => ({
      wch: Math.min(36, Math.max(k.length + 2, ...rows.map((r) => String(r[k] ?? '').length + 1))),
    }))
  }
  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, ws, 'Scenario Data')
  XLSX.writeFile(wb, `${slugify(scenario.name)}.xlsx`)
}
