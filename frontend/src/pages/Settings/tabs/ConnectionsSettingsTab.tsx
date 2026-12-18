import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff } from 'lucide-react'
import { cn } from '@/lib/utils'
import { integrationsApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Modal } from '@/components/ui/Modal'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { ErrorBanner } from '@/components/ui/ErrorBanner'

interface CredentialField {
  name: string
  label: string
  type: string
  required: boolean
  placeholder?: string
  help?: string
}

interface IntegrationStatus {
  provider: string
  display_name: string
  auth_type: 'oauth' | 'credentials'
  configured: boolean
  connected: boolean
  display_metadata: Record<string, unknown>
  connected_at?: string
  credential_fields?: CredentialField[] | null
  browsable: boolean
  resource_noun: string
  supports_sql: boolean
}

function SuccessBanner({ message }: { message: string }) {
  return (
    <div className="rounded border border-good/40 bg-[var(--good-soft)] px-3 py-2 text-xs text-good">
      {message}
    </div>
  )
}

// Best-effort human label for whatever a provider put in display_metadata --
// account_email is the common case (Google), other providers may use a
// different key (e.g. account_identifier for Snowflake, access_key_id for AWS).
function summarize(metadata: Record<string, unknown>): string | null {
  const candidate = metadata.account_email ?? metadata.account_identifier ?? metadata.username
  return typeof candidate === 'string' ? candidate : null
}

