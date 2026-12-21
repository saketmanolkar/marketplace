import { expect, test, type Page } from '@playwright/test'
import type { AuctionDetails, ProductDetails } from '../src/types/catalogue'

// Only browser requests are intercepted. These scenarios never modify PostgreSQL.
const category = { id: 17, name: 'Studio instruments' }
const start = '2030-05-01T09:00:00Z'
const end = '2030-05-01T10:00:00Z'
const product: ProductDetails = {
  id: 42, name: 'Studio keyboard', category, image: null,
  price: '123456.50', listing_type: 'FIXED_PRICE', auction: null, current_bid: null,
  is_available: true, available_quantity: 4, can_purchase: true,
  description: 'A portable instrument.', created_at: start, updated_at: start,
  specifications: {
    number_of_keys: 61, touch_sensitive: true, built_in_battery: false, colour: null,
    dimensions_mm: { width: 920, depth: 280 }, weight_kg: 4.5, power_watts: 12,
    includes: ['Stand', 'Pedal', { adapters: ['USB', 'MIDI'] }], options: [], notes: {},
  },
}
const active: AuctionDetails = {
  id: 7, status: 'ACTIVE', start_time: start, end_time: end,
  can_bid: true, can_buy_now: false, is_expired: false,
  starting_price: '20000.00', current_price: '20000.00', minimum_increment: '125.50',
}
const auctionProduct: ProductDetails = {
  ...product, listing_type: 'AUCTION', price: null, auction: active, can_purchase: false,
  available_quantity: 1,
}
const api = '**/api/products/42/'

