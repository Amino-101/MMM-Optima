import { Component, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'

interface Props {
  children: ReactNode
  fallback?: ReactNode
  label?: string
}

interface State {
  hasError: boolean
  error?: Error
}

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props)
    this.state = { hasError: false }
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error }
  }

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) return this.props.fallback
      return (
        <div className="rounded-md border border-dashed border-critical/40 bg-[var(--critical-soft)] p-8 text-center">
          <AlertTriangle className="mx-auto mb-3 h-8 w-8 text-critical/60" />
          <p className="text-sm font-medium text-critical">
            {this.props.label ?? 'Something went wrong loading this section.'}
          </p>
          {this.state.error?.message && (
            <p className="mt-1 font-mono text-[11px] text-text-muted">{this.state.error.message}</p>
          )}
          <button
            type="button"
            onClick={() => this.setState({ hasError: false, error: undefined })}
            className="mt-4 rounded px-3 py-1.5 text-xs text-text-muted ring-1 ring-line hover:text-text transition-colors duration-[180ms] ease-instrument"
          >
            Try again
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
