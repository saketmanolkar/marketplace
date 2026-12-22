import type { Money, Product } from '../types/catalogue'
import { price } from '../productDisplay'
import { ProductImage } from './ProductMedia'

interface LineProps {
  product: Pick<Product, 'id' | 'name' | 'image'>
  type: string
  quantity: number
  unitPrice: Money | null
  subtotal: Money | null
  unavailable?: boolean
}

/** Share the cart layout while keeping checkout and historical prices separate. */
export function PurchaseLine({ product, type, quantity, unitPrice, subtotal, unavailable }: LineProps) {
  const link = `/products/${product.id}`
  return (
    <article className="cart-line purchase-line">
      <a href={link} className="cart-image" aria-label={product.name}>
        <ProductImage product={product} lazy />
      </a>
      <div className="cart-info">
        <h2><a href={link}>{product.name}</a></h2>
        <p>{type}</p>
        <p>Quantity {quantity} · {price(unitPrice)}{unitPrice && ' each'}</p>
        {unavailable && <p className="unavailable">Unavailable for this quantity</p>}
      </div>
      <div className="line-total">Subtotal<strong>{price(subtotal)}</strong></div>
    </article>
  )
}
