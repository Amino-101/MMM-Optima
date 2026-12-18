import { Navigate } from 'react-router-dom'
import { useAuth } from '@/contexts/useAuth'
import { PageLoader } from '@/components/ui/Spinner'

export function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, isLoading, token } = useAuth()

  if (isLoading) return <PageLoader />
  if (!token || !user) return <Navigate to="/login" replace />

  return <>{children}</>
}
