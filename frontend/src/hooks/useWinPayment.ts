import { useEffect, useRef, useState } from 'react'
import { AuctionError, payForWin, type Win } from '../api/auctions'
import { price } from '../productDisplay'

/** Share the confirmed winner payment between My Wins and the product page. */
export function useWinPayment(refresh: () => void) {
  const [busy, setBusy] = useState(false)
  const [paidId, setPaidId] = useState<number>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  async function pay(win: Pick<Win, 'id' | 'product_name' | 'winning_price'>) {
    if (pending.current || paidId === win.id) return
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
        refresh()
      }
    }
  }

  return { busy, paidId, message, error, pay }
}
