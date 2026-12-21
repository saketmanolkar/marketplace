# Customer REST API

Use the same origin as the [catalogue](CATALOGUE_API.md). In development, start Django with `.venv/bin/python manage.py runserver 127.0.0.1:8000` and use either Django directly or the existing Vite proxy at `http://127.0.0.1:5173/api/`. The auction worker remains responsible for opening and closing rounds. Browsing never runs the worker.

## Sessions and input

Only the two public GET operations below allow anonymous visitors. All other operations require a signed-in active customer. Staff and superusers can browse public data. Django obtains the customer from the session on every request. Owner-specific lookups start with that customer's cart, orders or wins.

1. Call `GET /api/auth/csrf/` and retain the cookie and the returned `csrf_token`.
2. Send the token as `X-CSRFToken` on `POST /api/auth/login/` with the existing email and password JSON contract.
3. Fetch the token again after login because Django rotates it. Keep cookies enabled and send the current token on every POST, PATCH and DELETE.
4. Send JSON with `Content-Type: application/json`. POST and PATCH reject unexpected keys. Use an empty object for a payment without a cart revision. DELETE needs no body.

All monetary outputs are decimal strings with two places. Timestamps use ISO 8601. Store the complete cart timestamp, including fractional seconds. The new routes send `Cache-Control` with `no-store`. Paginated responses have `count`, `next`, `previous` and `results`. Use `?page=2&page_size=20` or follow the returned links. The default is 20 records and the maximum is 50 for bids, orders and wins.

## Routes

The IDs below are illustrative. Use a cart **item** ID for edits and an **auction** ID from the catalogue's nested auction for bidding and payment.

| Method and route | Body | Successful response |
| --- | --- | --- |
| GET `/api/cart/` | — | 200 current cart, created on first access |
| POST `/api/cart/items/` | `{"product_id":1,"quantity":2}` | 201 current cart, including repeat additions |
| PATCH `/api/cart/items/{id}/` | `{"quantity":1}` | 200 current cart with replacement quantity |
| DELETE `/api/cart/items/{id}/` | — | 204 empty response |
| DELETE `/api/cart/` | — | 204 even when empty, retaining the cart |
| GET `/api/auctions/{id}/` | — | 200 auction state with the current viewer's result |
| GET `/api/auctions/{id}/bids/` | — | 200 public page of masked accepted bids |
| POST `/api/auctions/{id}/bids/` | `{"amount":"8750.00"}` | 201 accepted `bid` and updated `auction` |
| POST `/api/checkout/` | `{}` or `{"expected_updated_at":"2026-12-21T10:00:00.123456Z"}` | 201 paid `order` and `message` |
| GET `/api/orders/` | — | 200 page of the customer's order summaries |
| GET `/api/orders/{id}/` | — | 200 the customer's order and recorded items |
| GET `/api/auctions/my-wins/` | — | 200 page of the customer's competitive wins |
| POST `/api/auctions/{id}/pay/` | `{}` | 201 paid `order`, `auction` with ID and status, and `message` |

## Cart and checkout

```json
{
  "id": 1,
  "items": [{
    "id": 10,
    "product": {"id": 1, "name": "Guitar", "image": "/media/products/guitar.jpg", "listing_type": "FIXED_PRICE"},
    "quantity": 2,
    "unit_price": "500.00",
    "subtotal": "1000.00",
    "available_quantity": 2,
    "is_available": true,
    "can_purchase": true,
    "unavailability_reason": null
  }],
  "total_quantity": 2,
  "total_amount": "1000.00",
  "can_checkout": true,
  "updated_at": "2026-12-21T10:00:00.123456Z"
}
```

Product IDs and quantities are positive JSON integers. POST increments an existing line. PATCH replaces its quantity. The cart service reserves no stock. It reads current prices and counts units after excluding sales and winner reservations. A product may have some stock while the requested quantity is unavailable. Use `can_purchase` for each line and `can_checkout` for the whole cart. Keep stale lines visible for removal. The summary includes priced lines even when unavailable. A listing converted to auction-only has null unit price and subtotal.

Cart images use the service's storage URL or null. Order and win images use the catalogue image field with an absolute URL or null. Clients should support both URL forms and fall back on missing files.

Checkout purchases the entire cart. Send its last `updated_at` as `expected_updated_at` to detect intervening cart edits. This timestamp does not freeze product prices or reserve inventory. The service checks the current prices, stock and auction state again under lock. Buy Now uses the same flow with one hybrid instrument, an active bidding window and a current auction price strictly below the Buy Now price. Success closes that round without creating a bid or winner.

## Auction state and history

```json
{
  "id": 2,
  "product_id": 3,
  "listing_type": "AUCTION_BUY_NOW",
  "starting_price": "8000.00",
  "reserve_price": "10000.00",
  "reserve_met": false,
  "current_price": "8000.00",
  "current_bid": null,
  "minimum_increment": "250.00",
  "minimum_next_bid": "8000.00",
  "buy_now_price": "14000.00",
  "start_time": "2026-12-21T10:00:00Z",
  "end_time": "2026-12-21T10:30:00Z",
  "status": "ACTIVE",
  "is_expired": false,
  "can_bid": true,
  "can_buy_now": true,
  "bid_count": 0,
  "viewer_result": null,
  "server_time": "2026-12-21T10:15:00Z"
}
```

Both auction types expose `reserve_price`. The server sets `reserve_met` to true only when an accepted bid reaches or exceeds that amount.

