import { expect, test, type Page } from '@playwright/test'
import type { Category, ProductPage } from '../src/types/catalogue'

// Read-only integration checks compare the rendered UI with live DRF responses.
// No fixture is inserted into the development database.
test('live catalogue, media, responsive layouts and console', async ({ page, request }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error' || message.type() === 'warning') errors.push(message.text())
  })
  const categories: Category[] = await (await request.get('/api/categories/')).json()
  const products: ProductPage = await (await request.get('/api/products/')).json()
  console.log(`Live catalogue: ${categories.length} categories, ${products.count} products`)
  await page.goto('/')
  for (const category of categories) {
    await expect(page.getByRole('button', { name: category.name })).toBeVisible()
  }
  const cards = page.getByRole('article')
  await expect(cards).toHaveCount(products.results.length)
  for (const [index, product] of products.results.entries()) {
    const card = cards.nth(index)
    await expect(card.getByRole('heading')).toHaveText(product.name)
    const link = card.getByRole('link', { name: 'View Details', exact: true })
    await expect(link).toHaveAttribute('href', `/products/${product.id}`)
    if (product.image) {
      const image = card.getByRole('img')
      await image.scrollIntoViewIfNeeded()
      await expect(image).toHaveAttribute('src', product.image)
      await expect.poll(() => image.evaluate(element => (element as HTMLImageElement).naturalWidth))
        .toBeGreaterThan(0)
      console.log('Loaded image from', new URL(product.image).origin)
    }
  }
  for (const [width, height] of [[1440, 900], [820, 1024], [390, 844], [320, 680]]) {
    await page.setViewportSize({ width, height })
    await page.evaluate(() => window.scrollTo(0, 0))
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
    await expect(page.getByRole('banner')).toHaveCount(1)
    // Give Chrome a full-height viewport before capturing long mobile pages.
    const contentHeight = await page.evaluate(() => document.documentElement.scrollHeight)
    // Include space for Chrome window decorations outside the capture area.
    await page.setViewportSize({ width, height: contentHeight + 100 })
    await page.screenshot({
      path: `test-results/home-${width}.png`,
      clip: { x: 0, y: 0, width, height: contentHeight },
    })
  }
  expect(errors).toEqual([])
})

/** Verify the actual DRF request and wait for the corresponding UI update. */
async function checkQuery(page: Page, action: () => Promise<unknown>) {
  const pending = page.waitForResponse(response =>
    response.url().includes('/api/products/?') && response.status() === 200)
  await action()
  const response = await pending
  const data: ProductPage = await response.json()
  const params = new URL(response.url()).searchParams
  await expect(page.getByRole('article')).toHaveCount(data.results.length)
  await expect(page.getByRole('article').getByRole('heading')).toHaveText(
    data.results.map(product => product.name))
  expect(params.toString()).toBe(new URL(page.url()).searchParams.toString())
  expect(params.get('page')).toBe('1')
  return params
}

