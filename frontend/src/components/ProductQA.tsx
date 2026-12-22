import { useEffect, useRef, useState, type FormEvent } from 'react'
import { askProduct } from '../api/productQA'

/** Keep only the latest successful answer in this product's page state. */
export function ProductQA({ productId }: { productId: number }) {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<{ question: string; answer: string }>()
  const [thinking, setThinking] = useState(false)
  const [failed, setFailed] = useState(false)
  const pending = useRef<AbortController | null>(null)

  // The parent keys this component by product ID. Cancel work when leaving it.
  useEffect(() => () => pending.current?.abort(), [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = question.trim()
    if (!text || pending.current) return

    const controller = new AbortController()
    pending.current = controller
    setThinking(true)
    setFailed(false)
    try {
      // Bound the browser wait as well as the server timeout. Only a manual
      // submission can spend another request, including after a network error.
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(65000)])
      const answer = await askProduct(productId, text, signal)
      if (!controller.signal.aborted) setResult({ question: text, answer })
    } catch {
      if (!controller.signal.aborted) setFailed(true)
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setThinking(false)
    }
  }

  return (
    <section className="product-qa" aria-labelledby="qa-heading">
      <h2 id="qa-heading"><span aria-hidden="true">✦</span> Ask AI About This Product</h2>
      <p>Have a question about this instrument? Get answers based on its product information.</p>
      <form onSubmit={submit} aria-busy={thinking}>
        <label htmlFor="product-question">What would you like to know?</label>
        <textarea id="product-question" rows={3} maxLength={500} required
          placeholder="e.g. Is this instrument suitable for beginners?"
          value={question} disabled={thinking}
          onChange={event => { setQuestion(event.target.value); setFailed(false) }} />
        <div>
          <button type="submit" disabled={thinking || !question.trim()}>
            {thinking ? 'Thinking...' : 'Ask AI'}
          </button>
          <small>{question.length}/500</small>
        </div>
      </form>
      {failed && <p role="alert">The AI assistant is temporarily unavailable. Please try again later.</p>}
      <div aria-live="polite">
        {result && <div className="product-answer">
          <h3>AI Answer</h3>
          {/* Plain React text escapes model output. Keep the original question
              alongside the answer if a later question fails. */}
          <p className="answered-question">{result.question}</p>
          <p>{result.answer}</p>
          <small>AI answers are based on the available product description and specifications.</small>
        </div>}
      </div>
    </section>
  )
}
