import type { ProductDetails, SpecificationValue } from '../types/catalogue'

function label(key: string) {
  // Keep unit suffixes readable without assuming which instrument owns a field.
  const words = key.replace(/[_-]+/g, ' ').trim()
    .replace(/\b(usb|midi|lcd|led)\b/gi, part => part.toUpperCase())
    .replace(/ (mm|cm|kg|watts)$/, ' ($1)')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** Preserve grouping for nested dimensions, lists of accessories and other JSON values. */
function Value({ value }: { value: SpecificationValue }) {
  if (value === null || value === '') return <>Not specified</>
  if (typeof value === 'boolean') return <>{value ? 'Yes' : 'No'}</>
  if (Array.isArray(value)) {
    if (!value.length) return <>Not specified</>
    return (
      <ul>
        {value.map((entry, index) => <li key={index}><Value value={entry} /></li>)}
      </ul>
    )
  }
  if (typeof value === 'object') {
    return Object.keys(value).length ? <Fields fields={value} /> : <>Not specified</>
  }
  return <>{value}</>
}

function Fields({ fields }: { fields: Record<string, SpecificationValue> }) {
  // The API only exposes public terms. Also omit private-looking metadata
  // if it was accidentally copied into an otherwise public specification.
  const entries = Object.entries(fields).filter(([key]) =>
    !/^(reserve_?price|bidder|winner|admin|permission|private)/i.test(key.replace(/[ -]/g, '_')))
  if (!entries.length) return <>Not specified</>
  return (
    <dl>
      {entries.map(([key, value]) => (
        <div key={key}>
          <dt>{label(key)}</dt>
          <dd><Value value={value} /></dd>
        </div>
      ))}
    </dl>
  )
}

export function Specifications({ fields }: { fields: ProductDetails['specifications'] }) {
  return (
    <section className="specs" aria-labelledby="spec-heading">
      <h2 id="spec-heading">Specifications</h2>
      {fields && Object.keys(fields).length
        ? <Fields fields={fields} />
        : <p>No specifications available.</p>}
    </section>
  )
}
