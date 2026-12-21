# Catalogue REST API

The catalogue exposes three read-only JSON endpoints. Guests, signed-in customers and administrators receive the same public product information. Django Admin remains responsible for product and inventory changes.

## Requests

| GET route | Successful response |
| --- | --- |
| `/api/categories/` | All categories ordered by ascending ID, as an unpaginated array of `id` and `name` objects |
| `/api/products/` | A page containing `count`, `next`, `previous` and `results` |
| `/api/products/{id}/` | One product, including its description, full JSON specifications, update timestamp and any public auction terms |

With the development server running, replace the example category and product IDs with IDs returned by the first two requests.

```bash
curl 'http://localhost:8000/api/categories/'
curl 'http://localhost:8000/api/products/'
curl 'http://localhost:8000/api/products/1/'
curl 'http://localhost:8000/api/products/?search=yamaha&category=1&sort=price&page=1&page_size=12'
curl 'http://localhost:8000/api/products/?sort=ending_soon'
```

### Grid parameters

| Parameter | Behavior |
| --- | --- |
| `search` | Trim surrounding whitespace. Match one case-insensitive substring against the name, description, category code or category display label. An empty value has no effect. |
| `category` | Match one positive integer category ID. A valid unknown ID returns an empty page. |
| `sort=newest` | Default. Sort by descending creation time, then descending product ID. |
| `sort=price`, `sort=-price` | Sort by ascending or descending display price. Missing prices come last in both directions. Equal prices use ascending product ID. |
| `sort=ending_soon` | Active rounds inside their bidding window come first, earliest current deadline first. Other visible products follow. Ties use ascending product ID. |
| `page` | DRF page number, starting at 1. DRF also accepts `last`. |
| `page_size` | Default 12, capped at 50. Invalid or nonpositive values fall back to 12. |

Search conditions are joined with ORM `Q` objects using OR. The category ID and visibility rules must also match. PostgreSQL filters and orders before DRF slices the page. Follow the absolute `next` or `previous` URL to preserve the filters. A null link marks the boundary.

### HTTP responses

| Status | Meaning |
| --- | --- |
| 200 | Successful GET, including an empty first page |
| 400 | Invalid category or unsupported sort, with errors under the parameter name |
| 404 | Product does not exist or the page is invalid or out of range |
| 405 | Unsupported method, including POST, PUT, PATCH and DELETE |
| 403 | Existing session authentication can reject an unsafe request without a valid CSRF token before method dispatch |

DRF supplies HEAD and OPTIONS. Every view uses `AllowAny` and exposes only read handlers. No identity, winner, bidder details, permissions, bid history or administrator-only auction terms are serialized. Public product descriptions and JSON specifications are returned as entered and should contain only public information.

## Example JSON

The examples use illustrative IDs, dates and image names. They show a fixed-price grid item and two detail responses. To obtain the grid shape from either detail example, omit `description`, `specifications`, `updated_at`, `auction.starting_price`, `auction.reserve_price`, `auction.reserve_met` and `auction.minimum_increment`.

### Fixed price

```json
{
  "id": 1,
  "name": "Yamaha F310 Acoustic Guitar",
  "category": {"id": 1, "name": "String Instruments"},
  "image": "http://localhost:8000/media/products/yamaha-f310.jpg",
  "listing_type": "FIXED_PRICE",
  "price": "10000.00",
  "current_bid": null,
  "available_quantity": 5,
  "is_available": true,
  "can_purchase": true,
  "auction": null,
  "created_at": "2026-12-19T08:00:00Z"
}
```

### Auction with no accepted bids

```json
{
  "id": 2,
  "name": "Concert Violin",
  "category": {"id": 1, "name": "String Instruments"},
  "image": null,
  "listing_type": "AUCTION",
  "price": null,
  "current_bid": null,
  "available_quantity": 1,
  "is_available": true,
  "can_purchase": false,
  "auction": {
    "id": 7,
    "status": "ACTIVE",
    "start_time": "2026-12-21T10:00:00Z",
    "end_time": "2026-12-21T10:45:00Z",
    "current_price": "6500.00",
    "is_expired": false,
    "can_bid": true,
    "can_buy_now": false,
    "starting_price": "6500.00",
    "reserve_price": "7500.00",
    "reserve_met": false,
    "minimum_increment": "100.00"
  },
  "created_at": "2026-12-19T09:00:00Z",
  "description": "Full-size violin with bow and case.",
  "specifications": {"size": "4/4", "includes": ["bow", "case"]},
  "updated_at": "2026-12-20T07:00:00Z"
}
```

### Auction with Buy Now and an accepted bid

```json
{
  "id": 3,
  "name": "Casio CT-S300 Keyboard",
  "category": {"id": 3, "name": "Keyboard Instruments"},
  "image": "http://localhost:8000/media/products/casio-ct-s300.jpg",
  "listing_type": "AUCTION_BUY_NOW",
  "price": "14000.00",
  "current_bid": "8500.00",
  "available_quantity": 1,
  "is_available": true,
  "can_purchase": true,
  "auction": {
    "id": 8,
    "status": "ACTIVE",
    "start_time": "2026-12-21T10:00:00Z",
    "end_time": "2026-12-21T10:30:00Z",
    "current_price": "8500.00",
    "is_expired": false,
    "can_bid": true,
    "can_buy_now": true,
    "starting_price": "8000.00",
    "reserve_price": "10000.00",
    "reserve_met": false,
    "minimum_increment": "250.00"
  },
  "created_at": "2026-12-19T10:00:00Z",
  "description": "Portable keyboard with touch-sensitive keys.",
  "specifications": {"keys": 61, "touch_sensitive": true},
  "updated_at": "2026-12-19T10:00:00Z"
}
```

