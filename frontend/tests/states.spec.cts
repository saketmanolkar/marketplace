import { expect, test } from '@playwright/test'
import type { Auction, Product, ProductPage } from '../src/types/catalogue'

// Network fixtures exist only in these browser tests. No development data changes.
const category = { id: 42, name: 'Test instruments' }
const item: Product = {
  id: 1, name: 'Studio instrument', image: null, category,
  listing_type: 'FIXED_PRICE', price: '123456.50', current_bid: null,
  available_quantity: 3, is_available: true, can_purchase: true,
  auction: null, created_at: '2026-12-20T08:00:00Z',
}

const auction: Auction = {
  id: 50, status: 'ACTIVE', start_time: '2026-12-21T06:00:00Z',
  end_time: '2026-12-21T07:00:00Z', current_price: '8500.25',
  is_expired: false, can_bid: true, can_buy_now: true,
}

function onePage(...results: Product[]): ProductPage {
  return { count: results.length, previous: null, next: null, results }
}

test('page numbers, links, page resets and four-column layout', async ({ page }) => {
  await page.route('**/api/categories/', route => route.fulfill({ json: [category] }))
  await page.route('**/api/products/**', route => {
    const url = new URL(route.request().url())
    const number = Number(url.searchParams.get('page'))
    const start = (number - 1) * 12
    const results = Array.from({ length: Math.min(12, 29 - start) }, (_, index) => ({
      ...item, id: start + index, name: 'Test ' + (start + index),
    }))
    function link(target: number) {
      url.searchParams.set('page', String(target))
      return url.href
    }
    return route.fulfill({ json: {
      count: 29, results,
      previous: number > 1 ? link(number - 1) : null,
      next: number < 3 ? link(number + 1) : null,
    } })
  })
  await page.goto('/?search=test&category=42&sort=price&page=1')
  const cards = page.getByRole('article')
  await expect(cards).toHaveCount(12)
  await expect(page.getByText('29 products', { exact: false })).toBeVisible()
  const previous = page.getByRole('button', { name: 'Previous' })
  const next = page.getByRole('button', { name: 'Next' })
  await expect(previous).toBeDisabled()
  for (const [width, columns] of [[1280, 4], [1050, 3], [820, 2], [390, 1]]) {
    await page.setViewportSize({ width, height: 800 })
    const positions = await cards.evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().x))
    expect(new Set(positions).size).toBe(columns)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
  }
  await next.click()
  await expect(cards.first().getByRole('heading')).toHaveText('Test 12')
  await expect(page).toHaveURL(/search=test&category=42&sort=price&page=2$/)
  await page.getByRole('button', { name: 'Page 3 of 3' }).click()
  await expect(cards).toHaveCount(5)
  await expect(next).toBeDisabled()
  await previous.click()
  await expect(page.getByRole('button', { name: 'Page 2 of 3' })).toHaveAttribute('aria-current', 'page')
  await page.getByRole('combobox').selectOption('-price')
  await expect(page).toHaveURL(/search=test&category=42&sort=-price&page=1$/)
  await next.click()
  await page.getByRole('button', { name: 'All Instruments' }).click()
  await expect(page).toHaveURL(/search=test&sort=-price&page=1$/)
  await next.click()
  await page.getByRole('searchbox').fill('Brass & wind')
  await page.getByRole('searchbox').press('Enter')
  await expect(page).toHaveURL(/search=Brass\+%26\+wind&sort=-price&page=1$/)
})

test('opening price, accepted bid, Buy Now eligibility and failed images', async ({ page }) => {
  const hybrid: Product = {
    ...item, listing_type: 'AUCTION_BUY_NOW', id: 2, auction, current_bid: '8500.25',
  }
  const scheduled: Product = {
    ...item, id: 3, listing_type: 'AUCTION', price: null, can_purchase: false,
    auction: { ...auction, status: 'SCHEDULED', can_buy_now: false, can_bid: false },
  }
  await page.route('**/media/missing.jpg', route => route.fulfill({ status: 404 }))
  await page.route('**/api/products/**', route => route.fulfill({ json: onePage(
    { ...item, image: '/media/missing.jpg' }, scheduled, hybrid,
    { ...hybrid, id: 4, auction: { ...auction, can_buy_now: false }, can_purchase: false },
  ) }))
  await page.goto('/')
  const cards = page.getByRole('article')
  await expect(cards).toHaveCount(4)
  await expect(page.getByText('Image unavailable')).toHaveCount(4)
  await expect(cards.first()).toContainText('₹1,23,456.50')
  await expect(cards.nth(1)).toContainText('Starting price')
  await expect(cards.nth(1)).toContainText('₹8,500.25')
  await expect(cards.nth(1)).not.toContainText('Current bid')
  await expect(cards.nth(1)).toContainText('Scheduled · Starts')
  await expect(cards.nth(2)).toContainText('Current bid')
  await expect(cards.nth(2)).toContainText('Buy Now: ₹1,23,456.50')
  await expect(cards.nth(2)).toContainText('Active · Ends')
  await expect(cards.nth(3)).toContainText('Buy Now unavailable')
  await expect(cards.nth(3)).not.toContainText('₹1,23,456.50')
  await expect(page.getByRole('navigation', { name: 'Product pages' })).toHaveCount(0)
  await page.screenshot({ path: 'test-results/auction-fixtures.png' })
})

test('independent loading, HTTP and network errors, then retry', async ({ page }) => {
  let recover = false
  let release!: () => void
  const waiting = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/categories/', async route => {
    await waiting
    if (!recover) return route.abort()
    return route.fulfill({ json: [category] })
  })
  await page.route('**/api/products/**', async route => {
    await waiting
    if (!recover) return route.fulfill({ status: 503, body: 'private server message' })
    return route.fulfill({ json: onePage(item) })
  })
  await page.goto('/')
  await expect(page.getByText('Loading categories…')).toBeVisible()
  await expect(page.getByText('Loading instruments…')).toBeVisible()
  release()
  await expect(page.getByRole('alert')).toHaveCount(2)
  await expect(page.getByText('private server message')).toHaveCount(0)
  recover = true
  await page.getByRole('main').getByText('Retry').click()
  await expect(page.getByRole('article')).toBeVisible()
  await page.getByRole('navigation').getByText('Retry').click()
  await expect(page.getByRole('button', { name: category.name })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('a superseded filter request is cancelled', async ({ page }) => {
  let release!: () => void
  const waiting = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/products/**', async route => {
    const search = new URL(route.request().url()).searchParams.get('search')
    if (search === 'slow') await waiting
    return route.fulfill({ json: onePage({ ...item, name: search || 'Initial' }) })
  })
  await page.goto('/')
  await expect(page.getByText('Initial')).toBeVisible()
  const input = page.getByRole('searchbox')
  const requested = page.waitForRequest('**/api/products/?search=slow*')
  const cancelled = page.waitForEvent('requestfailed', request => request.url().includes('search=slow'))
  await input.fill('slow')
  await input.press('Enter')
  await requested
  await input.fill('latest')
  await input.press('Enter')
  await cancelled
  await expect(page.getByRole('article')).toContainText('latest')
  release()
  await expect(page.getByRole('article')).not.toContainText('slow')
})
