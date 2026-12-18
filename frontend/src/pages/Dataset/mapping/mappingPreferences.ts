import { useSyncExternalStore } from 'react'

/**
 * Whether the import modal offers a raw-JSON mapping editor alongside the
 * column pickers.
 *
 * Off by default: the pickers are the supported path, and the JSON blob is
 * what this feature replaced. It exists as an escape hatch for the shapes the
 * pickers deliberately cannot express — a channel carrying both spend and
 * impressions, say, which the parser and the API have always supported.
 *
 * Browser-local, like the forecasting assumptions: it is a preference about
 * how this person wants to work, not data about the account, so it is never
 * sent anywhere and never shared across devices.
 */
const KEY = 'mmm-optima:json-mapping-editor'
const EVENT = 'mmm-optima:json-mapping-editor-changed'

export function isJsonMappingEnabled(): boolean {
  try {
    return localStorage.getItem(KEY) === 'true'
  } catch {
    // Private windows and blocked site data throw rather than return null.
    return false
  }
}

export function setJsonMappingEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(KEY, String(enabled))
  } catch {
    // Best-effort: the toggle still works for this page's lifetime.
  }
  // `storage` only fires in *other* tabs, so a same-tab listener needs this.
  window.dispatchEvent(new Event(EVENT))
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange)
  window.addEventListener('storage', onChange)
  return () => {
    window.removeEventListener(EVENT, onChange)
    window.removeEventListener('storage', onChange)
  }
}

/** Live in both directions: toggling in Settings updates an open modal. */
export function useJsonMappingEnabled(): boolean {
  return useSyncExternalStore(subscribe, isJsonMappingEnabled, () => false)
}
