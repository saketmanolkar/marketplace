import { useState } from 'react'
import { useAuth } from '../AuthContext'
import { useCart } from '../CartContext'
import type { ProductDetails } from '../types/catalogue'
import { Quantity } from './Quantity'

/** Buy Now uses the same cart as fixed-price purchases and always adds one unit. */
export function CartControls({ product, available }: { product: ProductDetails; available: boolean }) {
  const { user, status } = useAuth()
  const { cart, add, busy, error, refresh } = useCart()
  const [quantity, setQuantity] = useState(1)
  const [added, setAdded] = useState(false)
  const hybrid = product.listing_type === 'AUCTION_BUY_NOW'
  // POST increments any existing quantity. Stock is a UI limit only, since
  // the cart reserves nothing and Django revalidates every request.
  const existing = cart?.items.find(item => item.product.id === product.id)?.quantity ?? 0
  const remaining = (hybrid ? 1 : product.available_quantity) - existing
  const amount = Math.max(1, Math.min(quantity, remaining))
  const disabled = !available || busy || remaining < 1 || status === 'loading'
    || status === 'error' || user?.role === 'admin'

  async function addProduct() {
    if (!user) {
      location.assign('/login')
      return
    }
    setAdded(false)
    if (await add(product.id, amount)) {
      setAdded(true)
      setQuantity(1)
    }
  }

  return (
    <>
      <div className="cart-controls">
        {!hybrid && <Quantity value={amount} maximum={remaining} disabled={disabled}
          onChange={value => { setQuantity(value); setAdded(false) }} />}
        <button className="cart-add" disabled={disabled} onClick={addProduct}>
          {hybrid ? 'Buy Now' : 'Add to Cart'}
        </button>
      </div>
      {error && <p className="cart-error" role="alert">
        {error} <button disabled={busy} onClick={refresh}>Retry</button>
      </p>}
      {added && <p role="status">Added to cart. <a href="/cart">View cart</a></p>}
      {!available && !hybrid && <p>This product is unavailable for purchase.</p>}
      {available && !added && remaining < 1 && <p>All available stock is in <a href="/cart">your cart</a>.</p>}
      {available && hybrid && !added && remaining > 0 && <p>Buy Now adds one instrument to your cart.</p>}
      {user?.role === 'admin' && <p>Shopping requires a customer account.</p>}
    </>
  )
}
