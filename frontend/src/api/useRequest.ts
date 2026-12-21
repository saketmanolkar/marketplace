import { useCallback, useEffect, useRef, useState } from 'react'
import { CatalogueError } from './catalogue'

type RequestState<T> =
  | { status: 'loading' }
  | { status: 'success'; data: T; refreshFailed: boolean }
  | { status: 'error'; httpStatus?: number }

/** Each resource loads and retries independently so a failed menu never blocks browsing. */
export function useRequest<T>(load: (signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<RequestState<T>>({ status: 'loading' })
  const request = useRef<(() => void) | null>(null)
  const refresh = useCallback(() => request.current?.(), [])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let busy = false
    let queued = false
    let hasData = false

    async function run() {
      // A countdown and the periodic poll can fire together. Share one request
      // and keep the last good response visible throughout background refreshes.
      if (signal.aborted) return
      if (busy) {
        // A save may finish during a background poll. Fetch the committed state next.
        queued = true
        return
      }
      busy = true
      if (!hasData) setState({ status: 'loading' })
      try {
        const data = await load(signal)
        if (signal.aborted) return
        hasData = true
        setState({ status: 'success', data, refreshFailed: false })
      } catch (error) {
        if (signal.aborted) return
        const httpStatus = error instanceof CatalogueError ? error.status : undefined
        if (hasData && httpStatus !== 404 && httpStatus !== 403 && httpStatus !== 401) {
          setState(previous => previous.status === 'success'
            ? { ...previous, refreshFailed: true }
            : previous)
        } else {
          hasData = false
          setState({ status: 'error', httpStatus })
        }
      } finally {
        busy = false
        if (queued) {
          queued = false
          void run()
        }
      }
    }

    request.current = run
    void run()
    return () => {
      controller.abort()
      request.current = null
    }
  }, [load])

  return { state, retry: refresh, refresh }
}
