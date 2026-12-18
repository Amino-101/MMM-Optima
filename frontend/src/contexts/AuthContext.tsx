import { createContext, useState, useEffect, useRef, type ReactNode } from 'react'
import { authApi } from '@/lib/api'

interface User {
  id: string
  email: string
  username: string
  full_name?: string
}

interface AuthContextType {
  user: User | null
  token: string | null
  login: (email: string, password: string) => Promise<void>
  logout: () => void
  refreshUser: () => Promise<void>
  isLoading: boolean
}

export const AuthContext = createContext<AuthContextType | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [token, setToken] = useState<string | null>(localStorage.getItem('token'))
  const [isLoading, setIsLoading] = useState(true)
  // Prevents the effect from making a duplicate /me call when login() already fetched it.
  const skipMeRef = useRef(false)

  useEffect(() => {
    if (!token) {
      setIsLoading(false)
      return
    }
    if (skipMeRef.current) {
      skipMeRef.current = false
      setIsLoading(false)
      return
    }
    setIsLoading(true)
    authApi.me()
      .then((res) => setUser(res.data))
      .catch(() => {
        localStorage.removeItem('token')
        setToken(null)
        setUser(null)
      })
      .finally(() => setIsLoading(false))
  }, [token])

  const login = async (email: string, password: string) => {
    const res = await authApi.login(email, password)
    const t = res.data.access_token
    localStorage.setItem('token', t)
    skipMeRef.current = true  // effect will skip its own /me call
    setToken(t)
    const meRes = await authApi.me()
    setUser(meRes.data)
  }

  const logout = () => {
    localStorage.removeItem('token')
    setToken(null)
    setUser(null)
  }

  const refreshUser = async () => {
    const res = await authApi.me()
    setUser(res.data)
  }

  return (
    <AuthContext.Provider value={{ user, token, login, logout, refreshUser, isLoading }}>
      {children}
    </AuthContext.Provider>
  )
}

