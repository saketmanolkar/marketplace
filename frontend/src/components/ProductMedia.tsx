import { useState } from 'react'
import { listingLabels } from '../productDisplay'
import type { Product } from '../types/catalogue'
import { Icon } from './Icon'

/** Use the same fallback for missing uploads and broken URLs on both pages. */
export function ProductImage({ product, lazy }: { product: Pick<Product, 'image' | 'name'>; lazy?: boolean }) {
  const [failedImage, setFailedImage] = useState<string | null>(null)
  const { image, name } = product
  if (!image || image === failedImage) {
    return <div className="placeholder"><Icon name="image" /> Image unavailable</div>
  }
  return (
    <img src={image} alt={name} loading={lazy ? 'lazy' : 'eager'} onError={() => setFailedImage(image)} />
  )
}

export function ListingBadge({ type }: { type: Product['listing_type'] }) {
  return (
    <span className="badge">
      <Icon name={type === 'FIXED_PRICE' ? 'tag' : 'clock'} />{listingLabels[type]}
    </span>
  )
}
