interface QuantityProps {
  value: number
  maximum: number
  disabled: boolean
  onChange: (quantity: number) => void
}

/** A stale line can exceed today's stock. Reduce it directly to a valid amount. */
export function Quantity({ value, maximum, disabled, onChange }: QuantityProps) {
  return (
    <div className="quantity" role="group" aria-label="Quantity">
      <button type="button" aria-label="Decrease quantity" disabled={disabled || value <= 1 || maximum < 1}
        onClick={() => onChange(Math.min(maximum, value - 1))}>−</button>
      <output>{value}</output>
      <button type="button" aria-label="Increase quantity" disabled={disabled || value >= maximum}
        onClick={() => onChange(value + 1)}>+</button>
    </div>
  )
}
