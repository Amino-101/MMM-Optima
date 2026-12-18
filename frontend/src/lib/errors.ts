import axios from 'axios'

interface FastApiValidationError {
  loc?: (string | number)[]
  msg?: string
  type?: string
}

function formatValidationErrors(errors: FastApiValidationError[]): string {
  return errors
    .map((e) => {
      const field = Array.isArray(e.loc) ? e.loc.filter((p) => p !== 'body').join('.') : ''
      return field ? `${field}: ${e.msg ?? 'invalid value'}` : e.msg ?? 'invalid value'
    })
    .join('; ')
}

/**
 * Normalizes any thrown value into a user-facing message. Handles FastAPI's
 * `detail` being either a plain string or a 422 validation-error array (a case
 * every ad-hoc `err?.response?.data?.detail ?? fallback` call site silently
 * mishandled, since a truthy array skips past `??`).
 */
export function getErrorMessage(err: unknown, fallback = 'Something went wrong. Please try again.'): string {
  if (axios.isAxiosError(err)) {
    if (!err.response) return 'Network error — check your connection and try again.'
    const detail = err.response.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (Array.isArray(detail) && detail.length > 0) return formatValidationErrors(detail) || fallback
    return fallback
  }
  if (err instanceof Error && err.message) return err.message
  return fallback
}
