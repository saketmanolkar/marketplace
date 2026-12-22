import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import * as auth from './api/auth'

interface AuthState {
  user: auth.Account | null
  status: 'loading' | 'authenticated' | 'anonymous' | 'error'
  login: (fields: auth.Credentials) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('AuthProvider is missing')
  return value
}

/** Restore the server session on every native navigation, including Back from browser cache. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<auth.Account | null>(null)
  const [status, setStatus] = useState<AuthState['status']>('loading')

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    auth.currentAccount(signal).then(account => {
      if (signal.aborted) return
      setUser(account)
      setStatus(account ? 'authenticated' : 'anonymous')
    }).catch(() => {
      if (!signal.aborted) setStatus('error')
    })

    function onPageShow(event: PageTransitionEvent) {
      if (event.persisted) location.reload()
    }
    window.addEventListener('pageshow', onPageShow)
    return () => {
      controller.abort()
      window.removeEventListener('pageshow', onPageShow)
    }
  }, [])

  async function login(fields: auth.Credentials) {
    const account = await auth.login(fields)
    setUser(account)
    setStatus('authenticated')
    location.replace('/')
  }

  async function logout() {
    // Keep the signed-in header until Django confirms session invalidation.
    await auth.logout()
    setUser(null)
    setStatus('anonymous')
    location.replace('/')
  }

  return <AuthContext.Provider value={{ user, status, login, logout }}>{children}</AuthContext.Provider>
}
