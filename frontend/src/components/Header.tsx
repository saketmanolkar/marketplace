import { useEffect, useRef, useState } from 'react'
import sound from '../../sound.svg'
import { useAuth } from '../AuthContext'
import { useCart } from '../CartContext'
import { Icon } from './Icon'

interface HeaderProps {
  search: string
  onSearch: (value: string) => void
}

/** Keep unsubmitted typing local so only Enter, Search or Clear starts a request. */
export function Header({ search, onSearch }: HeaderProps) {
  const { user, status, logout } = useAuth()
  const { cart, error } = useCart()
  const count = cart?.total_quantity ?? 0
  const [loggingOut, setLoggingOut] = useState(false)
  const [logoutError, setLogoutError] = useState(false)
  const [draft, setDraft] = useState(search)
  const input = useRef<HTMLInputElement>(null)

  // Back, Forward and Clear Filters can change the search outside this form.
  useEffect(() => setDraft(search), [search])

  async function signOut() {
    setLoggingOut(true)
    setLogoutError(false)
    try {
      await logout()
    } catch {
      setLoggingOut(false)
      setLogoutError(true)
    }
  }

  function submit(value: string) {
    const trimmed = value.trim()
    setDraft(trimmed)
    onSearch(trimmed)
  }

  return (
    <header className="masthead">
      <div className="container masthead-inner">
        <a className="brand" href="/">
          <img src={sound} width="40" height="40" alt="" />
          {document.title}
        </a>
        <div className="account-links" aria-busy={status === 'loading'}>
          {user?.role === 'admin' ? <a href="/manage/products">Manage products</a> : <a className="cart-link" href="/cart"
            aria-label={error && !cart ? 'Shopping cart unavailable' : `Shopping cart, ${count} items`}>
            <Icon name="cart" /><span>{error && !cart ? '!' : count}</span>
          </a>}
          {user ? (
            <>
              {user.role === 'buyer' && <>
                <a className="orders-link" href="/orders">My Orders</a>
                <a className="wins-link" href="/my-wins">My Wins</a>
              </>}
              <span title={user.email}>{user.username || user.email}</span>
              <button type="button" disabled={loggingOut} onClick={signOut}>
                {loggingOut ? 'Logging out…' : 'Logout'}
              </button>
            </>
          ) : status === 'loading' ? <span>Checking session…</span> : (
            <>
              <a href="/login">Login</a>
              <a href="/register">Register</a>
            </>
          )}
        </div>
        <form role="search" onSubmit={event => {
          event.preventDefault()
          submit(draft)
        }}>
          <div className="search-input">
            <Icon name="search" />
            <input ref={input} type="search" aria-label="Search musical instruments"
              placeholder="Search musical instruments..." value={draft}
              onChange={event => setDraft(event.target.value)} />
            {(draft || search) && (
              <button type="button" aria-label="Clear search" onClick={() => {
                submit('')
                input.current?.focus()
              }}>
                <Icon name="clear" />
              </button>
            )}
          </div>
          <button className="search-submit" type="submit">Search</button>
        </form>
      </div>
      {logoutError && <p className="container session-warning" role="alert">
        Logout failed. Please try again or refresh the page.
      </p>}
      {status === 'error' && <p className="container session-warning" role="alert">
        Couldn’t check your session. <button onClick={() => location.reload()}>Retry</button>
      </p>}
    </header>
  )
}
