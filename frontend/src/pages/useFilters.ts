import { useEffect, useState } from 'react'
import { queryString } from '../api/catalogue'
import { sortLabels, type Filters } from '../types/catalogue'

function positiveId(value: string | null) {
  const number = Number(value)
  return Number.isSafeInteger(number) && number > 0 ? number : null
}

/** Browser history is an input, so validate links before fetching their page. */
export function readFilters(): Filters {
  const params = new URLSearchParams(location.search)
  const sort = params.get('sort')
  return {
    search: params.get('search')?.trim() ?? '',
    category: positiveId(params.get('category')),
    page: positiveId(params.get('page')) ?? 1,
    sort: sort && Object.hasOwn(sortLabels, sort) ? sort as Filters['sort'] : 'newest',
  }
}

/** One committed filter set drives every control, page request and history entry. */
export function useFilters() {
  const [filters, setFilters] = useState(readFilters)

  useEffect(() => {
    const restore = () => setFilters(readFilters())
    window.addEventListener('popstate', restore)
    return () => window.removeEventListener('popstate', restore)
  }, [])

  function change(patch: Partial<Filters>) {
    // Search, sort and category changes start at page one. Only navigation
    // supplies an explicit page, preserving all the other filters.
    const next = { ...filters, page: 1, ...patch }
    const query = queryString(next)
    if (query !== queryString(filters)) {
      window.history.pushState(null, '', '?' + query)
      setFilters(next)
    }
  }

  return { filters, change }
}
