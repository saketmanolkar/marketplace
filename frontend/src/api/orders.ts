import { sessionRequest } from './auth'
import type { Money, Product } from '../types/catalogue'

export type PurchaseType = 'FIXED_PRICE' | 'BUY_NOW' | 'AUCTION_WIN'

export interface Order {
  id: number
  status: 'PENDING' | 'CONFIRMED' | 'CANCELLED'
  payment_status: 'PENDING' | 'PAID' | 'FAILED'
  total_amount: Money
  created_at: string
  paid_at: string | null
}

interface OrderSummary extends Order {
  item_count: number
  purchase_types: PurchaseType[]
}

export interface OrderItem {
  id: number
  product: Pick<Product, 'id' | 'name' | 'image'>
  purchase_type: PurchaseType
  purchase_price: Money
  auction_id: number | null
}

export interface OrderDetail extends Order {
  items: OrderItem[]
}

interface OrderPage {
  count: number
  next: string | null
  previous: string | null
  results: OrderSummary[]
}

export class CheckoutError extends Error {
  constructor(message: string, readonly status: number, readonly orderId?: number) {
    super(message)
  }
}

/** Send the exact revision, preserving fractional seconds. Django owns prices and payment. */
export async function checkout(updatedAt: string, signal: AbortSignal): Promise<Order> {
  const response = await sessionRequest('/api/checkout/', 'POST', { expected_updated_at: updatedAt }, signal)
  const data = await response.json()
  if (!response.ok) {
    // A declined payment can have a real cancelled order attached to the error.
    throw new CheckoutError(data.detail || 'Couldn’t complete checkout.', response.status, data.order?.id)
  }
  return data.order
}

async function orderRequest(path: string, signal: AbortSignal) {
  const response = await fetch(path, { credentials: 'same-origin', cache: 'no-store', signal })
  if (response.status === 403 && !signal.aborted) location.replace('/login')
  return response
}

export async function getOrders(page: number, signal: AbortSignal): Promise<OrderPage> {
  const response = await orderRequest(`/api/orders/?page=${page}`, signal)
  if (!response.ok) throw new Error('Couldn’t load orders.')
  return response.json()
}

export async function getOrder(id: number, signal: AbortSignal): Promise<OrderDetail | null> {
  const response = await orderRequest(`/api/orders/${id}/`, signal)
  // The API intentionally treats a missing order and a foreign order alike.
  if (response.status === 404) return null
  if (!response.ok) throw new Error('Couldn’t load order.')
  return response.json()
}
