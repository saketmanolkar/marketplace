import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useAuth } from './AuthContext'
import * as api from './api/cart'

interface CartState {
  cart: api.Cart | null
  busy: boolean
  error: string | null
}

interface CartActions extends CartState {
  refresh: () => Promise<boolean>
  add: (productId: number, quantity: number) => Promise<boolean>
  update: (itemId: number, quantity: number) => void
  remove: (itemId: number) => void
  clear: () => void
}

const CartContext = createContext<CartActions | null>(null)
const empty: CartState = { cart: null, busy: false, error: null }

export function useCart() {
  const context = useContext(CartContext)
  if (!context) throw new Error('CartProvider is missing')
  return context
}

/** One server summary drives both the header count and the cart page. */
export function CartProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const owner = user?.role === 'buyer' ? user.id : undefined
  const [state, setState] = useState<CartState & { owner?: number }>(empty)
  const active = useRef<AbortController | null>(null)

  const run = useCallback(async (operation: (signal: AbortSignal) => Promise<api.Cart>) => {
    // The ref locks immediately, even before React disables controls on the next render.
    if (!owner || active.current) return false
    const controller = new AbortController()
    active.current = controller
    setState(previous => ({
      owner, busy: true, error: null, cart: previous.owner === owner ? previous.cart : null,
    }))
    try {
      const cart = await operation(controller.signal)
      if (controller.signal.aborted) return false
      setState({ owner, cart, busy: false, error: null })
      return true
    } catch (error) {
      if (controller.signal.aborted) return false
      if (error instanceof api.CartError && error.status === 403) {
        setState(empty)
        location.replace('/login')
      } else {
        const message = error instanceof api.CartError ? error.message : 'Couldn’t reach your cart. Check your connection.'
        setState(previous => ({ ...previous, busy: false, error: message }))
      }
      return false
    } finally {
      if (active.current === controller) active.current = null
    }
  }, [owner])

  useEffect(() => {
    if (owner) void run(api.getCart)
    else setState(empty)
    return () => {
      active.current?.abort()
      active.current = null
    }
  }, [owner, run])

  // Hide a prior account's data immediately, before effect cleanup runs.
  const current = state.owner === owner ? state : { ...empty, busy: Boolean(owner) }
  return (
    <CartContext.Provider value={{
      ...current,
      refresh: () => run(api.getCart),
      add: (id, quantity) => run(signal => api.addToCart(id, quantity, signal)),
      update: (id, quantity) => run(signal => api.updateCartItem(id, quantity, signal)),
      remove: id => run(signal => api.removeCartItem(id, signal)),
      clear: () => run(api.clearCart),
    }}>
      {children}
    </CartContext.Provider>
  )
}