test('live search, category, all sort orders, clear and history', async ({ page, request }) => {
  const products: ProductPage = await (await request.get('/api/products/')).json()
  test.skip(!products.count, 'A visible product is required for combined filtering')
  const product = products.results[0]
  const keyword = product.name.split(' ')[0].toLowerCase()
  await page.goto('/')
  await expect(page.getByRole('article').first()).toBeVisible()
  const input = page.getByRole('searchbox')
  await input.fill('  ' + keyword + '  ')
  const search = await checkQuery(page, () => input.press('Enter'))
  expect(search.get('search')).toBe(keyword)
  const category = page.getByRole('button', { name: product.category.name })
  const filtered = await checkQuery(page, () => category.click())
  expect(filtered.get('category')).toBe(String(product.category.id))
  await expect(category).toHaveAttribute('aria-pressed', 'true')
  for (const sort of ['price', '-price', 'ending_soon', 'newest']) {
    const query = await checkQuery(page, () => page.getByRole('combobox').selectOption(sort))
    expect(query.get('category')).toBe(String(product.category.id))
    expect(query.get('search')).toBe(keyword)
    expect(query.get('sort')).toBe(sort)
  }
  await page.reload()
  await expect(input).toHaveValue(keyword)
  await expect(category).toHaveAttribute('aria-pressed', 'true')
  await input.fill('no-match-123456789')
  await checkQuery(page, () => page.getByRole('button', { name: 'Search', exact: true }).click())
  await expect(page.getByText('No instruments found.')).toBeVisible()
  await checkQuery(page, () => page.getByRole('button', { name: 'Clear Filters' }).click())
  await expect(input).toHaveValue('')
  await page.goBack()
  await expect(input).toHaveValue('no-match-123456789')
  await expect(page.getByText('No instruments found.')).toBeVisible()
  const cleared = await checkQuery(page, () => page.getByRole('button', { name: 'Clear search' }).click())
  expect(cleared.has('search')).toBe(false)
  expect(cleared.get('category')).toBe(String(product.category.id))
  const all = await checkQuery(page, () => page.getByRole('button', { name: 'All Instruments' }).click())
  expect(all.has('category')).toBe(false)
})

test('mobile keyboard navigation reaches off-screen categories and sort control', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  const menu = page.getByRole('navigation', { name: 'Instrument categories' })
  await expect(menu.getByRole('button').nth(1)).toBeVisible()
  const last = menu.getByRole('button').last()
  await page.getByRole('searchbox').focus()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Search', exact: true })).toBeFocused()
  for (const button of await menu.getByRole('button').all()) {
    await page.keyboard.press('Tab')
    await expect(button).toBeFocused()
    await expect(button).toHaveCSS('outline-style', 'solid')
  }
  await page.keyboard.press('Enter')
  await expect(last).toHaveAttribute('aria-pressed', 'true')
  await expect(last).toBeInViewport({ ratio: 0.99 })
  await page.keyboard.press('Tab')
  await expect(page.getByRole('combobox')).toBeFocused()
})

test('live View Details opens the matching Django product on desktop and mobile', async ({ page, request }) => {
  const products: ProductPage = await (await request.get('/api/products/')).json()
  test.skip(!products.count, 'Requires a visible listing')
  const product = products.results[0]
  const apiPath = `/api/products/${product.id}/`
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error' || message.type() === 'warning') errors.push(message.text())
  })
  await page.goto('/')
  const details = page.getByRole('article').first().getByRole('link', { name: 'View Details', exact: true })
  const loaded = page.waitForResponse(response =>
    new URL(response.url()).pathname === apiPath && response.status() === 200)
  await details.focus()
  await page.keyboard.press('Enter')
  const data = await (await loaded).json()
  await expect(page).toHaveURL(`/products/${product.id}`)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
  await expect(page.getByRole('region', { name: 'Description' })).toContainText(data.description)
  await expect(page.getByRole('region', { name: 'Specifications' })).toBeVisible()
  if (product.image) {
    const image = page.getByRole('img', { name: product.name })
    await expect(image).toHaveAttribute('src', product.image)
    await expect.poll(() => image.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
  }
  for (const width of [1440, 820, 390, 320]) {
    await page.setViewportSize({ width, height: 850 })
    const height = await page.evaluate(() => document.documentElement.scrollHeight)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
    const photo = await page.locator('.detail-photo').boundingBox()
    const summary = await page.locator('.summary').boundingBox()
    if (width > 760) expect(summary!.x).toBeGreaterThan(photo!.x)
    else expect(summary!.y).toBeGreaterThanOrEqual(photo!.y + photo!.height - 1)
    await page.setViewportSize({ width, height: height + 100 })
    await page.screenshot({
      path: `test-results/detail-${width}.png`,
      clip: { x: 0, y: 0, width, height },
    })
  }
  await page.reload()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
  await page.goBack()
  await expect(details).toBeVisible()
  await page.goForward()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(product.name)
  expect(errors).toEqual([])
})
