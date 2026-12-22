import type { Category, Filters, ProductDetails, ProductPage } from '../types/catalogue'

// Request one DRF page at a time. The same encoding also makes filtered views
// bookmarkable without maintaining separate query builders for the UI and API.
export function queryString(filters: Filters) {
  const params = new URLSearchParams()
  if (filters.search) params.set('search', filters.search)
  if (filters.category !== null) params.set('category', String(filters.category))
  params.set('sort', filters.sort)
  params.set('page', String(filters.page))
  return params.toString()
}

/** Preserve the HTTP status without passing a server response body to the UI. */
export class CatalogueError extends Error {
  constructor(readonly status: number) {
    super(`Catalogue request failed (${status})`)
  }
}

/** Keep transport errors out of the UI and let the caller cancel obsolete work. */
async function getJson<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, headers: { Accept: 'application/json' } })
  if (!response.ok) throw new CatalogueError(response.status)
  return response.json()
}

export function getCategories(signal: AbortSignal) {
  return getJson<Category[]>('/api/categories/', signal)
}

export function getProducts(filters: Filters, signal: AbortSignal) {
  return getJson<ProductPage>(`/api/products/?${queryString(filters)}`, signal)
}

export function getProductDetails(id: number, signal: AbortSignal) {
  return getJson<ProductDetails>(`/api/products/${id}/`, signal)
}