## Interpreting product state

- **Inventory.** Each `ProductUnit` represents one instrument. The shared checkout queryset starts with unsold units, excludes units reserved by an `AWAITING_PAYMENT` round and protects units linked to paid orders even after manual stock edits. `available_quantity` counts the remaining units. `is_available` means the count is positive. A cart entry does not reserve stock.
- **Grid visibility.** The grid requires stock. Fixed listings appear while any stock remains. Auction listings also need a scheduled or active round whose end is still in the future. This lets visitors discover scheduled auctions. Expired, cancelled, unsold, reserved and sold rounds remain accessible by product ID. A closed unsold instrument may still have stock.
- **Immediate purchase.** Use `can_purchase` for the fixed-price or Buy Now action. A hybrid requires stock, an active round, a server time inside the window and a current auction price strictly below the Buy Now price. Meeting or exceeding that price closes Buy Now while bidding may continue.
- **Bidding.** Use `auction.can_bid` for the listing's bidding window. A round must be active with stock, consistent bid history and `start_time <= now < end_time`. The server never activates, closes or extends a round on GET. An overdue scheduled or active round keeps its stored status and returns `is_expired: true` with both actions disabled. The worker determines the final result.
- **Money.** Decimal amounts are two-place strings. `price` means the fixed or Buy Now price and is null on a pure auction. The display price for **both** auction types is `auction.current_price`. It starts at the opening price. `current_bid` is the highest accepted amount and stays null until a bid exists, even when the first bid equals the opening price. A SQL `CASE` applies this display-price rule when sorting.
- **Images.** DRF builds an absolute URL using the request origin and Django storage. React can pass `product.image` straight to an image element's `src` and use a placeholder for null. Blank fields and missing local files both return null. Checking file existence costs one local storage lookup per populated image field. The existing debug media route serves `/media/` during development. Production needs a media server and the correct public request host and scheme.

## Implementation and trade-offs

The product queryset joins the category with `select_related`. An `Exists` condition can stop at the first sellable unit. A separate grouped count gives exact quantities without multiplying inventory rows by rounds or bids. The grid defers description, specifications and update time. It uses the existing one-unit auction rule and one-ongoing-round constraint. Detail queries prefer an ongoing round, then the newest created round, with ID breaking ties. Fixed listings ignore any earlier auctions.

After pagination, `in_bulk` fetches only the selected rounds. Two indexed scalar bid subqueries select highest and latest amounts without loading bid history. Comparing those amounts with the stored price mirrors the bidding service's consistency check. Product details include the reserve price and whether the highest accepted bid meets it. Winner identities remain private. Sorting reads the persisted deadline on each request, so an accepted late bid changes subsequent ordering.

These public flags describe the listing for an eligible customer. They do not authorize the visitor to transact. Separate reads allow a concurrent bid or sale to change state during a request, and page boundaries can move between requests. The existing write services recheck eligibility under lock. Bounded query counts do not guarantee constant execution time. Substring searches and computed sort keys can require scanning or sorting many rows on larger catalogues.

## Verification report

The implementation was verified with the project's existing virtual environment and Django's isolated PostgreSQL test database.

| Run | Passed | Failed | Errors | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Existing suite before implementation | 233 | 0 | 0 | 0 |
| `manage.py test catalogue.test_api` | 39 | 0 | 0 | 0 |
| `manage.py test` after implementation | 272 | 0 | 0 | 0 |

The complete run includes the existing session authentication, CSRF, admin, bid placement, auction lifecycle, checkout, payment, inventory and concurrency tests. The new tests cover the public contract, absent files, historical rounds, exact deadlines, anti-sniping, read-only access and privacy.

### Measured SQL queries

Anonymous requests include pagination and serialization. An authenticated session can add session and account reads.

| Request | Queries | Test coverage |
| --- | ---: | --- |
| Categories | 1 | Entire menu |
| Fixed-only page | 2 | 1 and 12 products |
| Page containing auctions | 3 | 1 auction and a mixed page of 12 products with multiple bids |
| Fixed detail | 1 | Single product |
| Auction detail | 2 | Single product with a bid |

The two grid queries count matches and fetch the page. An auction page adds one batch lookup. The 12-item mixed page stayed at three queries for all four sorts.

### Database and files

Django system checks found no issues. `makemigrations --check --dry-run` found no model changes, `migrate --check` succeeded and all 29 migrations were marked applied. No migrations were created or applied to development. Read-only before-and-after SHA-256 checksums matched for the contents of all 19 development tables and the paths and bytes of all four media files. All four product image requests returned 200 with bytes matching the original files.

### Changed files

| File | Change |
| --- | --- |
| `catalogue/queries.py` | New read queries, stock calculation, ordering and batch auction loading |
| `catalogue/serializers.py` | New parameter validation, public response fields and image handling |
| `catalogue/pagination.py` | New DRF page-size policy |
| `catalogue/urls.py` | New namespaced catalogue routes |
| `catalogue/test_api.py` | New PostgreSQL integration tests |
| `CATALOGUE_API.md` | New API reference and implementation report |
| `catalogue/views.py` | Replaced the placeholder with public read views |
| `config/urls.py` | Mounted catalogue routes under `/api/` |
| `orders/services.py` | Exposed the existing stock queryset and extracted the Buy Now predicate so checkout and catalogue use the same rules |

No model, settings, authentication route, auction lifecycle, dependency or frontend changes were required. Public bidding, bid history, cart, checkout and order history APIs remain outside this milestone. Product and stock changes continue through Django Admin.
