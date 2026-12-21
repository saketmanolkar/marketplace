import { useEffect, useState } from 'react'
import { Icon } from './Icon'

interface CountdownProps {
  deadline: string
  offset: number
  label: string
  onElapsed: () => void
}

function duration(seconds: number) {
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor(seconds / 3600) % 24
  const minutes = Math.floor(seconds / 60) % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${days ? days + 'd ' : ''}${pad(hours)}h ${pad(minutes)}m ${pad(seconds % 60)}s`
}

/** The browser clock drives the display only. Ask Django for the actual transition. */
export function AuctionCountdown({ deadline, offset, label, onElapsed }: CountdownProps) {
  // Translate the current server deadline into the local clock used by the timer.
  const target = Date.parse(deadline) - offset
  const [now, setNow] = useState(Date.now)

  useEffect(() => {
    let timer: number
    function tick() {
      // Recompute from the absolute deadline after a suspended tab or extension.
      const current = Date.now()
      setNow(current)
      const remaining = target - current
      if (remaining > 0) {
        timer = window.setTimeout(tick, Math.min(1000, remaining))
      } else {
        onElapsed()
      }
    }
    tick()
    return () => window.clearTimeout(timer)
  }, [target, onElapsed])

  const seconds = Math.max(0, Math.ceil((target - now) / 1000))
  return (
    <div className="countdown" role="timer" aria-live="off">
      <Icon name="clock" />
      {seconds > 0 ? <>{label} <strong>{duration(seconds)}</strong></> : 'Waiting for auction update'}
    </div>
  )
}
