import { useEffect } from 'react'
import type { CartItem } from '../api/cart'
import { useAuth } from '../AuthContext'
import { useCart } from '../CartContext'
import { CategoryNav } from '../components/CategoryNav'
import { Header } from '../components/Header'
import { ProductImage } from '../components/ProductMedia'
import { Quantity } from '../components/Quantity'
import { listingLabels, price } from '../productDisplay'

/** Physical stock and permission to purchase the requested quantity are separate. */
function availability(item: CartItem) {
  if (item.can_purchase) return `${item.available_quantity} available`
  switch (item.unavailability_reason) {
    case 'auction_only': return 'This listing now accepts bids only.'
    case 'buy_now_unavailable': return 'Buy Now is unavailable. The auction may have ended.'
    case 'buy_now_quantity': return 'Buy Now is limited to one instrument.'
    case 'insufficient_stock':
      return item.is_available ? `Only ${item.available_quantity} available. Reduce the quantity.` : 'Sold out.'
    default: return 'This item is no longer available.'
  }
}

function CartLine({ item }: { item: CartItem }) {
  const { busy, update, remove } = useCart()
  const { product } = item
  const link = `/products/${product.id}`
  const fixed = product.listing_type === 'FIXED_PRICE'
  const adjustable = item.can_purchase || item.unavailability_reason === 'insufficient_stock'
  return (
    <article className="cart-line">
      <a href={link} className="cart-image" aria-label={product.name}>
        <ProductImage product={product} lazy />
      </a>
      <div className="cart-info">
        <h2><a href={link}>{product.name}</a></h2>
        <p>{listingLabels[product.listing_type]} · {price(item.unit_price)}{item.unit_price && ' each'}</p>
        <p className={item.can_purchase ? 'cart-stock' : 'unavailable'}>{availability(item)}</p>
        <div className="cart-edit">
          {fixed
            ? <Quantity value={item.quantity} maximum={item.available_quantity}
                disabled={busy || !adjustable} onChange={quantity => update(item.id, quantity)} />
            : <span>Quantity {item.quantity}</span>}
          <button className="remove-item" disabled={busy} onClick={() => remove(item.id)}>Remove</button>
        </div>
      </div>
      <div className="line-total">Subtotal<strong>{price(item.subtotal)}</strong></div>
    </article>
  )
}

function CartContents() {
  const { status, user } = useAuth()
  const { cart, error, busy, refresh, clear } = useCart()

  useEffect(() => {
    if (status === 'anonymous') location.replace('/login')
  }, [status])

  if (status === 'error') return <p>Check your session to open your cart.</p>
  if (user?.role === 'admin') return <p>Shopping requires a customer account.</p>
  if (!user || (!cart && !error)) return <p role="status">Loading your cart…</p>

  function confirmClear() {
    if (window.confirm('Remove all items from your shopping cart?')) clear()
  }

  return (
    <>
      {error && <p className="cart-error" role="alert">
        {error} <button disabled={busy} onClick={refresh}>Retry</button>
      </p>}
      {cart && (cart.items.length === 0 ? (
        <div className="cart-empty">
          <h2>Your shopping cart is empty.</h2>
          <a className="continue-shopping" href="/">Continue Shopping</a>
        </div>
      ) : (
        <div className="cart-layout" aria-busy={busy}>
          <section aria-label="Cart items" className="cart-lines">
            {cart.items.map(item => <CartLine key={item.id} item={item} />)}
          </section>
          <aside className="cart-summary" aria-label="Order summary">
            <h2>Order summary</h2>
            {/* The API supplies a single total, including priced unavailable lines. */}
            <dl aria-live="polite">
              <div><dt>Total quantity</dt><dd>{cart.total_quantity}</dd></div>
              <div><dt>Subtotal</dt><dd>{price(cart.total_amount)}</dd></div>
              <div><dt>Total payable</dt><dd>{price(cart.total_amount)}</dd></div>
            </dl>
            {!cart.can_checkout && <p className="unavailable">
              Your totals include unavailable items. Update or remove them before checkout.
            </p>}
            <button className="checkout" disabled={busy || !cart.can_checkout}
              onClick={() => location.assign('/checkout')}>Proceed to Checkout</button>
            <a className="continue-shopping" href="/">Continue Shopping</a>
            <button className="clear-cart" disabled={busy} onClick={confirmClear}>Clear Cart</button>
            {busy && <p role="status">Updating cart…</p>}
          </aside>
        </div>
      ))}
    </>
  )
}

/** Keep the existing catalogue search and category navigation available while shopping. */
export function CartPage() {
  return (
    <>
      <Header search="" onSearch={search => location.assign('/?' + new URLSearchParams({ search }))} />
      <CategoryNav selected={null} onSelect={id => location.assign(id ? '/?category=' + id : '/')} />
      <main className="container cart-page">
        <h1>Shopping cart</h1>
        <CartContents />
      </main>
    </>
  )
}
