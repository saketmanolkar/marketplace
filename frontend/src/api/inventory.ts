import type { Category, Product, Auction } from '../types/catalogue'
import { sessionRequest } from './auth'
import { CatalogueError } from './catalogue'

export interface Listing extends Pick<Product, 'id' | 'name' | 'image' | 'listing_type' | 'price'> {
  category: number
  description: string
  tags: string[]
  specifications: Record<string, unknown>
  total: number
  available: number
  sold: number
  auction_status: Auction['status'] | null
  auction_id: number | null
  can_reschedule: boolean
  transition_pending: boolean
  terms: Record<string, string> | null
  locked: boolean
  can_configure: boolean
}

export interface Inventory {
  products: Listing[]
  categories: Category[]
  can_create: boolean
  can_edit: boolean
  can_delete: boolean
  can_stock: boolean
  can_schedule: boolean
  stock_limit: number
}

const path = '/api/admin/products/'

export async function inventory(signal: AbortSignal): Promise<Inventory> {
  const response = await fetch(path, { signal, cache: 'no-store' })
  if (!response.ok) throw new CatalogueError(response.status)
  return response.json()
}

export async function saveProduct(body: FormData, id?: number, stock = false) {
  const url: `/api/${string}` = id ? `${path}${id}/${stock ? 'stock/' : ''}` : path
  const response = await sessionRequest(url, id && !stock ? 'PATCH' : 'POST', body)
  await checkResponse(response)
}

export async function deleteProduct(id: number) {
  await checkResponse(await sessionRequest(`${path}${id}/`, 'DELETE'))
}

export async function reschedule(item: Listing, body: FormData) {
  body.set('auction_id', String(item.auction_id))
  await checkResponse(await sessionRequest(`${path}${item.id}/reschedule/`, 'POST', body))
}

async function checkResponse(response: Response) {
  if (response.ok) return
  if (response.status === 403) throw Error('Check your permissions or sign in again.')
  if (response.status === 404) throw Error('This listing no longer exists. Reload the dashboard.')
  if (response.status === 400) {
    const data = await response.json()
    throw Error(Object.entries(data).map(([key, value]) =>
      (/^(__all__|detail|\d+)$/.test(key) ? '' : key.replaceAll('_', ' ') + ' · ') + String(value)
    ).join(' · '))
  }
  throw Error('Could not update inventory. Please try again.')
}

export interface ListingSuggestion {
  name: string | null
  description: string | null
  category: string | null
  specifications: Record<string, string>
  tags: string[]
}

/** Send only the seller's notes. The product itself still uses saveProduct. */
export async function generateListing(information: string): Promise<ListingSuggestion> {
  const response = await sessionRequest('/api/ai/generate-listing/', 'POST', {
    product_information: information,
  })
  if (response.ok) return response.json()
  if (response.status === 403) throw Error('Check your staff access or sign in again.')
  if (response.status === 429) throw Error('Generation limit reached. Please wait before trying again.')
  const data = await response.json().catch(() => null)
  throw Error(data?.product_information?.[0] ?? data?.detail ?? 'The listing assistant is unavailable.')
}