test.beforeEach(async ({ page }) => {
  await page.route('**/api/categories/', route => route.fulfill({ json: [category] }))
})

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
  const item = { ...product, image: '/sound.svg' }
  await context.route(api, route => route.fulfill({ json: item }))
  await page.route('**/api/products/?*', route => route.fulfill({
    json: { count: 13, next: null, previous: '/api/products/', results: [item] },
  }))
  await page.goto('/' + query)
  const card = page.getByRole('article')
  await card.getByRole('img').click()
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
  await expect(main.getByRole('button', { name: 'Add to Cart' })).toBeDisabled()
  const specs = main.getByRole('region', { name: 'Specifications' })
  for (const text of ['Number of keys', '61', 'Yes', 'No', 'Dimensions (mm)', 'Width', '920',
    'Weight (kg)', '4.5', 'Power (watts)', 'Stand', 'Pedal', 'Adapters', 'USB', 'MIDI']) {
    await expect(specs.getByText(text, { exact: true })).toBeVisible()
  }
  await expect(specs.getByText('Not specified')).toHaveCount(3)
  await expect(specs).not.toContainText('[object Object]')
  await page.setViewportSize({ width: 320, height: 720 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320)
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

test('auction prices, no accepted bids, local time and countdown to a changed deadline', async ({ page }) => {
  await freeze(page, '2030-05-01T09:59:57Z')
  let auction = active
  await page.route(api, route => route.fulfill({ json: { ...auctionProduct, auction } }))
  await page.goto('/products/42')
  const info = page.getByRole('region', { name: 'Auction details' })
  await expect(info).toContainText('No bids placed')
  await expect(info).toContainText('₹20,000')
  await expect(info).toContainText('₹125.50')
  await expect(info.getByText('Open')).toBeVisible()
  await expect(info.locator('time').first()).toHaveAttribute('datetime', start)
  await expect(info.locator('time').last()).toHaveAttribute('datetime', end)
  const localEnd = await page.evaluate(timestamp => new Intl.DateTimeFormat('en-IN', {
    day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit',
    timeZoneName: 'short',
  }).format(new Date(timestamp)), end)
  await expect(info.locator('time').last()).toHaveText(localEnd)
  const clock = page.getByRole('timer')
  await expect(clock).toContainText('Ends in 00h 00m 03s')
  await page.clock.runFor(1000)
  await expect(clock).toContainText('02s')
  auction = { ...active, end_time: '2030-05-01T10:02:00Z' }
  await page.clock.runFor(2000)
  await expect(clock).toContainText('00h 02m 00s')
  await expect(info.locator('time').last()).toHaveAttribute('datetime', auction.end_time)
  await expect(info.getByRole('button', { name: 'Place Bid' })).toBeDisabled()
})

test('scheduled countdown starts a refresh and follows server eligibility', async ({ page }) => {
  await freeze(page, '2030-04-30T08:59:59Z')
  let auction: AuctionDetails = { ...active, status: 'SCHEDULED', can_bid: false }
  await page.route(api, route => route.fulfill({ json: { ...auctionProduct, auction } }))
  await page.goto('/products/42')
  await expect(page.getByRole('timer')).toContainText('Starts in 1d 00h 00m 01s')
  await expect(page.getByText('Scheduled')).toBeVisible()
  auction = active
  await page.clock.fastForward(86_401_000)
  await expect(page.getByRole('timer')).toContainText('Ends in 01h 00m 00s')
  await expect(page.getByText('Active')).toBeVisible()
})

test('hybrid auction uses server flags, preserves prices and omits private fields', async ({ page }) => {
  await freeze(page, '2030-05-01T09:05:00Z')
  const hybrid = {
    ...auctionProduct, listing_type: 'AUCTION_BUY_NOW', current_bid: '20000.00',
    price: '30000.00', can_purchase: true,
    auction: { ...active, can_buy_now: true, reserve_price: '23456.00', winner: 'Private name' },
    bidder_email: 'hidden@example.com',
    specifications: { features: { reserve_price: '23456.00', bidder: 'Private name' } },
  }
  await page.route(api, route => route.fulfill({ json: hybrid }))
  await page.goto('/products/42')
  const main = page.getByRole('main')
  await expect(main.getByText('₹20,000')).toHaveCount(2)
  await expect(main.getByText('₹30,000')).toBeVisible()
  await expect(main.getByRole('button', { name: 'Buy Now' })).toBeDisabled()
  await expect(main).not.toContainText(/23456|23,456|Private name|hidden@example/)
  hybrid.auction.can_buy_now = false
  hybrid.auction.can_bid = false
  await page.clock.runFor(10_000)
  await expect(main.getByText('Unavailable', { exact: true })).toHaveCount(2)
  await expect(main.getByRole('button')).toHaveCount(0)
  await page.setViewportSize({ width: 320, height: 670 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320)
})

test('slow background refreshes do not overlap or replace the page with a spinner', async ({ page }) => {
  await freeze(page, '2030-05-01T09:05:00Z')
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  let calls = 0
  let slow = false
  await page.route(api, async route => {
    if (slow) {
      calls++
      await pending
      return route.abort()
    }
    return route.fulfill({ json: auctionProduct })
  })
  await page.goto('/products/42')
  await expect(page.getByRole('timer')).toBeVisible()
  slow = true
  await page.clock.runFor(10_000)
  await expect.poll(() => calls).toBe(1)
  await page.clock.runFor(20_000)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
  await expect(page.getByText('Loading product details…')).toHaveCount(0)
  expect(calls).toBe(1)
  release()
  await expect(page.getByRole('alert')).toContainText('Auction updates interrupted')
  slow = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('fixed and terminal listings remain visible without polling', async ({ page }) => {
  await freeze(page, '2030-05-02T09:00:00Z')
  let current = product
  let requests = 0
  await page.route(api, route => {
    requests++
    return route.fulfill({ json: current })
  })
  for (const status of ['FIXED_PRICE', 'SOLD', 'UNSOLD', 'AWAITING_PAYMENT', 'CANCELLED'] as const) {
    if (status !== 'FIXED_PRICE') {
      current = {
        ...auctionProduct, auction: { ...active, status, can_bid: false },
        is_available: false, available_quantity: 0,
      }
    }
    await page.goto('/products/42')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
    const before = requests
    await expect(page.getByRole('timer')).toHaveCount(0)
    if (status !== 'FIXED_PRICE') {
      await expect(page.locator('.auction-status')).toHaveText(status.toLowerCase().replace('_', ' '), { ignoreCase: true })
      await expect(page.getByRole('main').getByRole('button')).toHaveCount(0)
    }
    await page.clock.fastForward(30_000)
    expect(requests).toBe(before)
  }
})

test('expired and missing auction information keep the listing accessible', async ({ page }) => {
  await openProduct(page, {
    ...auctionProduct, auction: { ...active, is_expired: true, can_bid: false },
  })
  await expect(page.getByText('Expired')).toBeVisible()
  await expect(page.getByRole('timer')).toHaveCount(0)
  await expect(page.getByRole('main').getByRole('button')).toHaveCount(0)
  await openProduct(page, { ...auctionProduct, auction: null })
  await expect(page.getByText(/Auction details unavailable/)).toBeVisible()
})
