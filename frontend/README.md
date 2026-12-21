# Music Marketplace frontend

The homepage and product details page read the existing Django catalogue API. It uses React, strict TypeScript, Vite, standard CSS and the browser's Fetch API. The only runtime packages are React and React DOM. The title in `index.html` supplies both the browser title and the header brand.

## Run locally

Use the existing Django virtual environment, PostgreSQL database and environment configuration. In a terminal at the repository root, run

```sh
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

In a second terminal at the repository root, run

```sh
cd frontend
npm ci
npm run dev
```

Use `npm ci` on first setup or when the lockfile changes. Open [the homepage](http://127.0.0.1:5173/). The development server expects port 5173 to be free. The verified environment used Node 18.18.0 and npm 9.8.1. Vite 6 and the CommonJS TypeScript browser tests support that local runtime.

Vite forwards `/api/` and `/media/` to `http://127.0.0.1:8000` with the original host header. This keeps DRF's absolute upload URLs usable through the same proxy. Django serves uploads during development with debug enabled. No changes are required to CORS, CSRF or authentication. A deployed site needs equivalent routing for these paths and a production media server. Serve the React build's `index.html` for frontend routes, including direct loads of `/products/42`. Keep `/api/`, `/media/` and Django Admin outside that fallback.

## Routes

| Browser route | Purpose |
| --- | --- |
| `/` | Search, filter, sort and page through the catalogue |
| `/products/:id` | Read one listing, including sold or closed products that are absent from the grid |

The product image, title and View Details link use native anchors. The browser handles new tabs, refresh, Back and Forward. Links carry the grid's query string so **Back to catalogue** can restore the search, category, sort and page even in a new tab. The return link always targets the local homepage. Search and category controls on a detail page start a new catalogue request on page one. No router dependency is needed for these two paths.

Malformed IDs are rejected before the product request. Unknown routes, product 404s and temporary request failures have separate messages. Network and server failures offer a retry.

## Implementation map

All paths below are relative to `frontend/`.

| Files | Responsibility |
| --- | --- |
| `index.html`, `sound.svg`, `src/main.tsx` | Document, local brand artwork and React entry point |
| `package.json`, `package-lock.json`, `tsconfig.json`, `vite.config.ts`, `.gitignore` | Reproducible installation, strict type checking, development proxy and local output exclusions |
| `src/types/catalogue.ts` | Category, Auction, AuctionDetails, Product, ProductDetails, ProductPage and Filters interfaces, sort keys, and the Money decimal string type |
| `src/api/catalogue.ts`, `src/api/useRequest.ts` | Relative GET requests, URL encoding, HTTP error handling, retries and cancellation |
| `src/pages/HomePage.tsx`, `src/pages/useFilters.ts` | Results, loading and empty states, committed filters and browser history |
| `src/components/Header.tsx`, `CategoryNav.tsx`, `SortDropdown.tsx` | Search form, scrollable category controls and native sort menu |
| `src/components/ProductCard.tsx`, `Icon.tsx`, `Pagination.tsx` | Images, badges, prices, availability, inline icons and page navigation |
| `src/pages/ProductDetailsPage.tsx` | Product information, breadcrumbs, availability, pricing and auction refresh scheduling |
| `src/productDisplay.ts`, `src/components/ProductMedia.tsx` | Shared currency, date, status, listing badges and image fallbacks |
| `src/components/AuctionCountdown.tsx`, `Specifications.tsx` | Live countdown and recursive JSON formatting |
| `src/styles/global.css`, `src/styles/product-details.css` | Responsive layout, reusable colours, focus indicators and control styling |
| `playwright.config.cts`, `tests/live.spec.cts`, `tests/states.spec.cts`, `tests/product-details.spec.cts` | Chrome integration tests and test-only network fixtures |

### Browsing and product state

- `GET /api/categories/` supplies menu records in server order. All Instruments removes the category filter. The navigation strip scrolls on narrow screens and supports tab navigation.
- `GET /api/products/` receives the submitted, trimmed search, category ID, sort and page using `URLSearchParams`. Only the search draft stays local to the form. The committed filters survive reloads and browser navigation. Search, category and sort changes reset to page one. The server applies all matching and sorting using `newest`, `price`, `-price` or `ending_soon`.
- Pagination uses DRF's count and link availability. It requests only the selected page. Number labels assume the current 12-product default in `catalogue/pagination.py`. Update the divisor in `Pagination.tsx` if that default changes.
- The category menu and product grid load and retry independently. Changing the request aborts the previous fetch and ignores any late completion. The grid shows static skeletons during loading and offers Clear Filters for an empty filtered result.
- Product cards use the [catalogue contract](../CATALOGUE_API.md). A fixed listing shows `price`. For either auction type, a null `current_bid` means `auction.current_price` is the starting price. An accepted bid supplies the displayed bid amount. Buy Now pricing requires backend permission. The UI formats decimal strings with `Intl.NumberFormat` for INR and displays dates in the browser's time zone.
- The grid uses four columns on wide screens, three at 1150px and below, two at 990px and below, and one at 620px and below. Short pages use fewer columns to give products more space. Images use contain sizing and a neutral fallback for null or failed uploads.

## Product details

`getProductDetails(id, signal)` sends a read-only request to `GET /api/products/{id}/`. It loads the full description, public specifications and auction terms independently of grid visibility. The desktop layout places the photo beside the listing information. On narrow screens, the image, summary and specifications stack vertically.

- Fixed listings display the INR price and physical availability. Stock and immediate purchase eligibility are distinct.
- Auction listings show the opening amount separately from `current_bid`. A null bid displays “No bids placed”. A hybrid also displays the Buy Now price and whether that option is currently available.
- The server supplies eligibility through `is_available`, `can_purchase`, `can_bid`, `can_buy_now` and `is_expired`. The UI never estimates a winner or tests a reserve. Public product descriptions and specifications must contain only information suitable for customers.
- Specifications use definition lists for objects, lists for arrays, Yes or No for booleans and readable fallbacks for missing data. Unit suffixes such as kg and mm remain visible.
- The countdown uses the visitor's clock and the supplied start or end timestamp, recomputing every second. At zero it asks for new details. Only a server update can activate, close or extend an auction. Timestamps appear in the visitor's local time zone.
- While the stored status is SCHEDULED or ACTIVE, the page schedules a refresh 10 seconds after each response. An expired round waiting for the worker still refreshes, with no running timer or bidding availability. Fixed and terminal listings do not poll. Concurrent triggers share the in-flight request. Failed background updates keep the last prices visible with a warning and retry control.

## Verification

With both servers running and Google Chrome installed, use the following from `frontend/`.

```sh
npm run typecheck
npm run build
npm test
```

Run the Django checks from the repository root.

```sh
.venv/bin/python manage.py check
.venv/bin/python manage.py test catalogue
.venv/bin/python manage.py test
```

Playwright uses installed Chrome. Live tests compare the UI with read-only Django responses, including following a product link, loading its image, reloading the page and navigating through history. At least one visible product is needed for these navigation checks. Other tests intercept requests in the browser for pagination, auction transitions and extensions, missing images, specifications, errors and retry. Tests use a controlled clock for countdowns. No browser test changes development records.

Live desktop, tablet and mobile captures are regenerated under the ignored `test-results/` directory by `npm test`. Review user-uploaded images before sharing screenshots.

## Scope

Product details are read-only. Add to Cart, Place Bid and Buy Now controls are disabled with explanatory text or omitted when unavailable. Connecting them requires customer-facing cart, bidding and purchase endpoints. There is no checkout, payment screen or WebSocket connection.
