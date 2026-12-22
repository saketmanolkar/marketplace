import { useCallback, useRef } from 'react'
import { getProducts } from '../api/catalogue'
import { useRequest } from '../api/useRequest'
import { useAuctionRefresh } from '../hooks/useAuctionRefresh'
import { Header } from '../components/Header'
import { CategoryNav } from '../components/CategoryNav'
import { SortDropdown } from '../components/SortDropdown'
import { ProductCard } from '../components/ProductCard'
import { Pagination } from '../components/Pagination'
import { useFilters } from './useFilters'

/** Compose the catalogue shell and let Django own visibility, matching and ordering. */
export function HomePage() {
  const { filters, change } = useFilters()
  // A stable loader keeps unrelated renders from restarting the network request.
  const load = useCallback((signal: AbortSignal) => getProducts(filters, signal), [filters])
  const { state, retry } = useRequest(load)
  const heading = useRef<HTMLHeadingElement>(null)
  const filtered = Boolean(filters.search || filters.category)
  const data = state.status === 'success' ? state.data : null
  useAuctionRefresh(retry, data ? (data.results.some(p => p.auction) ? 2000 : 15000) : null)

  function goToPage(page: number) {
    change({ page })
    // Keep keyboard users near the new cards after the pagination bar unmounts.
    heading.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }

  return (
    <>
      <Header search={filters.search} onSearch={search => change({ search })} />
      <CategoryNav selected={filters.category} onSelect={category => change({ category })} />
      <main className="container">
        <div className="toolbar">
          <div>
            <h1 ref={heading} tabIndex={-1}>{filters.search ? 'Search results' : 'Instruments'}</h1>
            <p role="status">
              {state.status === 'loading' && 'Loading instruments…'}
              {data && `${data.count} ${data.count === 1 ? 'product' : 'products'}`}
              {data && filters.search && ` for “${filters.search}”`}
            </p>
          </div>
          <SortDropdown sort={filters.sort} onChange={sort => change({ sort })} />
        </div>

        {state.status === 'loading' && (
          <div aria-hidden="true" className="grid">
            {[1, 2, 3, 4].map(index => <div key={index} className="skeleton" />)}
          </div>
        )}
        {state.status === 'error' && (
          <div role="alert" className="message">
            <h2>We couldn’t load the instruments.</h2>
            <p>Check your connection and try again.</p>
            <button onClick={retry}>Retry</button>
            {filters.page > 1 && <button onClick={() => goToPage(1)}>Back to first page</button>}
          </div>
        )}
        {data && data.results.length === 0 && (
          <div className="message">
            <h2>No instruments found.</h2>
            {filtered && (
              <button onClick={() => change({ search: '', category: null })}>Clear Filters</button>
            )}
          </div>
        )}
        {data && data.results.length > 0 && (
          <>
            <div className="grid" data-count={data.results.length}>
              {data.results.map(product => <ProductCard key={product.id} product={product} />)}
            </div>
            <Pagination data={data} page={filters.page} onPage={goToPage} />
          </>
        )}
      </main>
    </>
  )
}
