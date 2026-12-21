import { useEffect, useState, type FormEvent } from 'react'
import { useAuth } from '../AuthContext'
import { inventory, saveProduct, type Inventory, type Listing } from '../api/inventory'
import { useRequest } from '../api/useRequest'
import { Header } from '../components/Header'
import { ProductImage } from '../components/ProductMedia'
import { auctionLabels, listingLabels, price } from '../productDisplay'

type Edit = { item?: Listing; stock?: boolean }

export function InventoryPage() {
  const { user, status } = useAuth()
  return <>
    <Header search="" onSearch={value => location.assign('/?search=' + encodeURIComponent(value))} />
    <main className="container inventory">
      {status === 'loading' ? <p>Checking access…</p> : user?.role === 'admin'
        ? <Dashboard /> : <p>Staff access required. <a href="/login">Sign in</a></p>}
    </main>
  </>
}

function Dashboard() {
  const { state, retry } = useRequest(inventory)
  const [edit, setEdit] = useState<Edit | null>(null)
  const [query, setQuery] = useState('')
  const [notice, setNotice] = useState('')
  if (state.status === 'loading') return <p>Loading inventory…</p>
  if (state.status === 'error') return state.httpStatus === 403
    ? <p>You need permission to view products.</p>
    : <button onClick={retry}>Could not load inventory. Retry</button>
  const data = state.data
  const rows = data.products.filter(p => p.name.toLowerCase().includes(query.trim().toLowerCase()))
  function open(next: Edit | null, message = '') {
    setNotice(message)
    setEdit(next)
    if (message) retry()
    window.scrollTo(0, 0)
  }
  if (edit) return <Editor data={data} edit={edit} close={message => open(null, message)} />
  return <>
    <div className="inv-heading">
      <div><small>Store administration</small><h1>Products</h1></div>
      {data.can_create && <button className="inv-primary" onClick={() => open({})}>+ Add product</button>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {state.refreshFailed && <button onClick={retry}>Inventory may be outdated. Refresh</button>}
    <section className="inv-list" aria-label="Product inventory">
      <div className="inv-tools">
        <strong>{rows.length} of {data.products.length} listings</strong>
        <input type="search" placeholder="Find a product" aria-label="Find a product" value={query}
          onChange={e => setQuery(e.target.value)} />
      </div>
      {rows.map(p => <article className="inv-row" key={p.id}>
        <a href={'/products/' + p.id}><ProductImage product={p} lazy /></a>
        <div><a href={'/products/' + p.id}>{p.name}</a>
          <p>{listingLabels[p.listing_type]}{p.price && ' · ' + price(p.price)}
            {p.auction_status && ' · ' + auctionLabels[p.auction_status]}</p></div>
        <div><strong>{p.available} available</strong><p>{p.sold} sold · {p.total} total</p></div>
        <div className="inv-actions">
          {data.can_stock && p.listing_type === 'FIXED_PRICE' &&
            <button onClick={() => open({ item: p, stock: true })}>Add stock</button>}
          {data.can_edit && <button onClick={() => open({ item: p })}>Edit</button>}
        </div>
      </article>)}
      {!rows.length && <p>No products found.</p>}
    </section>
  </>
}

const prices = { starting_price: 'Starting price', reserve_price: 'Reserve price', minimum_increment: 'Minimum increment' }

function Editor({ data, edit, close }: { data: Inventory; edit: Edit; close: (message?: string) => void }) {
  const { item, stock } = edit
  const [kind, setKind] = useState<Listing['listing_type']>(item?.listing_type ?? 'FIXED_PRICE')
  const [photo, setPhoto] = useState<File>()
  const [preview, setPreview] = useState(item?.image)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [schedule, setSchedule] = useState(false)
  const configure = item ? item.can_configure : data.can_schedule
  const auction = kind !== 'FIXED_PRICE'
  const optional = item && item.listing_type !== 'FIXED_PRICE' && !item.auction_status
  const locked = item?.locked || (auction && !configure)
  const terms = item?.terms
  const title = stock ? 'Add stock' : item ? 'Edit product' : 'Add product'

  useEffect(() => {
    if (!photo) return setPreview(item?.image)
    const url = URL.createObjectURL(photo)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [photo, item])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const body = new FormData(event.currentTarget)
    if (!photo) body.delete('image')
    setBusy(true)
    setError('')
    try {
      if (!stock) collectSpecs(body)
      await saveProduct(body, item?.id, stock)
      close(stock ? 'Stock added.' : item ? 'Product updated.' : 'Product created.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save changes.')
    } finally { setBusy(false) }
  }

  return <form onSubmit={submit}>
    <div className="inv-heading"><div><small>Product inventory</small><h1>{title}</h1></div>
      <button disabled={busy} type="button" onClick={() => close()}>Cancel</button>
    </div>
    {stock && item ? <section className="inv-box">
      <h2>{item.name}</h2><p>{item.available} available · {item.total} total</p>
      <label>Units to add<input name="quantity" type="number" min="1" max={data.stock_limit} defaultValue="1" required /></label>
    </section> : <div className="inv-layout">
      <div className="inv-stack">
        <section className="inv-box">
          <h2>Product information</h2>
          <label>Product name<input name="name" defaultValue={item?.name} required maxLength={200} /></label>
          <label>Category<select name="category" defaultValue={item?.category ?? ''} required>
            <option value="" disabled>Select a category</option>
            {data.categories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select></label>
          <label>Description<textarea name="description" rows={5} defaultValue={item?.description} required /></label>
        </section>
        <SpecificationFields initial={item?.specifications ?? {}} />
      </div>
      <div className="inv-stack">
        <section className="inv-box">
          <h2>Product image</h2>
          {preview && <img className="inv-preview" src={preview} alt="Product preview" />}
          <label>{item ? 'Replace image (optional)' : 'Upload image'}
            <input type="file" name="image" accept="image/*" required={!item}
              onChange={e => setPhoto(e.target.files?.[0])} /></label>
        </section>
        <section className="inv-box">
          <h2>Pricing & inventory</h2>
          <label>Listing type<select name="listing_type" value={kind} disabled={!!item?.auction_status || !configure}
            onChange={e => setKind(e.target.value as typeof kind)}>
            {Object.entries(listingLabels).map(([key, label]) =>
              <option key={key} value={key} disabled={key !== 'FIXED_PRICE' && !!item && (item.total !== 1 || item.sold > 0)}>{label}</option>)}
          </select></label>
          {!item && !configure && <input type="hidden" name="listing_type" value="FIXED_PRICE" />}
          {kind !== 'AUCTION' && <label>{auction ? 'Buy Now price' : 'Price'} (₹)
            <input type="number" min="0.01" step="0.01" name="price" defaultValue={item?.price ?? ''} required disabled={locked} /></label>}
          {!item && <label>Initial quantity<input key={kind} type="number" name="initial_quantity"
            min="1" max={auction ? 1 : data.stock_limit} defaultValue={1} readOnly={auction} required /></label>}
          {item && <p>{item.available} available · {item.total} total</p>}
          {auction && locked && <p>Auction settings are locked.</p>}
          {auction && optional && configure && item.sold === 0 &&
            <label><input type="checkbox" checked={schedule} onChange={e => setSchedule(e.target.checked)} /> Schedule a new round</label>}
          {auction && configure && (!optional || schedule) && <>
            <h2>Auction terms</h2>
            {Object.entries(prices).map(([key, label]) => <label key={key}>{label} (₹)
              <input name={key} type="number" min="0.01" step="0.01" required disabled={locked} defaultValue={terms?.[key]} />
            </label>)}
            {['start_time', 'end_time'].map((key, i) => <label key={key}>{i ? 'End' : 'Start'} time (UTC)
              <input name={key} type="datetime-local" step="1" required disabled={locked}
                defaultValue={terms?.[key]?.slice(0, 19).replace(' ', 'T')} />
            </label>)}
          </>}
        </section>
      </div>
    </div>}
    {error && <p role="alert">{error}</p>}
    <div className="inv-submit"><button className="inv-primary" disabled={busy}>
      {busy ? 'Saving…' : stock ? 'Add stock' : item ? 'Save changes' : 'Create product'}
    </button></div>
  </form>
}

function SpecificationFields({ initial }: { initial: Record<string, unknown> }) {
  const [rows, setRows] = useState(() => Object.entries(initial).map(([name, value], id) => ({
    id, name, value: typeof value === 'string' ? value : JSON.stringify(value), json: typeof value !== 'string',
  })))
  return <section className="inv-box">
    <h2>Specifications</h2>
    <p>Use text for labels or JSON for numbers, lists and grouped properties.</p>
    {rows.map(row => <div className="inv-spec" key={row.id}>
      <input name="specKey" aria-label="Specification name" placeholder="e.g. Material" defaultValue={row.name} required />
      <input name="specValue" aria-label="Specification value" placeholder="e.g. Maple" defaultValue={row.value} />
      <select name="specFormat" aria-label="Value format" defaultValue={row.json ? 'json' : 'text'}>
        <option value="text">Text</option><option value="json">JSON</option>
      </select>
      <button type="button" aria-label="Remove specification" onClick={() => setRows(rows.filter(r => r.id !== row.id))}>×</button>
    </div>)}
    <button type="button" onClick={() => setRows([...rows, {
      id: (rows.at(-1)?.id ?? -1) + 1, name: '', value: '', json: false,
    }])}>+ Add specification</button>
  </section>
}

// Keep typed values such as dimensions, booleans and lists intact when editing.
function collectSpecs(body: FormData) {
  const values = body.getAll('specValue')
  const formats = body.getAll('specFormat')
  const specs = new Map<string, unknown>()
  body.getAll('specKey').forEach((key, i) => {
    const name = String(key).trim()
    if (!name || specs.has(name)) throw Error('Give each specification a unique name.')
    try {
      specs.set(name, formats[i] === 'json' ? JSON.parse(String(values[i])) : values[i])
    } catch { throw Error('Invalid JSON for ' + name + '. Check the value or select Text.') }
  })
  for (const field of ['specKey', 'specValue', 'specFormat']) body.delete(field)
  body.set('specifications', JSON.stringify(Object.fromEntries(specs)))
}
