import { useCallback, type ReactNode } from 'react'
import { getProductDetails, queryString } from '../api/catalogue'
import { useRequest } from '../api/useRequest'
import { useAuctionRefresh } from '../hooks/useAuctionRefresh'
import { CartControls } from '../components/CartControls'
import { AuctionPanel } from '../components/AuctionPanel'
import { CategoryNav } from '../components/CategoryNav'
import { Header } from '../components/Header'
import { Icon } from '../components/Icon'
import { ListingBadge, ProductImage } from '../components/ProductMedia'
import { ProductQA } from '../components/ProductQA'
import { Specifications } from '../components/Specifications'
import { price } from '../productDisplay'
import type { Filters, ProductDetails } from '../types/catalogue'
import { readFilters } from './useFilters'

/** Keep the catalogue query on direct links, including refreshes and new tabs. */
function PageShell({ children, category }: { children: ReactNode; category?: number }) {
  const filters = readFilters()
  function browse(patch: Partial<Filters>) {
    location.assign('/?' + queryString({ ...filters, ...patch, page: 1 }))
  }

  return (
    <>
      <Header search={filters.search} onSearch={search => browse({ search })} />
      <CategoryNav selected={category ?? filters.category} onSelect={category => browse({ category })} />
      <main className="container detail-page">
        {children}
        <a className="back-link" href={'/' + location.search}>
          <Icon name="back" /> Back to catalogue
        </a>
      </main>
    </>
  )
}

export function RouteError({ title }: { title: string }) {
  return (
    <PageShell>
      <div className="detail-message">
        <h1>{title}</h1>
        <p>Check the address or browse the catalogue for another instrument.</p>
      </div>
    </PageShell>
  )
}

function FixedPrice({ product }: { product: ProductDetails }) {
  const available = product.is_available && product.can_purchase
  return (
    <>
      <strong className="detail-price">{price(product.price)}</strong>
      <p className={product.is_available ? 'stock' : 'unavailable'}>
        {product.is_available ? 'In stock' : 'Out of stock'} · {product.available_quantity} available
      </p>
      <div className="purchase-area">
        <CartControls product={product} available={available} />
      </div>
    </>
  )
}

export function ProductDetailsPage({ id }: { id: number }) {
  const load = useCallback((signal: AbortSignal) => getProductDetails(id, signal), [id])
  const { state, refresh } = useRequest(load)
  // A relisted product gets a new auction ID. The live panel polls only its own round.
  useAuctionRefresh(refresh, state.status === 'success' && state.data.auction ? 15000 : null)

  if (state.status === 'loading') {
    return <PageShell><p role="status" className="detail-message">Loading product details…</p></PageShell>
  }
  if (state.status === 'error') {
    if (state.httpStatus === 404) return <RouteError title="Product not found" />
    return (
      <PageShell>
        <div className="detail-message" role="alert">
          <h1>We couldn’t load this product.</h1>
          <p>{state.httpStatus ? 'The store is temporarily unavailable.' : 'Check your connection and try again.'}</p>
          <button onClick={refresh}>Retry</button>
        </div>
      </PageShell>
    )
  }

  const product = state.data
  return (
    <PageShell category={product.category.id}>
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <a href="/">Home</a>
        <Icon name="chevron" />
        <a href={`/?category=${product.category.id}`}>{product.category.name}</a>
        <Icon name="chevron" />
        <span aria-current="page">{product.name}</span>
      </nav>

      <article className="product-page">
        <div className="product-overview">
          <div className="detail-photo"><ProductImage product={product} /></div>
          <div className="summary">
            <ListingBadge type={product.listing_type} />
            <h1>{product.name}</h1>
            {product.listing_type === 'FIXED_PRICE'
              ? <FixedPrice product={product} />
              : product.auction
                ? <AuctionPanel key={product.auction.id} product={product} initial={product.auction} />
                : <p className="unavailable">Auction details unavailable. Bidding and purchases are unavailable.</p>}
          </div>
        </div>
        <div className="product-facts">
          <section aria-labelledby="description-heading">
            <h2 id="description-heading">Description</h2>
            <p>{product.description.trim() || 'No description available.'}</p>
            {!!product.tags?.length && <ul className="product-tags" aria-label="Product tags">
              {product.tags.map(tag => <li key={tag}>{tag}</li>)}
            </ul>}
          </section>
          <Specifications fields={product.specifications} />
        </div>
        <ProductQA key={product.id} productId={product.id} />
      </article>
    </PageShell>
  )
}
