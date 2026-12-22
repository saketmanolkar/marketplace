import { useEffect, useRef, useState } from 'react'
import { getCart } from '../api/cart'
import { checkout, CheckoutError } from '../api/orders'
import { useCart } from '../CartContext'
import { PurchaseLine } from '../components/PurchaseLine'
import { listingLabels, price } from '../productDisplay'

/** Review a live cart and submit one explicit mock payment per customer action. */
export function CheckoutPage() {
  const { cart, busy, error, refresh } = useCart()
  const [paying, setPaying] = useState(false)
  const [failure, setFailure] = useState<{ message: string; orderId?: number }>()
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  const eligible = cart && cart.items.length > 0 && cart.can_checkout && !busy && !error
  async function pay() {
    if (!cart || !eligible || pending.current) return
    const controller = new AbortController()
    const { signal } = controller
    pending.current = controller
    setPaying(true)
    setFailure(undefined)
    let submitted = false
    try {
      // Catalogue prices may change without changing the cart timestamp. Pause for
      // review if the displayed quote changed. Checkout still revalidates under lock.
      const latest = await getCart(signal)
      if (signal.aborted) return
      if (!latest.can_checkout || latest.updated_at !== cart.updated_at ||
        latest.items.some((item, index) => item.unit_price !== cart.items[index]?.unit_price)) {
        setFailure({ message: 'Your cart, prices or availability changed. Review the updated items before paying.' })
        await refresh()
        return
      }

      submitted = true
      const order = await checkout(cart.updated_at, signal)
      if (signal.aborted) return
      if (order.payment_status === 'PAID' && order.status === 'CONFIRMED') {
        await refresh()
        if (!signal.aborted) location.replace(`/orders/${order.id}/confirmation`)
        return
      }
      setFailure({ message: 'Payment was not confirmed.', orderId: order.id })
    } catch (reason) {
      if (signal.aborted) return
      if (reason instanceof CheckoutError && reason.status < 500) {
        setFailure({ message: reason.message, orderId: reason.orderId })
      } else {
        // Never replay a payment automatically after losing the response.
        setFailure({ message: submitted
          ? 'Couldn’t confirm payment. Check My Orders before trying again.'
          : 'Couldn’t check the latest prices. Please try again.' })
      }
      await refresh()
    } finally {
      pending.current = null
      if (!signal.aborted) setPaying(false)
    }
  }

  return (
    <>
      <h1>Checkout</h1>
      {failure && <p className="cart-error" role="alert">
        {failure.message} {failure.orderId && <a href={`/orders/${failure.orderId}`}>View Order</a>}
      </p>}
      {error && <p className="cart-error" role="alert">{error} <button onClick={refresh}>Retry</button></p>}
      {!cart && !error && <p role="status">Loading your cart…</p>}
      {cart && (cart.items.length === 0 ? (
        <div className="cart-empty">
          <h2>{paying ? 'Confirming payment…' : 'Your shopping cart is empty.'}</h2>
          <a className="continue-shopping" href="/">Continue Shopping</a>
        </div>
      ) : (
        <div className="cart-layout">
          <section className="cart-lines" aria-label="Review items">
            {cart.items.map(item => <PurchaseLine key={item.id} product={item.product}
              type={listingLabels[item.product.listing_type]} quantity={item.quantity}
              unitPrice={item.unit_price} subtotal={item.subtotal} unavailable={!item.can_purchase} />)}
          </section>
          <aside className="cart-summary" aria-label="Payment summary">
            <h2>Payment summary</h2>
            <dl>
              <div><dt>Items</dt><dd>{cart.total_quantity}</dd></div>
              <div><dt>Method</dt><dd>Mock Payment</dd></div>
              <div><dt>Total payable</dt><dd>{price(cart.total_amount)}</dd></div>
            </dl>
            {!cart.can_checkout && <p className="unavailable">Please update unavailable items in your cart.</p>}
            <button className="checkout" disabled={!eligible || paying} onClick={pay}>
              {paying ? 'Processing payment…' : 'Pay Now'}
            </button>
            <p>No real money will be charged.</p>
            <a className="continue-shopping" href="/cart">Return to Cart</a>
          </aside>
        </div>
      ))}
    </>
  )
}