// Renders whatever credential_fields the backend sent for this provider --
// works for any future credential-style provider (Snowflake, AWS, ...)
// with no frontend changes, since the fields themselves are data, not code.
function CredentialConnectModal({
  integration, open, onClose,
}: { integration: IntegrationStatus | null; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const [values, setValues] = useState<Record<string, string>>({})
  const [revealed, setRevealed] = useState<Record<string, boolean>>({})

  const mut = useMutation({
    mutationFn: () => integrationsApi.connectWithCredentials(integration!.provider, values),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['integrations'] })
      onClose()
    },
  })

  const fields = integration?.credential_fields ?? []

  // Clear on every close: these are secrets, and a half-filled form from a
  // previous provider must never bleed into the next one. Also drops a stale
  // error so reopening starts clean.
  useEffect(() => {
    if (!open) {
      setValues({})
      setRevealed({})
      mut.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  if (!integration) return null

  const missing = fields.filter((f) => f.required && !(values[f.name] ?? '').trim())
  const canSubmit = missing.length === 0 && !mut.isPending
  const submit = () => { if (canSubmit) mut.mutate() }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Connect ${integration.display_name}`}
      className="max-w-xl"
      // The actions belong to the frame, not the form: they stay put while a
      // provider with many fields scrolls its body.
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={mut.isPending} disabled={!canSubmit} onClick={submit}>Connect</Button>
        </>
      }
    >
      <div className="space-y-4">
        {/* Surface the provider's own message: it distinguishes a wrong region
            (and names the right one) from bad keys from missing IAM
            permissions -- all things a generic "check the values" hides. */}
        {mut.isError && (
          <ErrorBanner message={getErrorMessage(mut.error, "Couldn't connect — check the values and try again.")} />
        )}

        {/* Two fields to a row. The layout is generic over providers, so an
            odd trailing field spans the pair rather than leaving a gap --
            S3's five fields land as 2 / 2 / 1. */}
        <div className="grid grid-cols-1 gap-x-4 gap-y-4 sm:grid-cols-2">
          {fields.map((f, i) => {
            const isSecret = f.type === 'password'
            const show = revealed[f.name] ?? false
            const spansRow = i === fields.length - 1 && fields.length % 2 === 1
            const id = `${integration.provider}-${f.name}`
            return (
              <div key={f.name} className={cn('flex flex-col gap-1.5', spansRow && 'sm:col-span-2')}>
                {/* The label is rendered here rather than through Input's own
                    prop so the relative box wraps the field alone. The reveal
                    toggle can then centre on it with inset-y-0, instead of
                    being offset by hand from a box that includes the label. */}
                <label htmlFor={id} className="text-xs font-medium text-text-secondary">
                  {f.required ? f.label : `${f.label} (optional)`}
                </label>
                <div className="relative">
                  <Input
                    id={id}
                    type={isSecret && !show ? 'password' : 'text'}
                    placeholder={f.placeholder || undefined}
                    value={values[f.name] ?? ''}
                    className={isSecret ? 'pr-9' : undefined}
                    autoComplete={isSecret ? 'new-password' : 'off'}
                    spellCheck={false}
                    onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                    onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
                  />
                  {isSecret && (
                    <button
                      type="button"
                      // A pasted secret key is long and easy to mangle; let the
                      // user confirm it landed intact before submitting.
                      aria-label={show ? 'Hide value' : 'Show value'}
                      className="absolute inset-y-0 right-2.5 flex items-center text-text-muted transition-colors duration-[180ms] ease-instrument hover:text-text-secondary"
                      onClick={() => setRevealed((r) => ({ ...r, [f.name]: !show }))}
                    >
                      {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  )}
                </div>
                {f.help && <p className="text-xs leading-relaxed text-text-muted">{f.help}</p>}
              </div>
            )
          })}
        </div>
      </div>
    </Modal>
  )
}

export function ConnectionsSettingsTab() {
  const qc = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const [disconnectTarget, setDisconnectTarget] = useState<IntegrationStatus | null>(null)
  const [credentialTarget, setCredentialTarget] = useState<IntegrationStatus | null>(null)
  // Store the provider id, not a rendered string: the catalog (and with it
  // the proper display name) may not have loaded when the redirect lands.
  const [banner, setBanner] = useState<{ type: 'ok' | 'err'; provider: string } | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: ['integrations'],
    queryFn: () => integrationsApi.list().then((r) => r.data as IntegrationStatus[]),
  })

  // Land here after any provider's OAuth round-trip (?connections=<provider>_connected
  // or ..._error) and show what happened -- generic over provider, not just Google.
  useEffect(() => {
    const result = searchParams.get('connections')
    if (!result) return
    const connected = result.endsWith('_connected')
    const provider = result.replace(/_(connected|error)$/, '')
    setBanner({ type: connected ? 'ok' : 'err', provider })
    if (connected) qc.invalidateQueries({ queryKey: ['integrations'] })
    const next = new URLSearchParams(searchParams)
    next.delete('connections')
    setSearchParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const connectMut = useMutation({
    mutationFn: (provider: string) => integrationsApi.connect(provider),
    onSuccess: (res) => {
      // Full-page navigation to the provider's own consent screen -- it
      // can't be fetched or embedded, and this is what carries us to the
      // backend callback and back.
      window.location.href = res.data.authorization_url
    },
  })

  const disconnectMut = useMutation({
    mutationFn: (provider: string) => integrationsApi.disconnect(provider),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['integrations'] })
      setDisconnectTarget(null)
    },
  })

  const bannerName = banner
    ? (data ?? []).find((i) => i.provider === banner.provider)?.display_name
        ?? banner.provider.replace(/_/g, ' ')
    : ''

  return (
    <div className="max-w-lg space-y-4">
      <Card>
        <CardHeader><CardTitle>Connections</CardTitle></CardHeader>
        <div className="space-y-3">
          {banner && (
            banner.type === 'ok'
              ? <SuccessBanner message={`${bannerName} connected.`} />
              : <ErrorBanner message={
                  `Couldn't connect ${bannerName}. The consent link may have expired, or ` +
                  'access was declined — try connecting again.'
                } />
          )}
          {connectMut.isError && (
            <ErrorBanner message={getErrorMessage(connectMut.error, "Couldn't start the connection. Please try again.")} />
          )}

          {isLoading ? (
            <p className="text-xs text-text-muted">Loading…</p>
          ) : (
            (data ?? []).map((integration) => {
              const summary = summarize(integration.display_metadata)
              return (
                <div
                  key={integration.provider}
                  className="flex items-center justify-between rounded border border-line bg-surface-sunken px-4 py-3"
                >
                  <div>
                    <p className="text-sm font-medium text-text">{integration.display_name}</p>
                    <p className="mt-0.5 text-xs text-text-muted">
                      {integration.connected
                        ? (summary ? `Connected as ${summary}` : 'Connected')
                        : integration.configured
                          ? `Import data directly from ${integration.display_name}.`
                          : 'Not configured on this server yet.'}
                    </p>
                  </div>
                  {integration.connected ? (
                    <Button variant="secondary" size="sm" onClick={() => setDisconnectTarget(integration)}>
                      Disconnect
                    </Button>
                  ) : (
                    <Button
                      size="sm"
                      disabled={!integration.configured}
                      loading={connectMut.isPending && connectMut.variables === integration.provider}
                      onClick={() => {
                        connectMut.reset()
                        if (integration.auth_type === 'oauth') connectMut.mutate(integration.provider)
                        else setCredentialTarget(integration)
                      }}
                    >
                      Connect
                    </Button>
                  )}
                </div>
              )
            })
          )}
        </div>
      </Card>

      <ConfirmDialog
        open={!!disconnectTarget}
        onClose={() => setDisconnectTarget(null)}
        onConfirm={() => disconnectTarget && disconnectMut.mutate(disconnectTarget.provider)}
        title={`Disconnect ${disconnectTarget?.display_name}?`}
        description="You'll need to reconnect to import from it again."
        confirmLabel="Disconnect"
        variant="danger"
        loading={disconnectMut.isPending}
        error={disconnectMut.isError ? getErrorMessage(disconnectMut.error, "Couldn't disconnect. Please try again.") : null}
      />

      <CredentialConnectModal
        integration={credentialTarget}
        open={!!credentialTarget}
        onClose={() => setCredentialTarget(null)}
      />
    </div>
  )
}
