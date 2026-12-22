import type { Money } from './types/catalogue'

export const listingLabels = {
  FIXED_PRICE: 'Fixed Price',
  AUCTION: 'Auction',
  AUCTION_BUY_NOW: 'Auction + Buy Now',
}
export const auctionLabels = {
  SCHEDULED: 'Scheduled', ACTIVE: 'Active', AWAITING_PAYMENT: 'Awaiting payment',
  SOLD: 'Sold', UNSOLD: 'Unsold', CANCELLED: 'Cancelled',
}

// Format the decimal string directly, retaining both digits for fractional rupees.
const rupees = new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', trailingZeroDisplay: 'stripIfInteger',
})
export const dateTime = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit',
  timeZone: 'Asia/Kolkata', timeZoneName: 'short',
})

export function price(amount: Money | null) {
  return amount === null ? 'Price unavailable' : rupees.format(amount)
}
