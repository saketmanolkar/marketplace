import { join } from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import type { LiveAuction } from '../src/api/auctions'
import type { Cart } from '../src/api/cart'
import type { AuctionDetails, ProductDetails } from '../src/types/catalogue'

// Only browser requests are intercepted. These scenarios never modify PostgreSQL.
const category = { id: 17, name: 'Studio instruments' }
const start = '2030-05-01T09:00:00Z'
const end = '2030-05-01T10:00:00Z'
const product: ProductDetails = {
  id: 42, name: 'Studio keyboard', category, image: null,
  price: '123456.50', listing_type: 'FIXED_PRICE', auction: null, current_bid: null,
  is_available: true, available_quantity: 4, can_purchase: true,
  description: 'A portable instrument.', tags: ['portable', 'studio'], created_at: start, updated_at: start,
  specifications: {
    number_of_keys: 61, touch_sensitive: true, built_in_battery: false, colour: null,
    dimensions_mm: { width: 920, depth: 280 }, weight_kg: 4.5, power_watts: 12,
    includes: ['Stand', 'Pedal', { adapters: ['USB', 'MIDI'] }], options: [], notes: {},
  },
}
const active: AuctionDetails = {
  id: 7, status: 'ACTIVE', start_time: start, end_time: end,
  can_bid: true, can_buy_now: false, is_expired: false, reserve_met: false,
  starting_price: '20000.00', reserve_price: '23456.00', current_price: '20000.00', minimum_increment: '125.50',
}
const auctionProduct: ProductDetails = {
  ...product, listing_type: 'AUCTION', price: null, auction: active, can_purchase: false,
  available_quantity: 1,
}
const api = '**/api/products/42/'
const auctionApi = '**/api/auctions/7/'
const bidderAlias = 'Bidder 7F3B8A91C2ED0654'

// Verify India Standard Time even when the browser uses another timezone.
test.use({ timezoneId: 'America/New_York' })

test.beforeEach(async ({ context }) => {
  await context.route('**/api/categories/', route => route.fulfill({ json: [category] }))
  await context.route('**/api/auth/csrf/', route => route.fulfill({
    headers: { 'X-Authenticated': '0' }, json: { csrf_token: 'test' },
  }))
})

async function signInBuyer(page: Page) {
  await page.route('**/api/auth/csrf/', route => route.fulfill({
    headers: { 'X-Authenticated': '1' }, json: { csrf_token: 'test' },
  }))
  await page.route('**/api/auth/me/', route => route.fulfill({
    json: { id: 1, role: 'buyer', username: 'Buyer', email: 'buyer@example.com' },
  }))
  const empty: Cart = {
    id: 1, items: [], total_quantity: 0, total_amount: '0.00', can_checkout: false, updated_at: start,
  }
  await page.route('**/api/cart/', route => route.fulfill({ json: empty }))
  return empty
}

// The initial product response and the one-second live feed are separate requests.
// Mutate the returned snapshot between polls to simulate worker and bidder updates.
async function mockAuction(page: Page, serverTime: string, overrides: Partial<LiveAuction> = {}) {
  const live: LiveAuction = {
    ...active, product_id: product.id, listing_type: 'AUCTION', current_bid: null,
    minimum_next_bid: active.starting_price, buy_now_price: null, bid_count: 0, viewer_result: null,
    server_time: serverTime, ...overrides,
  }
  await page.route(auctionApi, route => route.fulfill({ json: live }))
  await page.route('**/api/auctions/7/bids/?page=1', route => {
    const results = live.current_bid ? [{
      id: 1, bidder: bidderAlias, amount: live.current_bid, created_at: live.server_time,
    }] : []
    return route.fulfill({ json: { count: results.length, results, previous: null, next: null } })
  })
  return live
}

async function openProduct(page: Page, data: ProductDetails) {
  await page.route(api, route => route.fulfill({ json: data }))
  await page.goto('/products/42')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(data.name)
}

