import { auctionLabels, dateTime, price } from '../productDisplay'
import type { Auction, Product } from '../types/catalogue'
import { Icon } from './Icon'
import { ListingBadge, ProductImage } from './ProductMedia'

/** Display the server's status and deadline in the visitor's local time zone. */
function AuctionTiming({ auction }: { auction: Auction }) {
  const scheduled = auction.status === 'SCHEDULED' && !auction.is_expired
  const date = scheduled ? auction.start_time : auction.end_time
  const status = auction.is_expired ? 'Expired' : auctionLabels[auction.status]
  const timing = scheduled ? 'Starts' : auction.is_expired ? 'Ended' : 'Ends'
  return (
    <div className="timing">
      <Icon name="clock" />
      <span>{status} · {timing} <time dateTime={date}>{dateTime.format(new Date(date))}</time></span>
    </div>
  )
}

/** The grid never infers a bid or purchase permission from price comparisons. */
export function ProductCard({ product }: { product: Product }) {
  // Carry the current grid query even for a new tab, with no external return URL.
  const href = `/products/${product.id}${location.search}`
  const { auction, listing_type: type, current_bid: bid } = product
  const fixed = type === 'FIXED_PRICE'
  // Without an accepted bid the API's current_price is the opening amount.
  const displayPrice = fixed ? product.price : bid ?? auction?.current_price ?? null
  const stock = product.is_available ? `${product.available_quantity} available` : 'Unavailable'

  return (
    <article className="product">
      <a href={href} className="photo" aria-label={`View ${product.name}`}>
        <ProductImage product={product} lazy />
        <ListingBadge type={type} />
      </a>
      <div className="product-info">
        <div className="meta">
          <span>{product.category.name}</span>
          <span className={product.is_available ? 'stock' : ''}>{stock}</span>
        </div>
        <h2><a href={href}>{product.name}</a></h2>
        {auction && <AuctionTiming auction={auction} />}
        <div className="product-bottom">
          <div>
            {!fixed && <span className="price-label">{bid === null ? 'Starting price' : 'Current bid'}</span>}
            <strong className="amount">{price(displayPrice)}</strong>
            {type === 'AUCTION_BUY_NOW' && (
              <span className="buy-now">
                {auction?.can_buy_now && product.can_purchase && product.price
                  ? `Buy Now: ${price(product.price)}`
                  : 'Buy Now unavailable'}
              </span>
            )}
          </div>
          <a className="details" href={href}>View Details <Icon name="arrow" /></a>
        </div>
      </div>
    </article>
  )
}
