export const tooltipStyle = {
  backgroundColor: 'var(--surface-3)',
  border: '1px solid var(--line)',
  borderRadius: 8,
  color: 'var(--text)',
  fontSize: 12,
}

// Drop-in spread onto every <Tooltip> in the app.
// contentStyle   → container background/border
// labelStyle     → the x-axis label row (top of tooltip)
// itemStyle      → each value row
// cursor         → hover highlight on the chart
// wrapperStyle   → kills Recharts' default focus outline
export const tooltipProps = {
  contentStyle: tooltipStyle,
  labelStyle:   { color: 'var(--text-secondary)' },
  itemStyle:    { color: 'var(--text)' },
  cursor:       { fill: 'var(--surface-2)' },
  wrapperStyle: { outline: 'none' },
} as const
