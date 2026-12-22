/** DRF sends decimal strings. Keep them intact through to Intl.NumberFormat. */
export type Money = `${number}`

export interface Category {
  id: number
  name: string
}

export interface Auction {
  id: number
  status: 'SCHEDULED' | 'ACTIVE' | 'AWAITING_PAYMENT' | 'SOLD' | 'UNSOLD' | 'CANCELLED'
  start_time: string
  end_time: string
  current_price: Money
  is_expired: boolean
  can_bid: boolean
  can_buy_now: boolean
}

export interface Product {
  id: number
  name: string
  category: Category
  image: string | null
  listing_type: 'FIXED_PRICE' | 'AUCTION' | 'AUCTION_BUY_NOW'
  price: Money | null
  current_bid: Money | null
  available_quantity: number
  is_available: boolean
  can_purchase: boolean
  auction: Auction | null
  created_at: string
}

// The grid summary omits public bidding terms and the product's full text.
export interface AuctionDetails extends Auction {
  starting_price: Money
  reserve_price: Money
  minimum_increment: Money
  reserve_met: boolean
}

export type SpecificationValue =
  | string | number | boolean | null
  | SpecificationValue[]
  | { [key: string]: SpecificationValue }

export interface ProductDetails extends Product {
  description: string
  tags?: string[]
  specifications: Record<string, SpecificationValue> | null
  updated_at: string
  auction: AuctionDetails | null
}

export interface ProductPage {
  count: number
  next: string | null
  previous: string | null
  results: Product[]
}

export const sortLabels = {
  newest: 'Newest',
  price: 'Price: Low to High',
  '-price': 'Price: High to Low',
  ending_soon: 'Ending Soon',
} as const

export interface Filters {
  search: string
  category: number | null
  sort: keyof typeof sortLabels
  page: number
}