After the worker awards the auction, `viewer_result` is `WON` for the winner and `LOST` for other bidders. These results persist after payment. Guests, nonparticipants and rounds without a winner receive `null`. The server derives the result from the session and never returns the winner's identity. Only the winner can pay from the product page or My Wins while the auction is `AWAITING_PAYMENT`.

Use `current_bid` to distinguish an opening price from an accepted bid. A first bid may equal the opening price. Once a bid exists, the minimum is the current price plus the increment. The numeric minimum describes the price rule even when bidding is closed. Always check `can_bid` and `can_buy_now`. An overdue scheduled or active auction retains its stored status with `is_expired` true and both actions disabled until the worker processes it.

Send a positive decimal string with at most ten whole digits and two fractional digits. Integer JSON numbers are also accepted. Fractional JSON numbers are rejected to avoid binary floating-point conversion. The placement service rechecks the account, history, deadline and minimum after locking. A qualifying bid in the final two minutes adds two minutes to the existing deadline. The response reads the state before releasing those locks, so its `bid` receipt and `auction` snapshot agree.

Receipts contain `id`, `amount` and `created_at`. Public history adds `bidder`, a keyed alias scoped to one auction. History uses descending creation time and ID. Aliases use Django's salted HMAC with an auction-specific input. Configure the same persistent `DJANGO_SECRET_KEY` on all instances for continuity. With the existing ephemeral development key, a server restart can change aliases and invalidate sessions. Raw bidder IDs, profiles and winner identities are excluded from public responses.

## Orders and wins

Receipts contain `id`, `status`, `payment_status`, `total_amount`, `created_at` and `paid_at`. Order history includes cancelled attempts, newest creation time and ID first, plus `item_count` and distinct `purchase_types`. Each order detail line has an ID, product ID/name/image, `purchase_type`, historical `purchase_price` and nullable `auction_id`. Each physical instrument has its own line. Product names and images can change while historical amounts remain fixed.

My Wins lists only rounds with the current customer as winner, ordered by descending end time and ID. Each row has `id`, `product_id`, `product_name`, `image`, `winning_price`, `end_time`, `status`, `payment_required`, `payment_completed` and the latest winner payment attempt's `order_id` or null. A failed attempt can have an order ID while payment is still required. The winner pays the final price directly, outside the cart. A successful payment marks the unit and auction sold. A decline keeps the reservation and allows another attempt.

## Errors and retries

```json
{"code":"below_minimum_bid","detail":"The bid is below the current minimum.","minimum_next_bid":"8750.00"}
```

| HTTP | Meaning and client action |
| --- | --- |
| 400 | `invalid_request` with field `errors` when available, invalid quantity or amount, or `buy_now_quantity` |
| 402 | `payment_failed` with a cancelled order and `payment_status: FAILED`. Winner payments also include the auction status. |
| 403 | `forbidden` for authentication, account eligibility or CSRF failure, or `not_winner` |
| 404 | Missing resource, another customer's cart item or order, or invalid history page |
| 405 | Unsupported method |
| 406 / 415 | Request JSON responses and use JSON request bodies |
| 409 | State conflict. Refresh the relevant resource and show the reason. Examples include `cart_changed`, `empty_cart`, `insufficient_stock`, `auction_only`, `buy_now_unavailable`, `auction_not_active`, `auction_not_started`, `auction_expired`, `below_starting_price`, `below_minimum_bid` and `not_awaiting_payment`. |
| 500 | Unexpected failure logged on the server. Inspect the latest cart, auction or order history before retrying. |

Use `code` for application decisions. The two minimum-price errors include the required amount observed under lock. An intervening bid may raise it again. A repeated addition increments quantity, so avoid automatically replaying writes after a lost response.

## Safe payment demonstration and verification

Normal development requests use the existing local deterministic mock with outcome `SUCCESS`. This records real application orders and inventory changes, with no financial transfer. The API never requests card details or accepts a payment outcome. To demonstrate both success and decline without changing development records, run the following from the repository root. Decline tests use Django's temporary `override_settings(MOCK_PAYMENT_OUTCOME="FAILURE")` inside the isolated test database.

```sh
.venv/bin/python manage.py test orders.test_checkout_api -v 2
.venv/bin/python manage.py test auctions.test_api orders.test_cart_api orders.test_checkout_api orders.test_order_api orders.test_api_concurrency
.venv/bin/python manage.py test
```

The API tests exercise real session cookies, token rotation and CSRF checks. Concurrent requests use separate PostgreSQL connections. They cover competing bids, expiration while blocked, last-unit checkout, duplicate submissions, Buy Now against bidding and repeated winner payments.

### Measured read queries

| Endpoint | SQL reads | Cases tested |
| --- | ---: | --- |
| Public auction state | 1 | 0, 1 and 51 bids |
| Public bid history | 3 | 1, 20 and 50 returned bids |
| Existing cart | 7 | 1 and 7 lines |
| Order history | 4 | 1 and 20 returned orders |
| Order detail | 4 | 3 physical instruments |
| My Wins | 4 | 1 and 2 wins |

Private counts include session and account reads. Cart counts exclude transaction control statements and initial cart creation. The service batches product, stock and auction reads. Auction polling uses indexed bid subqueries, a count and a stock existence check. Order history uses PostgreSQL aggregates. Detail lines are prefetched with their products. My Wins joins products and uses a subquery for the latest payment attempt. Query counts stay bounded while exact counts and large histories can still cost more database time.
