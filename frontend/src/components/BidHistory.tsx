import { useEffect, useState } from 'react'
import { getBids, type PublicBid } from '../api/auctions'
import { dateTime, price } from '../productDisplay'

/** A new accepted bid shifts every page, so restart from the latest masked bids. */
export function BidHistory({ id }: { id: number }) {
  const [bids, setBids] = useState<PublicBid[]>([])
  const [page, setPage] = useState(1)
  const [more, setMore] = useState(false)
  const [busy, setBusy] = useState(true)
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    setFailed(false)
    getBids(id, page, controller.signal).then(data => {
      if (controller.signal.aborted) return
      setBids(previous => page === 1 ? data.results : [...previous, ...data.results])
      setMore(Boolean(data.next))
      setBusy(false)
    }).catch(() => {
      if (controller.signal.aborted) return
      setFailed(true)
      setBusy(false)
    })
    return () => controller.abort()
  }, [id, page, retry])

  return (
    <section className="bid-history" aria-label="Bid history">
      <h2>Bid history</h2>
      {bids.length > 0 && <ol>
        {bids.map(bid => (
          <li key={bid.id}>
            <span>{bid.bidder}</span>
            <strong>{price(bid.amount)}</strong>
            <time dateTime={bid.created_at}>{dateTime.format(new Date(bid.created_at))}</time>
          </li>
        ))}
      </ol>}
      {busy && <p role="status">Loading bids…</p>}
      {failed && <p role="alert">Couldn’t load bids. <button onClick={() => setRetry(n => n + 1)}>Retry</button></p>}
      {!busy && !failed && bids.length === 0 && <p>No bids yet.</p>}
      {!busy && !failed && more && <button onClick={() => setPage(page + 1)}>Load More</button>}
    </section>
  )
}
