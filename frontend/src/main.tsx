import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { AuthProvider } from './AuthContext'
import { CartProvider } from './CartContext'
import { MyWinsPage } from './pages/MyWinsPage'
import { CartPage } from './pages/CartPage'
import { AuthPage } from './pages/AuthPage'
import { HomePage } from './pages/HomePage'
import { ProductDetailsPage, RouteError } from './pages/ProductDetailsPage'
import './styles/global.css'
import './styles/product-details.css'
import './styles/auth.css'
import './styles/cart.css'
import './styles/auctions.css'

// Native links give these routes normal browser history and new-tab support.
// Vite serves index.html for direct visits, including a refresh on a product.
function App() {
  const path = location.pathname
  if (path === '/') return <HomePage />
  if (path === '/my-wins') return <MyWinsPage />
  if (path === '/cart') return <CartPage />
  if (path === '/login' || path === '/register') return <AuthPage registering={path === '/register'} />

  const match = /^\/products\/([^/]*)\/?$/.exec(path)
  if (!match && path !== '/products') return <RouteError title="Page not found" />
  const value = match?.[1] ?? ''
  if (!/^[1-9]\d*$/.test(value) || !Number.isSafeInteger(Number(value))) {
    return <RouteError title="Invalid product ID" />
  }
  return <ProductDetailsPage id={Number(value)} />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthProvider>
      <CartProvider><App /></CartProvider>
    </AuthProvider>
  </StrictMode>,
)
