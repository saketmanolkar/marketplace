import { useEffect } from 'react'

/** Refresh from the server when a visible page can change without a user action. */
export function useAuctionRefresh(refresh: () => void, interval: number | null) {
  useEffect(() => {
    if (!interval) return
    const update = () => { if (!document.hidden) refresh() }
    const timer = window.setInterval(update, interval)
    document.addEventListener('visibilitychange', update)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', update)
    }
  }, [refresh, interval])
}
