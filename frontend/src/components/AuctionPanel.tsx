import { useCallback, useState } from 'react'
import { useAuctionPolling } from '../hooks/useAuctionPolling'
import { auctionLabels, dateTime, price } from '../productDisplay'
import type { AuctionDetails, ProductDetails } from '../types/catalogue'
import { AuctionCountdown } from './AuctionCountdown'
import { BidForm } from './BidForm'
import { BidHistory } from './BidHistory'
import { CartControls } from './CartControls'

interface PanelProps {
  product: ProductDetails
  initial: AuctionDetails
}

/** The catalogue supplies the first paint. Only live server flags enable a transaction. */
export function AuctionPanel({ product, initial }: PanelProps) {
  const { auction: live, offset, failed, refresh } = useAuctionPolling(initial.id)
  const auction = live ?? initial
  const hybrid = product.listing_type === 'AUCTION_BUY_NOW'
  const bid = live ? live.current_bid : product.current_bid
  const scheduled = auction.status === 'SCHEDULED'
  const running = scheduled || auction.status === 'ACTIVE'
  const deadline = scheduled ? auction.start_time : auction.end_time
  const [elapsed, setElapsed] = useState<string>()
  const onElapsed = useCallback(() => {
    // Stop bidding immediately, then let the worker report the result. An
    // anti-sniping extension changes the deadline and starts a new countdown.
    setElapsed(deadline)
    refresh()
  }, [deadline, refresh])

  const waiting = running && (auction.is_expired || elapsed === deadline)
  const checking = !live || failed || waiting
  const canBid = !checking && auction.can_bid
  const canBuy = !checking && auction.can_buy_now
  const available = auction.status !== 'SOLD' && auction.status !== 'AWAITING_PAYMENT'
    && product.is_available

  return (
    <section className="auction-info" aria-label="Auction details">
      <div className="auction-status">
        <strong>{auction.is_expired ? 'Expired' : auctionLabels[auction.status]}</strong>
        {running && live && !waiting && (
          <AuctionCountdown deadline={deadline} offset={offset}
            label={scheduled ? 'Starts in' : 'Ends in'} onElapsed={onElapsed} />
        )}
        {waiting && <span role="status">
          {scheduled && !auction.is_expired ? 'Waiting for auction to start' : 'Waiting for final result'}
        </span>}
      </div>
      <div className="auction-prices">
        <div><span>Starting price</span><strong>{price(auction.starting_price)}</strong></div>
        <div>
          <span>Highest bid</span>
          {bid === null ? <p>No bids placed</p> : <strong className="highest-bid">{price(bid)}</strong>}
        </div>
        {hybrid && <div><span>Buy Now price</span><strong>{price(live ? live.buy_now_price : product.price)}</strong></div>}
      </div>
      <dl className="auction-terms">
        <div><dt>Minimum bid increment</dt><dd>{price(auction.minimum_increment)}</dd></div>
        {live && running && <div><dt>Minimum next bid</dt><dd>{price(live.minimum_next_bid)}</dd></div>}
        {live && <div><dt>Accepted bids</dt><dd>{live.bid_count}</dd></div>}
        <div><dt>Start time</dt><dd><time dateTime={auction.start_time}>
          {dateTime.format(new Date(auction.start_time))}
        </time></dd></div>
        <div><dt>End time</dt><dd><time dateTime={auction.end_time}>
          {dateTime.format(new Date(auction.end_time))}
        </time></dd></div>
        <div><dt>Inventory</dt><dd>{available ? 'In stock' : 'Unavailable'} · {available ? product.available_quantity : 0} available</dd></div>
        <div><dt>Bidding</dt><dd>{checking ? 'Checking status' : canBid ? 'Open' : 'Unavailable'}</dd></div>
        {hybrid && <div><dt>Buy Now</dt><dd>{checking ? 'Checking status' : canBuy ? 'Available' : 'Unavailable'}</dd></div>}
      </dl>
      {failed && <p role="alert" className="refresh-warning">
        Live auction updates interrupted. <button onClick={() => refresh()}>Retry</button>
      </p>}
      {live && <>
        <div className="purchase-area">
          <BidForm auction={live} disabled={!canBid} refresh={refresh} />
          {hybrid && <CartControls product={product} available={canBuy} />}
        </div>
        <BidHistory key={live.bid_count} id={live.id} />
      </>}
    </section>
  )
}
