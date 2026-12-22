import type { Money, Product } from '../types/catalogue'
import { sessionRequest } from './auth'

export interface CartItem {
  id: number
  product: Pick<Product, 'id' | 'name' | 'image' | 'listing_type'>
  quantity: number
  unit_price: Money | null
  subtotal: Money | null
  available_quantity: number
  is_available: boolean
  can_purchase: boolean
  unavailability_reason: string | null
}

export interface Cart {
  id: number
  items: CartItem[]
  total_quantity: number
  total_amount: Money
  can_checkout: boolean
  updated_at: string
}

export class CartError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

/** Only the API's public messages are suitable for display. */
async function checkResponse(response: Response) {
  if (response.ok) return
  const data = await response.json().catch(() => null)
  const message = data?.errors?.quantity?.[0] ?? data?.detail
  throw new CartError(typeof message === 'string' ? message : 'The cart is unavailable.', response.status)
}

export async function getCart(signal: AbortSignal): Promise<Cart> {
  const response = await fetch('/api/cart/', { credentials: 'same-origin', signal })
  await checkResponse(response)
  return response.json()
}

// Writes use Django's session cookie and masked CSRF token. POST and PATCH
// include a complete new summary. DELETE returns 204, so read it separately.
async function writeCart(path: `/api/cart/${string}`, method: 'POST' | 'PATCH' | 'DELETE',
  signal: AbortSignal, body?: unknown): Promise<Cart> {
  const response = await sessionRequest(path, method, body, signal)
  await checkResponse(response)
  return response.status === 204 ? getCart(signal) : response.json()
}

export function addToCart(productId: number, quantity: number, signal: AbortSignal) {
  return writeCart('/api/cart/items/', 'POST', signal, { product_id: productId, quantity })
}

export function updateCartItem(itemId: number, quantity: number, signal: AbortSignal) {
  return writeCart(`/api/cart/items/${itemId}/`, 'PATCH', signal, { quantity })
}

export function removeCartItem(itemId: number, signal: AbortSignal) {
  return writeCart(`/api/cart/items/${itemId}/`, 'DELETE', signal)
}

export function clearCart(signal: AbortSignal) {
  return writeCart('/api/cart/', 'DELETE', signal)
}
