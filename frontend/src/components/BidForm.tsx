import { useEffect, useRef, useState, type FormEvent } from 'react'
import { AuctionError, placeBid, type LiveAuction } from '../api/auctions'
import { useAuth } from '../AuthContext'
import { price } from '../productDisplay'
import type { Money } from '../types/catalogue'

function validAmount(value: string): value is Money {
  return /^\d{1,10}(\.\d{1,2})?$/.test(value) && /[1-9]/.test(value)
}

interface BidProps {
  auction: LiveAuction
  disabled: boolean
  refresh: (receipt?: LiveAuction) => void
}

/** The suggested minimum can change every second. Never change a buyer's draft. */
export function BidForm({ auction, disabled, refresh }: BidProps) {
  const { user, status } = useAuth()
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  const locked = disabled || busy || status === 'loading' || status === 'error' || user?.role === 'admin'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (locked || pending.current) return
    if (!user) {
      location.assign('/login')
      return
    }
    setSuccess('')
    setError('')
    const amount = draft.trim()
    // Preserve exact decimal input. Django checks the latest minimum under lock.
    if (!validAmount(amount)) {
      setError('Enter a positive bid with up to ten whole digits and two decimal places.')
      return
    }
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    try {
      const receipt = await placeBid(auction.id, amount, controller.signal)
      if (controller.signal.aborted) return
      setDraft('')
      setSuccess(`Your bid of ${price(receipt.bid.amount)} was accepted.`)
      refresh(receipt.auction)
    } catch (reason) {
      if (controller.signal.aborted) return
      // A competing bidder may have changed the price while our POST waited.
      // Keep the rejected amount editable and request the current minimum.
      setError(reason instanceof AuctionError ? reason.message : 'Couldn’t confirm your bid. Check bid history before trying again.')
      refresh()
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return (
    <form className="bid-form" onSubmit={submit}>
      <label htmlFor="bid-amount">Bid amount (₹)</label>
      <div>
        <input id="bid-amount" inputMode="decimal" autoComplete="off" value={draft}
          placeholder={auction.minimum_next_bid} disabled={locked}
          onChange={event => { setDraft(event.target.value); setError(''); setSuccess('') }} />
        <button type="submit" disabled={locked}>{busy ? 'Submitting…' : 'Place Bid'}</button>
      </div>
      {user?.role === 'admin' && <p>Bidding requires a customer account.</p>}
      {error && <p role="alert">{error}</p>}
      {success && <p role="status">{success}</p>}
    </form>
  )
}
