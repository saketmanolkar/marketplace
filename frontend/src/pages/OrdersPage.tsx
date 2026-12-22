import { useCallback, useEffect, type ReactNode } from 'react'
import { getOrder, getOrders, type Order, type OrderItem } from '../api/orders'
import { useRequest } from '../api/useRequest'
import { useAuth } from '../AuthContext'
import { CategoryNav } from '../components/CategoryNav'
import { Header } from '../components/Header'
import { PurchaseLine } from '../components/PurchaseLine'
import { dateTime, price } from '../productDisplay'
import type { Money } from '../types/catalogue'

const purchaseLabels = { FIXED_PRICE: 'Fixed Price', BUY_NOW: 'Buy Now', AUCTION_WIN: 'Auction Win' }
const orderLabels = { PENDING: 'Pending', CONFIRMED: 'Confirmed', CANCELLED: 'Cancelled' }
const paymentLabels = { PENDING: 'Pending', PAID: 'Paid', FAILED: 'Failed' }

/** Delay private requests until session restoration. Django scopes orders to their owner. */
export function PurchasePage({ children }: { children: ReactNode }) {
  const { user, status } = useAuth()
  useEffect(() => {
    if (status === 'anonymous') location.replace('/login')
  }, [status])

  return (
    <>
      <Header search="" onSearch={search => location.assign('/?' + new URLSearchParams({ search }))} />
      <CategoryNav selected={null} onSelect={id => location.assign(id ? '/?category=' + id : '/')} />
      <main className="container purchase-page" key={user?.id}>
        {user?.role === 'buyer' ? children : (
          <p role="status">{status === 'loading' ? 'Checking session…' : 'A customer account is required.'}</p>
        )}
      </main>
    </>
  )
}

function OrderStatus({ order }: { order: Order }) {
  return (
    <div className="order-status">
      <span>Order status <strong>{orderLabels[order.status]}</strong></span>
      <span>Payment status <strong className={order.payment_status.toLowerCase()}>
        {paymentLabels[order.payment_status]}
      </strong></span>
    </div>
  )
}

export function OrdersPage() {
  const page = Number(new URLSearchParams(location.search).get('page')) || 1
  const load = useCallback((signal: AbortSignal) => getOrders(page, signal), [page])
  const { state, retry } = useRequest(load)
  const data = state.status === 'success' ? state.data : null

  return (
    <>
      <h1>My Orders</h1>
      {state.status === 'loading' && <p role="status">Loading orders…</p>}
      {state.status === 'error' && <p role="alert" className="cart-error">
        Couldn’t load orders. <button onClick={retry}>Retry</button> {page !== 1 && <a href="/orders">First page</a>}
      </p>}
      {data && (data.count === 0 ? (
        <div className="cart-empty">
          <h2>You haven’t placed any orders yet.</h2>
          <a className="continue-shopping" href="/">Continue Shopping</a>
        </div>
      ) : (
        <>
          <div className="order-list">
            {data.results.map(order => (
              <article className="order-row" key={order.id}>
                <div>
                  <h2>Order #{order.id}</h2>
                  <time dateTime={order.created_at}>{dateTime.format(new Date(order.created_at))}</time>
                  <p>{order.item_count} {order.item_count === 1 ? 'item' : 'items'} · {order.purchase_types.map(type => purchaseLabels[type]).join(', ')}</p>
                </div>
                <OrderStatus order={order} />
                <div className="order-amount">Order total<strong>{price(order.total_amount)}</strong></div>
                <a className="order-link" href={`/orders/${order.id}`}>View Order</a>
              </article>
            ))}
          </div>
          {(data.next || data.previous) && <nav className="pagination" aria-label="Order pages">
            {data.previous && <a className="order-link" href={`/orders?page=${page - 1}`}>Previous</a>}
            <span>Page {page}</span>
            {data.next && <a className="order-link" href={`/orders?page=${page + 1}`}>Next</a>}
          </nav>}
        </>
      ))}
    </>
  )
}

/** One API row represents one physical unit. Keep different sale terms separate. */
function purchaseLines(items: OrderItem[]) {
  const groups = new Map<string, { item: OrderItem; quantity: number }>()
  for (const item of items) {
    const key = [item.product.id, item.purchase_type, item.purchase_price, item.auction_id].join('/')
    const group = groups.get(key)
    if (group) group.quantity++
    else groups.set(key, { item, quantity: 1 })
  }
  return Array.from(groups.values())
}

/** Sum historical two-place prices in integer paise. The order total always comes from Django. */
function lineSubtotal(unitPrice: Money, quantity: number): Money {
  const paise = BigInt(unitPrice.replace('.', '')) * BigInt(quantity)
  const digits = paise.toString().padStart(3, '0')
  return `${digits.slice(0, -2)}.${digits.slice(-2)}` as Money
}

/** Both routes fetch the saved order, so refreshing a confirmation cannot repeat payment. */
export function OrderDetailsPage({ id, confirmation }: { id: number; confirmation: boolean }) {
  const load = useCallback((signal: AbortSignal) => getOrder(id, signal), [id])
  const { state, retry } = useRequest(load)
  if (state.status === 'loading') return <p role="status">Loading order…</p>
  if (state.status === 'error') return <p className="cart-error" role="alert">
    Couldn’t load this order. <button onClick={retry}>Retry</button>
  </p>
  const order = state.data
  if (!order) return <><h1>Order not found</h1><a href="/orders">Back to My Orders</a></>

  const paid = order.status === 'CONFIRMED' && order.payment_status === 'PAID'
  return (
    <>
      {confirmation && (paid
        ? <p className="payment-success" role="status">Payment successful. Your order is confirmed.</p>
        : <p className="cart-error" role="alert">Payment has not been confirmed for this order.</p>)}
      <h1>Order #{order.id}</h1>
      <time className="order-date" dateTime={order.created_at}>{dateTime.format(new Date(order.created_at))}</time>
      <div className="cart-layout">
        <section className="cart-lines" aria-label="Order items">
          {purchaseLines(order.items).map(({ item, quantity }) => (
            <PurchaseLine key={item.id} product={item.product} type={purchaseLabels[item.purchase_type]}
              unitPrice={item.purchase_price} quantity={quantity} subtotal={lineSubtotal(item.purchase_price, quantity)} />
          ))}
        </section>
        <aside className="cart-summary">
          <h2>Order summary</h2>
          <OrderStatus order={order} />
          <dl><div><dt>{paid ? 'Total paid' : 'Order total'}</dt><dd>{price(order.total_amount)}</dd></div></dl>
          {confirmation
            ? <a className="order-link" href={`/orders/${order.id}`}>View Order</a>
            : <a className="order-link" href="/orders">My Orders</a>}
          <a className="continue-shopping" href="/">Continue Shopping</a>
        </aside>
      </div>
    </>
  )
}