/** Freeze time before navigation so an actual timer tick never depends on test speed. */
async function freeze(page: Page, time: string) {
  const moment = Date.parse(time)
  await page.clock.install({ time: moment - 1000 })
  await page.clock.pauseAt(moment)
}

test('image, name and new-tab links preserve the filtered second page', async ({ page, context }) => {
  const query = '?search=studio&category=17&sort=-price&page=2'
  // Vite hashes the favicon in production. Serve the same fixture in both builds.
  const item = { ...product, image: '/media/studio-keyboard.svg' }
  await context.route('**/media/studio-keyboard.svg', route =>
    route.fulfill({ path: join(__dirname, '..', 'sound.svg') }))
  await context.route(api, route => route.fulfill({ json: item }))
  await page.route('**/api/products/?*', route => route.fulfill({
    json: { count: 13, next: null, previous: '/api/products/', results: [item] },
  }))
  await page.goto('/' + query)
  const card = page.getByRole('article')
  const image = card.getByRole('img', { name: item.name })
  await expect.poll(() => image.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
  await image.click()
  await expect(page).toHaveURL('/products/42' + query)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(item.name)
  await page.goBack()
  await expect(page).toHaveURL('/' + query)
  await expect(page.getByRole('button', { name: 'Page 2 of 2' })).toHaveAttribute('aria-current', 'page')
  await card.getByRole('link', { name: item.name, exact: true }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(item.name)
  await page.reload()
  await page.getByRole('link', { name: 'Back to catalogue' }).click()
  await expect(page).toHaveURL('/' + query)
  await expect(page.getByRole('searchbox')).toHaveValue('studio')
  await expect(page.getByRole('combobox')).toHaveValue('-price')
  await expect(page.getByRole('button', { name: category.name })).toHaveAttribute('aria-pressed', 'true')
  const newTab = context.waitForEvent('page')
  await card.getByRole('link', { name: 'View Details' }).click({ button: 'middle' })
  const tab = await newTab
  await expect(tab).toHaveURL('/products/42' + query)
  await expect(tab.getByRole('heading', { level: 1 })).toHaveText(item.name)
  await expect(page).toHaveURL('/' + query)
  await tab.close()
})

test('fixed price, availability, image fallback and recursive specifications', async ({ page }) => {
  await openProduct(page, product)
  const main = page.getByRole('main')
  for (const text of ['Fixed Price', '₹1,23,456.50', 'In stock · 4 available', 'Image unavailable']) {
    await expect(main.getByText(text, { exact: true })).toBeVisible()
  }
  await expect(main.getByRole('button', { name: 'Add to Cart' })).toBeEnabled()
  await expect(main.getByRole('list', { name: 'Product tags' }).getByRole('listitem')).toHaveText(['portable', 'studio'])
  const specs = main.getByRole('region', { name: 'Specifications' })
  for (const text of ['Number of keys', '61', 'Yes', 'No', 'Dimensions (mm)', 'Width', '920',
    'Weight (kg)', '4.5', 'Power (watts)', 'Stand', 'Pedal', 'Adapters', 'USB', 'MIDI']) {
    await expect(specs.getByText(text, { exact: true })).toBeVisible()
  }
  await expect(specs.getByText('Not specified')).toHaveCount(3)
  await expect(specs).not.toContainText('[object Object]')
  await page.setViewportSize({ width: 320, height: 720 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320)
  await main.getByRole('button', { name: 'Add to Cart' }).click()
  await expect(page).toHaveURL('/login')
})

test('buyer adds available stock to the cart and cannot exceed the listing quantity', async ({ page }) => {
  const empty = await signInBuyer(page)
  await page.route('**/api/cart/items/', route => {
    const request = route.request()
    expect(request.method()).toBe('POST')
    expect(request.postDataJSON()).toEqual({ product_id: product.id, quantity: 4 })
    expect(request.headers()['x-csrftoken']).toBe('test')
    const cart: Cart = {
      ...empty, total_quantity: 4, total_amount: '493826.00', can_checkout: true,
      items: [{
        id: 2, product, quantity: 4, unit_price: product.price, subtotal: '493826.00',
        available_quantity: 4, is_available: true, can_purchase: true, unavailability_reason: null,
      }],
    }
    return route.fulfill({ json: cart })
  })
  await openProduct(page, product)
  await expect(page.getByRole('link', { name: 'My Orders' })).toBeVisible()
  const increase = page.getByRole('button', { name: 'Increase quantity' })
  for (let i = 1; i < product.available_quantity; i++) await increase.click()
  await expect(increase).toBeDisabled()
  const add = page.getByRole('button', { name: 'Add to Cart' })
  await add.click()
  await expect(page.getByRole('link', { name: 'Shopping cart, 4 items' })).toBeVisible()
  await expect(add).toBeDisabled()
})

test('sold out direct link, empty specifications and broken image', async ({ page }) => {
  await page.route('**/missing.jpg', route => route.fulfill({ status: 404 }))
  await openProduct(page, {
    ...product, image: '/missing.jpg', specifications: {}, is_available: false,
    can_purchase: false, available_quantity: 0,
  })
  await expect(page.getByText('Image unavailable')).toBeVisible()
  await expect(page.getByText('Out of stock · 0 available')).toBeVisible()
  await expect(page.getByText('No specifications available.')).toBeVisible()
  await expect(page.getByText('This product is unavailable for purchase.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add to Cart' })).toBeDisabled()
})

test('invalid IDs and unknown routes avoid any product request', async ({ page }) => {
  let requests = 0
  await page.route('**/api/products/**', route => {
    requests++
    return route.abort()
  })
  for (const path of ['/products/0', '/products/-7', '/products/4.2', '/products/abc', '/products/']) {
    await page.goto(path)
    await expect(page.getByRole('heading')).toHaveText('Invalid product ID')
  }
  await page.goto('/products/42/orders')
  await expect(page.getByRole('heading')).toHaveText('Page not found')
  await expect(page.getByRole('link', { name: 'Back to catalogue' })).toHaveAttribute('href', '/')
  expect(requests).toBe(0)
})

test('404 has a distinct not-found view without server output', async ({ page }) => {
  await page.route(api, route => route.fulfill({ status: 404, body: 'internal diagnostics' }))
  await page.goto('/products/42')
  await expect(page.getByRole('heading')).toHaveText('Product not found')
  await expect(page.getByRole('main')).not.toContainText('internal diagnostics')
  await expect(page.getByRole('button', { name: 'Retry' })).toHaveCount(0)
})

test('loading, network failure, server error and successful retry', async ({ page }) => {
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  let outcome = 'offline'
  await page.route(api, async route => {
    await pending
    if (outcome === 'offline') return route.abort()
    if (outcome === 'unavailable') return route.fulfill({ status: 503, body: 'internal exception' })
    return route.fulfill({ json: product })
  })
  await page.goto('/products/42')
  await expect(page.getByText('Loading product details…')).toBeVisible()
  release()
  const retry = page.getByRole('button', { name: 'Retry' })
  await expect(page.getByRole('alert')).toContainText('Check your connection')
  outcome = 'unavailable'
  await retry.click()
  await expect(page.getByRole('alert')).toContainText('temporarily unavailable')
  await expect(page.getByRole('main')).not.toContainText('internal exception')
  outcome = 'ok'
  await retry.click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
})

test('auction uses IST and the server clock, then follows a bid and deadline extension', async ({ page }) => {
  // The buyer's clock is an hour behind the server.
  await freeze(page, '2030-05-01T08:59:57Z')
  const live = await mockAuction(page, '2030-05-01T09:59:57Z')
  await openProduct(page, auctionProduct)
  const info = page.getByRole('region', { name: 'Auction details' })
  await expect(info.getByText('Open', { exact: true })).toBeVisible()
  await expect(info).toContainText('No bids placed')
  await expect(info).toContainText('₹20,000')
  await expect(info.locator('.auction-prices').getByText('Reserve price', { exact: true })).toBeVisible()
  await expect(info.getByText('₹23,456')).toBeVisible()
  await expect(info).toContainText('₹125.50')
  const times = info.locator('dl time')
  await expect(times.first()).toHaveAttribute('datetime', start)
  await expect(times.last()).toHaveAttribute('datetime', end)
  await expect(times.last()).toHaveText(/1 May 2030.*3:30.*pm.*IST/i)
  const clock = info.getByRole('timer')
  await expect(clock).toContainText('Ends in 00h 00m 03s')
  await expect(info.getByRole('button', { name: 'Place Bid' })).toBeEnabled()
  await expect(info.getByLabel('Bid amount')).toHaveAttribute('placeholder', '20000.00')
  await expect(info.getByText('No bids yet.')).toBeVisible()

  live.server_time = '2030-05-01T09:59:58Z'
  live.end_time = '2030-05-01T10:02:00Z'
  live.current_bid = live.current_price = '21000.00'
  live.bid_count = 1
  live.minimum_next_bid = '21125.50'
  await page.clock.runFor(1000)
  await expect(times.last()).toHaveAttribute('datetime', live.end_time)
  await expect(clock).toContainText('00h 02m 02s')
  await expect(info.getByLabel('Bid amount')).toHaveAttribute('placeholder', '21125.50')
  const history = info.getByRole('region', { name: 'Bid history' })
  await expect(history).toContainText(bidderAlias)
  await expect(history).toContainText('₹21,000')
  live.server_time = '2030-05-01T10:00:00Z'
  await page.clock.fastForward(2000)
  await expect(clock).toContainText('00h 02m 00s')
})

test('scheduled countdown follows server activation and bidding eligibility', async ({ page }) => {
  const now = '2030-04-30T08:59:59Z'
  await freeze(page, now)
  const scheduled: AuctionDetails = { ...active, status: 'SCHEDULED', can_bid: false }
  const live = await mockAuction(page, now, scheduled)
  await openProduct(page, { ...auctionProduct, auction: scheduled })
  const bid = page.getByRole('button', { name: 'Place Bid' })
  await expect(page.getByRole('timer')).toContainText('Starts in 1d 00h 00m 01s')
  await expect(page.getByText('Scheduled')).toBeVisible()
  await expect(bid).toBeDisabled()
  live.server_time = start
  live.status = 'ACTIVE'
  live.can_bid = true
  await page.clock.fastForward(86_401_000)
  await expect(page.getByRole('timer')).toContainText('Ends in 01h 00m 00s')
  await expect(page.getByText('Active', { exact: true })).toBeVisible()
  await expect(bid).toBeEnabled()
})

test('hybrid auction follows live Buy Now and bidding flags and omits private fields', async ({ page }) => {
  const now = '2030-05-01T09:05:00Z'
  await freeze(page, now)
  const hybrid = {
    ...auctionProduct, listing_type: 'AUCTION_BUY_NOW', current_bid: '20000.00',
    price: '30000.00', can_purchase: true,
    auction: { ...active, can_buy_now: true, winner: 'Private name' },
    bidder_email: 'hidden@example.com',
    specifications: { features: { reserve_price: '23456.00', bidder: 'Private name' } },
  } as const
  const live = await mockAuction(page, now, {
    listing_type: hybrid.listing_type, buy_now_price: hybrid.price, can_buy_now: true,
    current_bid: hybrid.current_bid, bid_count: 1, minimum_next_bid: '20125.50',
  })
  await openProduct(page, hybrid)
  const main = page.getByRole('main')
  const buy = main.getByRole('button', { name: 'Buy Now' })
  const bid = main.getByRole('button', { name: 'Place Bid' })
  await expect(buy).toBeEnabled()
  await expect(bid).toBeEnabled()
  await expect(main.locator('.auction-prices').getByText('₹20,000')).toHaveCount(2)
  await expect(main.getByText('₹30,000')).toBeVisible()
  await expect(main.locator('.auction-prices').getByText('₹23,456')).toBeVisible()
  await expect(main).not.toContainText(/23456|Private name|hidden@example/)
  await expect(main.getByText('Reserve price not met')).toBeVisible()

  live.can_buy_now = false
  live.current_bid = '25000.00'
  live.bid_count = 2
  live.reserve_met = true
  live.server_time = '2030-05-01T09:05:01Z'
  await page.clock.runFor(1000)
  await expect(buy).toBeDisabled()
  await expect(main.getByText('Reserve price met')).toBeVisible()
  await expect(bid).toBeEnabled()
  live.can_bid = false
  live.server_time = end
  live.status = 'AWAITING_PAYMENT'
  await page.clock.fastForward(1000)
  await expect(bid).toHaveCount(0)
  await expect(main.getByText('Auction ended. Awaiting winner payment.')).toBeVisible()
  await expect(main.getByRole('button', { name: 'Pay Now' })).toHaveCount(0)
  await expect(main.getByText('Unavailable', { exact: true })).toHaveCount(2)
  await page.setViewportSize({ width: 320, height: 670 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320)
})

test('winner can confirm payment directly on the product page', async ({ page }) => {
  await signInBuyer(page)
  const live = await mockAuction(page, end, {
    status: 'AWAITING_PAYMENT', viewer_result: 'WON', can_bid: false, reserve_met: true,
    current_price: '25000.00', current_bid: '25000.00', bid_count: 2,
  })
  let payments = 0
  await page.route('**/api/auctions/7/pay/', route => {
    payments++
    live.status = 'SOLD'
    return route.fulfill({ status: 201, json: { auction: { id: live.id, status: 'SOLD' }, message: 'Paid' } })
  })
  await openProduct(page, auctionProduct)
  const status = page.locator('.auction-status')
  await expect(status).toContainText('You won this auction! Awaiting payment.')
  const pay = status.getByRole('button', { name: 'Pay Now' })
  page.once('dialog', dialog => dialog.dismiss())
  await pay.click()
  expect(payments).toBe(0)
  page.once('dialog', dialog => dialog.accept())
  await pay.click()
  await expect(status).toContainText('You won this auction! Payment completed.')
  await expect(pay).toHaveCount(0)
  await expect(status.getByRole('link', { name: 'My Orders' })).toHaveAttribute('href', '/orders')
  expect(payments).toBe(1)
})

test('outbid buyer sees a loss instead of an old acceptance or payment prompt', async ({ page }) => {
  await signInBuyer(page)
  const live = await mockAuction(page, start)
  await page.route('**/api/auctions/7/bids/', route => {
    live.current_bid = live.current_price = '24000.00'
    live.bid_count = 1
    live.reserve_met = true
    return route.fulfill({ status: 201, json: { auction: live, bid: { amount: live.current_bid } } })
  })
  await openProduct(page, auctionProduct)
  await page.getByLabel('Bid amount').fill('24000')
  await page.getByRole('button', { name: 'Place Bid' }).click()
  await expect(page.getByText(/was accepted/)).toBeVisible()
  live.status = 'AWAITING_PAYMENT'
  live.viewer_result = 'LOST'
  live.server_time = end
  live.current_bid = live.current_price = '25000.00'
  live.bid_count = 2
  live.can_bid = false
  await expect(page.getByText('You lost this auction.')).toBeVisible()
  await expect(page.getByText(/was accepted|awaiting payment/i)).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Place Bid|Pay Now/ })).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Bid history' })).toBeVisible()
})

