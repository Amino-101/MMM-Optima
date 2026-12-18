import { useState } from 'react'
import { useAuth } from '@/contexts/useAuth'
import { authApi } from '@/lib/api'
import { Card, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { Button } from '@/components/ui/Button'
import { ErrorBanner } from '@/components/ui/ErrorBanner'

function SuccessBanner({ message }: { message: string }) {
  return (
    <div className="rounded border border-good/40 bg-[var(--good-soft)] px-3 py-2 text-xs text-good">
      {message}
    </div>
  )
}

export function GeneralSettingsTab() {
  const { user, refreshUser } = useAuth()

  // Profile form
  const [fullName, setFullName] = useState(user?.full_name ?? '')
  const [email, setEmail] = useState(user?.email ?? '')
  const [profileSaving, setProfileSaving] = useState(false)
  const [profileMsg, setProfileMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  // Password form
  const [currentPw, setCurrentPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [confirmPw, setConfirmPw] = useState('')
  const [pwSaving, setPwSaving] = useState(false)
  const [pwMsg, setPwMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  async function handleProfileSave(e: React.FormEvent) {
    e.preventDefault()
    setProfileSaving(true)
    setProfileMsg(null)
    try {
      await authApi.updateProfile({
        full_name: fullName || undefined,
        email: email !== user?.email ? email : undefined,
      })
      await refreshUser()
      setProfileMsg({ type: 'ok', text: 'Profile updated.' })
    } catch (err: any) {
      setProfileMsg({ type: 'err', text: err?.response?.data?.detail ?? 'Failed to update profile.' })
    } finally {
      setProfileSaving(false)
    }
  }

  async function handlePasswordSave(e: React.FormEvent) {
    e.preventDefault()
    setPwMsg(null)
    if (newPw !== confirmPw) {
      setPwMsg({ type: 'err', text: 'New passwords do not match.' })
      return
    }
    if (newPw.length < 8) {
      setPwMsg({ type: 'err', text: 'New password must be at least 8 characters.' })
      return
    }
    setPwSaving(true)
    try {
      await authApi.changePassword({ current_password: currentPw, new_password: newPw })
      setCurrentPw('')
      setNewPw('')
      setConfirmPw('')
      setPwMsg({ type: 'ok', text: 'Password changed successfully.' })
    } catch (err: any) {
      setPwMsg({ type: 'err', text: err?.response?.data?.detail ?? 'Failed to change password.' })
    } finally {
      setPwSaving(false)
    }
  }

  return (
    <div className="space-y-4 max-w-lg">
      {/* Profile */}
      <Card>
        <CardHeader><CardTitle>Profile</CardTitle></CardHeader>
        <form onSubmit={handleProfileSave} className="space-y-3">
          <Input
            label="Full name"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            placeholder="Your name"
          />
          <Input
            label="Email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
          />
          <Input label="Username" value={user?.username ?? ''} readOnly />
          {profileMsg && (
            profileMsg.type === 'ok'
              ? <SuccessBanner message={profileMsg.text} />
              : <ErrorBanner message={profileMsg.text} />
          )}
          <Button type="submit" size="sm" disabled={profileSaving}>
            {profileSaving ? 'Saving…' : 'Save changes'}
          </Button>
        </form>
      </Card>

      {/* Password */}
      <Card>
        <CardHeader><CardTitle>Change Password</CardTitle></CardHeader>
        <form onSubmit={handlePasswordSave} className="space-y-3">
          <Input
            label="Current password"
            type="password"
            value={currentPw}
            onChange={(e) => setCurrentPw(e.target.value)}
            placeholder="••••••••"
            autoComplete="current-password"
          />
          <Input
            label="New password"
            type="password"
            value={newPw}
            onChange={(e) => setNewPw(e.target.value)}
            placeholder="Min 8 characters"
            autoComplete="new-password"
          />
          <Input
            label="Confirm new password"
            type="password"
            value={confirmPw}
            onChange={(e) => setConfirmPw(e.target.value)}
            placeholder="Repeat new password"
            autoComplete="new-password"
          />
          {pwMsg && (
            pwMsg.type === 'ok'
              ? <SuccessBanner message={pwMsg.text} />
              : <ErrorBanner message={pwMsg.text} />
          )}
          <Button type="submit" size="sm" disabled={pwSaving || !currentPw || !newPw || !confirmPw}>
            {pwSaving ? 'Saving…' : 'Change password'}
          </Button>
        </form>
      </Card>
    </div>
  )
}
