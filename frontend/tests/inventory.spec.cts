import { expect, test } from '@playwright/test'
import type { Inventory, Listing } from '../src/api/inventory'

// Use a non-Indian browser timezone and intercept all writes to keep real stock intact.
test.use({ timezoneId: 'America/New_York' })

test('staff reschedule in IST and confirm before deleting a listing', async ({ page }) => {
  const item: Listing = {
    id: 5, name: 'Guitar', listing_type: 'AUCTION_BUY_NOW', price: '9000',
    category: 1, description: 'Steel strings', image: null, tags: ['acoustic'], specifications: {},
    locked: false, can_configure: true, transition_pending: false,
    sold: 0, total: 1, available: 1, auction_id: 3, can_reschedule: true,
    auction_status: 'SCHEDULED', terms: {
      starting_price: '5000', reserve_price: '7000', minimum_increment: '100',
      start_time: '2031-01-02T00:15:00+05:30', end_time: '2031-01-02T01:15:00+05:30',
    },
  }
  let deleted = false
  let schedule = ''
  await page.route(url => url.pathname.startsWith('/api/'), route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (path === '/api/auth/csrf/') return route.fulfill({ json: { csrf_token: 'test' } })
    if (path === '/api/auth/me/') return route.fulfill({ json: { role: 'admin', username: 'staff' } })
    if (path === '/api/admin/products/') return route.fulfill({
      json: {
        products: deleted ? [] : [item], categories: [{ id: 1, name: 'String Instruments' }],
        can_delete: true, can_create: true, can_edit: true, can_stock: true, can_schedule: true, stock_limit: 1000,
      } satisfies Inventory,
    })
    if (path === '/api/admin/products/5/reschedule/' && req.method() === 'POST') {
      schedule = req.postData() ?? ''
      return route.fulfill({ json: { status: 'SCHEDULED' } })
    }
    if (path === '/api/admin/products/5/' && req.method() === 'DELETE') {
      deleted = true
      return route.fulfill({ status: 204 })
    }
    return route.abort()
  })
  await page.goto('/manage/products')
  const filter = page.getByRole('searchbox', { name: 'Find a product' })
  await filter.fill('piano')
  await expect(page.getByText('No products found.')).toBeVisible()
  await filter.fill('Acoustic')
  await expect(page.getByRole('article')).toContainText(item.name)
  await page.getByRole('button', { name: 'Reschedule' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel('Start time (IST)')).toHaveValue('2031-01-02T00:15')
  await dialog.getByLabel('End time (IST)').fill('2031-01-02T03:15')
  await dialog.getByRole('button', { name: 'Save schedule' }).click()
  await expect(page.getByText('Auction scheduled.')).toBeVisible()
  expect(schedule).toContain('2031-01-02T03:15')
  await page.getByRole('button', { name: 'Delete' }).click()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  expect(deleted).toBe(false)
  await page.getByRole('button', { name: 'Delete' }).click()
  await dialog.getByRole('button', { name: 'Delete product' }).click()
  await expect(page.getByText('No products found.')).toBeVisible()
})
