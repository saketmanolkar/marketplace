import { useCallback, useEffect, useRef, useState } from 'react'
import { AuctionError, getWins, payForWin, type Win } from '../api/auctions'
import { useRequest } from '../api/useRequest'
import { useAuctionRefresh } from '../hooks/useAuctionRefresh'
import { useAuth } from '../AuthContext'
import { CategoryNav } from '../components/CategoryNav'
import { Header } from '../components/Header'
import { ProductImage } from '../components/ProductMedia'
import { dateTime, price } from '../productDisplay'

/** Only mount private requests after session restoration, scoped to the current buyer. */
export function MyWinsPage() {
  const { status, user } = useAuth()
  useEffect(() => {
    if (status === 'anonymous') location.replace('/login')
  }, [status])

  return (
    <>
      <Header search="" onSearch={search => location.assign('/?' + new URLSearchParams({ search }))} />
      <CategoryNav selected={null} onSelect={id => location.assign(id ? '/?category=' + id : '/')} />
      <main className="container wins-page">
        <h1>My Wins</h1>
        {user?.role === 'buyer' ? <Wins key={user.id} />
          : <p role="status">{status === 'loading' ? 'Checking session…' : 'A customer account is required.'}</p>}
      </main>
    </>
  )
}

function Wins() {
  const [page, setPage] = useState(1)
  const load = useCallback((signal: AbortSignal) => getWins(page, signal), [page])
  const { state, retry } = useRequest(load)
  const [busy, setBusy] = useState(false)
  useAuctionRefresh(retry, !busy && state.status === 'success' ? 5000 : null)
  const [paidId, setPaidId] = useState<number>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  async function pay(win: Win) {
    if (pending.current || !win.payment_required) return
    if (!window.confirm(`Confirm mock payment of ${price(win.winning_price)} for ${win.product_name}?`)) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')
    setMessage('')
    try {
      // Winner payments bypass the cart. Re-read the page after the server commits
      // so a decline keeps its reservation and a paid win loses its payment button.
      const receipt = await payForWin(win.id, controller.signal)
      if (!controller.signal.aborted) {
        setPaidId(receipt.auction.id)
        setMessage(`${receipt.message} ${win.product_name} · ${price(win.winning_price)}`)
      }
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(reason instanceof AuctionError ? reason.message : 'Couldn’t confirm payment. Check your payment status.')
      }
    } finally {
      pending.current = null
      if (!controller.signal.aborted) {
        setBusy(false)
        retry()
      }
    }
  }

  if (state.status === 'loading') return <p role="status">Loading wins…</p>
  if (state.status === 'error') return <p role="alert">Couldn’t load your wins. <button onClick={retry}>Retry</button></p>
  const { results, next, previous } = state.data
  return (
    <>
      {message && <p role="status" className="win-paid">{message}</p>}
      {error && <p role="alert" className="cart-error">{error}</p>}
      {state.refreshFailed && <p role="alert">Couldn’t refresh payment status. <button onClick={retry}>Retry</button></p>}
      {results.length === 0 && <p>You haven’t won any auctions yet. <a href="/">Browse instruments</a></p>}
      <div className="wins-list">
        {results.map(win => (
          <article key={win.id} className="cart-line">
            <a href={`/products/${win.product_id}`} className="cart-image" aria-label={win.product_name}>
              <ProductImage product={{ image: win.image, name: win.product_name }} lazy />
            </a>
            <div className="cart-info">
              <h2><a href={`/products/${win.product_id}`}>{win.product_name}</a></h2>
              <p>Ended <time dateTime={win.end_time}>{dateTime.format(new Date(win.end_time))}</time></p>
              <p className={win.payment_completed ? 'win-paid' : 'unavailable'}>
                {win.payment_completed ? 'Paid' : 'Awaiting payment'}
              </p>
            </div>
            <div className="line-total">
              <div>Winning price<strong>{price(win.winning_price)}</strong></div>
              {win.payment_required && <button disabled={busy || state.refreshFailed || paidId === win.id} onClick={() => pay(win)}>Pay Now</button>}
            </div>
          </article>
        ))}
      </div>
      {(next || previous) && <nav className="pagination" aria-label="Wins pages">
        <button disabled={busy || !previous} onClick={() => setPage(page - 1)}>Previous</button>
        <span>Page {page}</span>
        <button disabled={busy || !next} onClick={() => setPage(page + 1)}>Next</button>
      </nav>}
    </>
  )
}
