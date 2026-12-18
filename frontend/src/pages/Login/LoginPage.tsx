import { useState, type FormEvent } from 'react'
import { useNavigate, Navigate, Link } from 'react-router-dom'
import axios from 'axios'
import { useAuth } from '@/contexts/useAuth'
import { LogoMark } from '@/components/brand/LogoMark'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { ErrorBanner } from '@/components/ui/ErrorBanner'

export function LoginPage() {
  const { login, user, isLoading } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (!isLoading && user) return <Navigate to="/projects" replace />

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      await login(email, password)
      navigate('/projects')
    } catch (err) {
      const isNetworkError = axios.isAxiosError(err) && !err.response
      setError(
        isNetworkError
          ? 'Cannot reach the server. Make sure the backend is running.'
          : 'Invalid email or password.'
      )
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-ground px-4">
      <div className="w-full max-w-sm">
        {/* Logo */}
        <div className="mb-8 flex flex-col items-center">
          <LogoMark size={48} className="mb-3" />
          <h1 className="font-display text-xl font-medium text-text">MMM Optima</h1>
          <p className="text-sm text-text-muted">Marketing Mix Modeling Platform</p>
        </div>

        {/* Form */}
        <div className="rounded-md border border-line bg-surface-1 p-6">
          <h2 className="mb-5 text-base font-semibold text-text">Sign in to your account</h2>
          <form onSubmit={handleSubmit} className="space-y-4" autoComplete="on">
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
              placeholder="••••••••"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
            <ErrorBanner message={error} />
            <Button type="submit" loading={loading} className="w-full">
              Sign in
            </Button>
          </form>
        </div>

        <p className="mt-4 text-center text-sm text-text-muted">
          Don't have an account?{' '}
          <Link to="/register" className="font-medium text-accent hover:text-accent-hover">
            Create one
          </Link>
        </p>

        <p className="mt-4 text-center text-xs text-text-muted">
          Enterprise Marketing Mix Modeling
        </p>
      </div>
    </div>
  )
}
