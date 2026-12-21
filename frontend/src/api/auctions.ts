import { sessionRequest } from './auth'
import type { AuctionDetails, Money, Product } from '../types/catalogue'

export interface LiveAuction extends AuctionDetails {
  product_id: number
  listing_type: Product['listing_type']
  current_bid: Money | null
  minimum_next_bid: Money
  buy_now_price: Money | null
  bid_count: number
  viewer_result: 'WON' | 'LOST' | null
  server_time: string
}

interface AcceptedBid {
  id: number
  amount: Money
  created_at: string
}

export interface PublicBid extends AcceptedBid {
  bidder: string
}

export interface Win {
  id: number
  product_id: number
  product_name: string
  image: string | null
  winning_price: Money
  end_time: string
  status: 'AWAITING_PAYMENT' | 'SOLD'
  payment_required: boolean
  payment_completed: boolean
  order_id: number | null
}

interface Page<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export class AuctionError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

/** Show public DRF errors, keeping unexpected server responses out of the page. */
async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const message = body?.errors?.amount?.[0] ?? body?.detail
    throw new AuctionError(typeof message === 'string' ? message : 'Request failed. Please try again.', response.status)
  }
  return response.json()
}

async function get<T>(path: string, signal: AbortSignal) {
  return read<T>(await fetch('/api/auctions/' + path, { credentials: 'same-origin', signal, cache: 'no-store' }))
}

export function getAuction(id: number, signal: AbortSignal) {
  return get<LiveAuction>(`${id}/`, signal)
}

export function getBids(id: number, page: number, signal: AbortSignal) {
  return get<Page<PublicBid>>(`${id}/bids/?page=${page}`, signal)
}

export async function placeBid(id: number, amount: Money, signal: AbortSignal) {
  const response = await sessionRequest(`/api/auctions/${id}/bids/`, 'POST', { amount }, signal)
  return read<{ bid: AcceptedBid; auction: LiveAuction }>(response)
}

export function getWins(page: number, signal: AbortSignal) {
  return get<Page<Win>>(`my-wins/?page=${page}`, signal)
}

export async function payForWin(id: number, signal: AbortSignal) {
  // The session identifies the winner. Django derives the amount from the locked round.
  const response = await sessionRequest(`/api/auctions/${id}/pay/`, 'POST', {}, signal)
  return read<{ message: string; auction: { id: number; status: 'SOLD' } }>(response)
}
