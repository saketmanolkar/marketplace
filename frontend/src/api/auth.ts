/** Safe fields returned by Django's AccountSerializer. */
export interface Account {
  id: number
  email: string
  username: string | null
  role: 'buyer' | 'admin'
}

export interface Credentials {
  email: string
  password: string
}

interface Registration extends Credentials {
  first_name: string
  last_name: string
  username: string
  confirm_password: string
}

export type FormErrors = Record<string, string[]>

export class AuthError extends Error {
  constructor(public errors: FormErrors) {
    super('Account request failed')
  }
}

// Django manages both cookies. Keep only the masked CSRF value in memory.
let token: string | undefined

async function refreshCsrf(signal?: AbortSignal) {
  token = undefined
  const response = await fetch('/api/auth/csrf/', { credentials: 'same-origin', signal })
  if (!response.ok) throw new Error('Could not obtain a CSRF token')
  const data: { csrf_token: string } = await response.json()
  if (!signal?.aborted) token = data.csrf_token
  return response.headers.get('X-Authenticated') !== '0'
}

/** Guests can skip an expected 403. Only /me/ supplies the actual identity. */
export async function currentAccount(signal: AbortSignal): Promise<Account | null> {
  if (!await refreshCsrf(signal)) return null
  const response = await fetch('/api/auth/me/', { credentials: 'same-origin', signal })
  // A session can expire between the two requests.
  if (response.status === 403) return null
  if (!response.ok) throw new Error('Could not restore session')
  return response.json()
}

/** Shared same-origin transport for authenticated writes. */
export async function sessionRequest(path: `/api/${string}`, method: 'POST' | 'PATCH' | 'DELETE', body?: unknown, signal?: AbortSignal) {
  if (!token) await refreshCsrf()
  // Let the browser set the multipart boundary for uploaded product images.
  const multipart = body instanceof FormData
  const response = await fetch(path, {
    method,
    signal,
    mode: 'same-origin',
    credentials: 'same-origin',
    headers: multipart ? { 'X-CSRFToken': token! } : { 'Content-Type': 'application/json', 'X-CSRFToken': token! },
    body: multipart ? body : JSON.stringify(body),
  })
  // Another tab may have rotated the cookie. Refresh on the next explicit
  // attempt, without automatically replaying a potentially costly operation.
  if (response.status === 403) token = undefined
  return response
}

async function postAccount(action: 'register' | 'login', fields: Registration | Credentials): Promise<Account> {
  const response = await sessionRequest(`/api/auth/${action}/`, 'POST', fields)
  if (response.status === 400) throw new AuthError(await response.json())
  if (response.status === 403) {
    throw new AuthError({ non_field_errors: ['Your session changed. Please try again.'] })
  }
  if (!response.ok) throw new Error('Account request failed')
  return response.json()
}

export function register(fields: Registration) {
  return postAccount('register', fields)
}

export async function login(fields: Credentials) {
  const account = await postAccount('login', fields)
  // Login has already succeeded. A temporary token fetch failure must not
  // report bad credentials. The next write will request a fresh token.
  await refreshCsrf().catch(() => undefined)
  return account
}

export async function logout() {
  const response = await sessionRequest('/api/auth/logout/', 'POST', {})
  if (!response.ok) throw new Error('Logout failed')
  token = undefined
}
