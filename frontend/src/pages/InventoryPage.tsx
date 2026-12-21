import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useAuth } from '../AuthContext'
import { deleteProduct, inventory, reschedule, saveProduct, type Inventory, type Listing } from '../api/inventory'
import { useRequest } from '../api/useRequest'
import { useAuctionRefresh } from '../hooks/useAuctionRefresh'
import { Header } from '../components/Header'
import { ProductImage } from '../components/ProductMedia'
import { auctionLabels, dateTime, listingLabels, price } from '../productDisplay'

type Edit = { item?: Listing; stock?: boolean }
type Action = { item: Listing; kind: 'delete' | 'reschedule' }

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
  const [action, setAction] = useState<Action | null>(null)
  const watching = state.status === 'success' && state.data.products.some(p =>
    p.auction_status && ['ACTIVE', 'SCHEDULED', 'AWAITING_PAYMENT'].includes(p.auction_status))
  useAuctionRefresh(retry, edit || action || state.status !== 'success' ? null : watching ? 2000 : 15000)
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
  return <>
    {action && <ProductAction action={action} close={message => {
      setAction(null)
      if (message) open(null, message)
      else retry()
    }} />}
    {edit ? <Editor data={data} edit={edit} close={message => open(null, message)}
      onReschedule={item => setAction({ kind: 'reschedule', item })} /> : <>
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
            {p.auction_status && ' · ' + (p.transition_pending ? 'Updating status…' : auctionLabels[p.auction_status])}</p>
          {p.terms && <p>{dateTime.formatRange(new Date(p.terms.start_time), new Date(p.terms.end_time))}</p>}
        </div>
        <div><strong>{p.available} available</strong><p>{p.sold} sold · {p.total} total</p></div>
        <div className="inv-actions">
          {data.can_stock && p.listing_type === 'FIXED_PRICE' &&
            <button onClick={() => open({ item: p, stock: true })}>Add stock</button>}
          {data.can_edit && <button onClick={() => open({ item: p })}>Edit</button>}
          {p.can_reschedule && <button onClick={() => setAction({ item: p, kind: 'reschedule' })}>Reschedule</button>}
          {data.can_delete && <button className="inv-danger" disabled={p.sold > 0 || p.auction_status === 'AWAITING_PAYMENT' || p.auction_status === 'SOLD'}
            onClick={() => setAction({ item: p, kind: 'delete' })}>Delete</button>}
        </div>
      </article>)}
      {!rows.length && <p>No products found.</p>}
    </section>
    </>}
  </>
}

function ProductAction({ action, close }: { action: Action; close: (message?: string) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { item, kind } = action
  const removing = kind === 'delete'
  const upcoming = item.auction_status === 'SCHEDULED'
  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      if (removing) await deleteProduct(item.id)
      else await reschedule(item, new FormData(event.currentTarget))
      close(removing ? 'Product deleted.' : 'Auction scheduled.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to update inventory.')
      setBusy(false)
    }
  }
  return <dialog ref={dialog} aria-labelledby="action-title" onCancel={e => {
    e.preventDefault()
    if (!busy) close()
  }}>
    <form className="inv-box" onSubmit={submit}>
      <h2 id="action-title">{removing ? 'Delete product?' : 'Reschedule auction'}</h2>
      <strong>{item.name}</strong>
      {removing ? <p>This permanently removes this listing, its units, unbid rounds and cart entries.
        Products with bids or orders are protected.</p> : <>
        <p>Choose a future start and a later end in India Standard Time (UTC+05:30). Prices stay the same.</p>
        <TimeFields terms={upcoming ? item.terms : null} />
      </>}
      {error && <p role="alert">{error}</p>}
      <div className="inv-actions">
        <button type="button" disabled={busy} onClick={() => close()}>Cancel</button>
        <button className={removing ? 'inv-danger' : 'inv-primary'} disabled={busy}>
          {busy ? 'Saving…' : removing ? 'Delete product' : 'Save schedule'}
        </button>
      </div>
    </form>
  </dialog>
}

function TimeFields({ terms }: { terms?: Listing['terms'] }) {
  return <>{['start_time', 'end_time'].map((key, i) => <label key={key}>{i ? 'End' : 'Start'} time (IST)
    <input name={key} type="datetime-local" step="1" required defaultValue={terms?.[key]?.slice(0, 19)} />
  </label>)}</>
}

const prices = { starting_price: 'Starting price', reserve_price: 'Reserve price', minimum_increment: 'Minimum increment' }

function Editor({ data, edit, close, onReschedule }: {
  data: Inventory; edit: Edit; close: (message?: string) => void; onReschedule: (item: Listing) => void
}) {
  const { item, stock } = edit
  const [kind, setKind] = useState<Listing['listing_type']>(item?.listing_type ?? 'FIXED_PRICE')
  const [photo, setPhoto] = useState<File>()
  const [preview, setPreview] = useState(item?.image)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [schedule, setSchedule] = useState(false)
  const [dirty, setDirty] = useState(false)
  const configure = item ? item.can_configure : data.can_schedule
  const auction = kind !== 'FIXED_PRICE'
  const optional = item && item.listing_type !== 'FIXED_PRICE' &&
    (!item.auction_status || item.auction_status === 'UNSOLD' || item.auction_status === 'CANCELLED')
  const locked = item?.locked || (auction && (!configure || item?.auction_status === 'SOLD'))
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

  return <form onSubmit={submit} onChange={() => setDirty(true)}>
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
          <label>Listing type<select name="listing_type" value={kind} disabled={(!!item?.auction_status && !optional) || !configure}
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
          {auction && locked && <p>Auction prices are locked.</p>}
          {auction && item?.can_reschedule && <>
            <button type="button" disabled={busy || dirty} onClick={() => onReschedule(item)}>Reschedule</button>
            {dirty && <p>Save your changes before rescheduling.</p>}
          </>}
          {auction && optional && configure && item.sold === 0 &&
            <label><input type="checkbox" checked={schedule} onChange={e => setSchedule(e.target.checked)} /> Schedule a new round</label>}
          {auction && configure && (!optional || schedule) && <>
            <h2>Auction terms</h2>
            {Object.entries(prices).map(([key, label]) => <label key={key}>{label} (₹)
              <input name={key} type="number" min="0.01" step="0.01" required disabled={locked} defaultValue={terms?.[key]} />
            </label>)}
            {terms && !optional
              ? <p>{dateTime.formatRange(new Date(terms.start_time), new Date(terms.end_time))}</p>
              : !locked && <TimeFields />}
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
