import { useState, type FormEvent } from 'react'
import { useNavigate, Navigate, Link } from 'react-router-dom'
import { useAuth } from '@/contexts/useAuth'
import { LogoMark } from '@/components/brand/LogoMark'
import { authApi } from '@/lib/api'
import { getErrorMessage } from '@/lib/errors'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { ErrorBanner } from '@/components/ui/ErrorBanner'

export function RegisterPage() {
  const { user, isLoading, login } = useAuth()
  const navigate = useNavigate()
  const [fullName, setFullName] = useState('')
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (!isLoading && user) return <Navigate to="/projects" replace />

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')

    if (password !== confirm) {
      setError('Passwords do not match.')
      return
    }
    if (password.length < 8) {
      setError('Password must be at least 8 characters.')
      return
    }

    setLoading(true)
    try {
      await authApi.register({ email, username, password, full_name: fullName })
      await login(email, password)
      navigate('/projects')
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Registration failed. Email or username may already be in use.'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-ground px-4 py-12">
      <div className="w-full max-w-sm">
        {/* Logo */}
        <div className="mb-8 flex flex-col items-center">
          <LogoMark size={48} className="mb-3" />
          <h1 className="font-display text-xl font-medium text-text">MMM Optima</h1>
          <p className="text-sm text-text-muted">Marketing Mix Modeling Platform</p>
        </div>

        {/* Form */}
        <div className="rounded-md border border-line bg-surface-1 p-6">
          <h2 className="mb-5 text-base font-semibold text-text">Create your account</h2>
          <form onSubmit={handleSubmit} className="space-y-4" autoComplete="on">
            <Input
              label="Full name"
              type="text"
              placeholder="Jane Smith"
              autoComplete="name"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              required
            />
            <Input
              label="Username"
              type="text"
              placeholder="janesmith"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value.toLowerCase().replace(/\s/g, ''))}
              required
            />
            <Input
              label="Email"
              type="email"
              placeholder="you@company.com"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
            <Input
              label="Password"
              type="password"
              placeholder="Min. 8 characters"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
            <Input
              label="Confirm password"
              type="password"
              placeholder="Repeat password"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              required
            />
            <ErrorBanner message={error} />
            <Button type="submit" loading={loading} className="w-full">
              Create account
            </Button>
          </form>
        </div>

        <p className="mt-4 text-center text-sm text-text-muted">
          Already have an account?{' '}
          <Link to="/login" className="font-medium text-accent hover:text-accent-hover">
            Sign in
          </Link>
        </p>

        <p className="mt-4 text-center text-xs text-text-muted">
          Enterprise Marketing Mix Modeling
        </p>
      </div>
    </div>
  )
}
