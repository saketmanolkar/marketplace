import { useCallback, useEffect, useRef, useState } from 'react'
import { AuctionError, getAuction, type LiveAuction } from '../api/auctions'

/** One-second polling targets the two-second update requirement using plain HTTP. */
export function useAuctionPolling(id: number) {
  const [snapshot, setSnapshot] = useState<{ auction: LiveAuction; offset: number }>()
  const [failed, setFailed] = useState(false)
  const restart = useRef<((receipt?: LiveAuction) => void) | null>(null)
  const refresh = useCallback((receipt?: LiveAuction) => restart.current?.(receipt), [])

  useEffect(() => {
    let timer: number
    let pending: AbortController | undefined

    function publish(auction: LiveAuction) {
      // Adjust the browser clock using the server timestamp at receipt. Deadline
      // extensions arrive as a new end_time, never as minutes added in React.
      const offset = Date.parse(auction.server_time) - Date.now()
      setSnapshot(previous => {
        if (previous && Date.parse(previous.auction.server_time) > Date.parse(auction.server_time)) {
          return previous
        }
        return { auction, offset }
      })
      setFailed(false)
    }

    async function poll() {
      const controller = new AbortController()
      pending = controller
      const started = performance.now()
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)])
        const auction = await getAuction(id, signal)
        if (controller.signal.aborted) return
        publish(auction)
        // Overdue rounds retain their stored status until the worker closes them.
        if (!['ACTIVE', 'SCHEDULED', 'AWAITING_PAYMENT'].includes(auction.status)) return
      } catch (error) {
        if (controller.signal.aborted) return
        setFailed(true)
        if (error instanceof AuctionError && error.status === 404) return
      }
      // Schedule only after completion so a slow request never stacks up polls.
      timer = window.setTimeout(poll, Math.max(250, 1000 - (performance.now() - started)))
    }

    function cancel() {
      window.clearTimeout(timer)
      pending?.abort()
    }

    restart.current = receipt => {
      // A bid or deadline supersedes any GET already in flight.
      cancel()
      if (receipt) publish(receipt)
      void poll()
    }
    void poll()
    return () => {
      restart.current = null
      cancel()
    }
  }, [id])

  return { auction: snapshot?.auction, offset: snapshot?.offset ?? 0, failed, refresh }
}
