import { AlertCircle } from 'lucide-react'

export function ErrorBanner({ message }: { message?: string | null }) {
  if (!message) return null
  return (
    <div className="flex items-start gap-2 rounded bg-critical/10 px-3 py-2.5">
      <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-critical" />
      <p className="text-xs text-critical">{message}</p>
    </div>
  )
}