test('an unsold round explains that the bid fell short of the reserve', async ({ page }) => {
  await mockAuction(page, end, {
    status: 'UNSOLD', can_bid: false, current_bid: '21000.00', bid_count: 1,
  })
  await openProduct(page, auctionProduct)
  await expect(page.getByText('Auction ended. Reserve price was not met.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Pay Now' })).toHaveCount(0)
})

test('slow live refreshes do not overlap, and retry restores bidding after failure', async ({ page }) => {
  const now = '2030-05-01T09:05:00Z'
  await freeze(page, now)
  await mockAuction(page, now)
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  await openProduct(page, auctionProduct)
  const bid = page.getByRole('button', { name: 'Place Bid' })
  await expect(bid).toBeEnabled()
  // Count only background requests, after React StrictMode's initial mount.
  let calls = 0
  await page.route(auctionApi, async route => {
    calls++
    if (calls !== 1) return route.fallback()
    await pending
    return route.abort()
  })
  await page.clock.runFor(1000)
  await expect.poll(() => calls).toBe(1)
  await page.clock.runFor(2500)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
  await expect(page.getByText('Loading product details…')).toHaveCount(0)
  expect(calls).toBe(1)
  release()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Live auction updates interrupted')
  await expect(bid).toBeDisabled()
  await alert.getByRole('button', { name: 'Retry' }).click()
  await expect(alert).toHaveCount(0)
  await expect(bid).toBeEnabled()
  expect(calls).toBe(2)
})

