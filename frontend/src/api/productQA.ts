import { sessionRequest } from './auth'

/** Django loads the product facts. Guests and customers both use the CSRF helper. */
export async function askProduct(productId: number, question: string, signal: AbortSignal): Promise<string> {
  const response = await sessionRequest(`/api/ai/products/${productId}/ask/`, 'POST', { question }, signal)
  if (!response.ok) throw new Error('Question request failed')
  const data = await response.json()
  if (typeof data?.answer !== 'string' || !data.answer.trim()) throw new Error('Invalid answer')
  return data.answer.trim()
}