test('fixed and closed listings stop live polling while awaiting payment follows a sale', async ({ page }) => {
  const now = '2030-05-02T09:00:00Z'
  await freeze(page, now)
  const live = await mockAuction(page, now, { can_bid: false })
  let requests = 0
  let products = 0
  page.on('request', req => {
    const path = new URL(req.url()).pathname
    if (path === '/api/auctions/7/') requests++
    if (path === '/api/products/42/') products++
  })
  await openProduct(page, product)
  const initial = products
  await page.clock.fastForward(30_000)
  expect(products).toBe(initial)
  expect(requests).toBe(0)

  for (const status of ['SOLD', 'UNSOLD', 'CANCELLED', 'AWAITING_PAYMENT'] as const) {
    live.status = status
    const before = requests
    await openProduct(page, {
      ...auctionProduct, auction: { ...active, status, can_bid: false },
      is_available: false, available_quantity: 0,
    })
    const label = page.locator('.auction-status')
    await expect(label).toHaveText({
      SOLD: 'Sold', UNSOLD: 'Auction ended without any bids.', CANCELLED: 'Cancelled',
      AWAITING_PAYMENT: 'Auction ended. Awaiting winner payment.',
    }[status])
    await expect(page.getByRole('timer')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Place Bid' })).toHaveCount(0)
    expect(requests).toBeGreaterThan(before)
    if (status === 'AWAITING_PAYMENT') {
      const awaiting = requests
      live.status = 'SOLD'
      await page.clock.runFor(1000)
      await expect(label).toHaveText('Sold')
      expect(requests).toBe(awaiting + 1)
    }
    // The product endpoint still checks for relisting every 15 seconds.
    const closed = requests
    const refresh = page.waitForResponse(api)
    await page.clock.fastForward(30_000)
    await refresh
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
    expect(requests).toBe(closed)
  }
})

test('expired and missing auction information keep the listing accessible', async ({ page }) => {
  const expired = { ...active, is_expired: true, can_bid: false }
  await mockAuction(page, end, expired)
  await openProduct(page, { ...auctionProduct, auction: expired })
  await expect(page.getByText('Expired')).toBeVisible()
  await expect(page.getByText('Waiting for final result')).toBeVisible()
  await expect(page.getByRole('timer')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Place Bid' })).toHaveCount(0)
  await openProduct(page, { ...auctionProduct, auction: null })
  await expect(page.getByText(/Auction details unavailable/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Place Bid' })).toHaveCount(0)
})
