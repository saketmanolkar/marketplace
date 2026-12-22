# Music Marketplace

A single-vendor shop for musical instruments. Buyers can purchase at a fixed price, bid in live auctions, or use Buy Now on eligible auctions. Store staff manage listings, stock and auction schedules. Payments are simulated and never move money.

[Quick start](#quick-start) · [Live demo](#live-demo) · [Architecture](#architecture) · [Auction rules](#auction-rules) · [API reference](#api-reference) · [Configuration](#configuration) · [Testing](#testing) · [Troubleshooting](#troubleshooting)

## Quick start

Install Docker with Docker Compose and start the Docker engine. From the repository root, run

```sh
docker compose up -d --build
docker compose ps
```

Open **[Music Marketplace](http://127.0.0.1:8080/)** once all four services are running and `db` and `backend` are healthy. A fresh installation needs no local Python, Node.js, PostgreSQL, database dump, uploaded media or OpenAI key. The first build needs internet access to download images and dependencies.

**The demo clock starts during seeding.** Retrieve the generated passwords and the three auction deadlines in a private terminal as soon as the backend is ready.

```sh
docker compose exec backend cat /var/lib/marketplace/seed-logins.txt
```

| Account | Email | Where to start |
| --- | --- | --- |
| Store administrator | `demo-admin1@example.test` | [Manage products](http://127.0.0.1:8080/manage/products) or [Django Admin](http://127.0.0.1:8080/admin/) |
| Buyer 1 | `demo-buyer1@example.test` | [Log in](http://127.0.0.1:8080/login) in a regular browser window |
| Buyer 2 | `demo-buyer2@example.test` | [Log in](http://127.0.0.1:8080/login) in a private window or a different browser |

The report contains credentials for accounts created on the first run. Keep it out of screenshots, recordings and Git. If you supplied passwords through the environment, use those values. An existing database keeps its original accounts and might have no seed report.

To stop and later resume the demo with the same data, run `docker compose stop` and `docker compose start`. Stopping containers does not pause auction deadlines. Avoid `docker compose down -v` because it deletes the project's persistent volumes.

## Live demo

A fresh database contains **30 products with photos** across string (8), percussion (8), keyboard (7) and wind (7) instruments. The catalogue has 18 fixed-price listings, 6 auctions and 6 auctions with Buy Now. The three short auctions open about 30 seconds after seeding. Select **Ending Soon** once bidding opens.

| Instrument | Starting price | Reserve | Increment | Buy Now | Ends after seeding |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hindustani Concert Sitar | ₹14,000 | ₹18,000 | ₹500 | — | 5 min |
| Fender Stratocaster Electric Guitar | ₹35,000 | ₹46,000 | ₹1,000 | ₹62,000 | 7 min |
| Yamaha Alto Saxophone | ₹65,000 | ₹89,000 | ₹1,500 | — | 9 min |

These are illustrative prices and initial deadlines. Late bids can extend the deadlines. The other seeded rounds are scheduled to start two hours after seeding.

### Try a two-buyer auction

1. Open the sitar in both buyer sessions. Have Buyer 1 bid **₹18,000** to meet the reserve. Check that the other window updates without a reload.
2. Have Buyer 2 bid **₹18,500**. Check the new highest bid and masked bid history. To see anti-sniping, place a valid higher bid in the last two minutes and watch the end time move forward.
3. Stop bidding and keep both pages open. At the deadline the worker selects the winner. Only the winner sees **Pay Now**. The other bidder sees a loss.
4. Pay from the product page or [My Wins](http://127.0.0.1:8080/my-wins). Check the receipt in [My Orders](http://127.0.0.1:8080/orders). Auction wins bypass the cart.

### Try the other purchase paths

- **Fixed price.** Choose an available quantity, add it to the [cart](http://127.0.0.1:8080/cart), and confirm mock checkout. Check the order and remaining stock.
- **Buy Now.** While the electric guitar auction is active and its current price is below ₹62,000, choose **Buy Now**. This adds one unit to the cart. Complete checkout before the auction ends or bidding reaches the Buy Now price. Successful checkout closes the round without creating a winning bid.
- **Reserve unmet.** Leave a round without a qualifying bid. It ends unsold even if a lower bid was accepted.
- **Inventory.** As the administrator, create a listing with one image, JSON specifications, tags and an initial quantity. Add stock to a fixed-price listing. Use **Reschedule** on an eligible auction to enter a new start and end in India Standard Time (IST, UTC+05:30). Bids lock the current schedule. Rescheduling an unsold or cancelled round creates a new round and preserves the old history. Deletion is blocked for listings with bids, winners, sales or order records.

### Run another short demo

On a development database, this optional command tops up missing demo data and looks for three eligible seeded rounds across both auction formats.

```sh
docker compose exec backend python manage.py seed_marketplace --demo
```

It can reuse imminent rounds or schedule other eligible ones. It cannot reset completed sales or reuse rounds with bids. If too few eligible rounds remain, use **Manage products** to schedule another auction. Restarting the application never automatically refreshes the demo.

## Architecture

| Compose service | Technology and responsibility | Host access |
| --- | --- | --- |
| `frontend` | React 19, TypeScript and Vite build served by Nginx. Serves browser routes, media and static assets, and proxies `/api/` and `/admin/`. | [127.0.0.1:8080](http://127.0.0.1:8080/) |
| `backend` | Python 3.13, Django, Django REST Framework and Gunicorn. Handles sessions, validation, business logic and database writes. | [127.0.0.1:8001/api/products/](http://127.0.0.1:8001/api/products/) |
| `auction-worker` | Uses the backend image to run `python manage.py run_auction_worker`. Checks for due transitions every second. | Internal only |
| `db` | PostgreSQL 19. Django connects to `db:5432` on the Compose network. | `127.0.0.1:5434` |

Use port **8080** for the application, including Django Admin. The browser sends same-origin requests, so cookies and CSRF checks work through Nginx. Direct navigation to a React route loads the app shell.

[Compose](docker-compose.yml) waits for PostgreSQL readiness. The [backend initializer](docker/initialize.py) checks for tables before applying migrations, then runs the [seed command](catalogue/management/commands/seed_marketplace.py) only for a fresh schema. The [startup script](docker/backend-start.sh) collects static files and launches Gunicorn. The worker and frontend wait for backend health.

Named volumes retain PostgreSQL data (`postgres_data`), the generated database password (`db_credentials`), uploaded images (`backend_media`), collected assets (`backend_static`), and the signing key and seed report (`backend_state`). Nginx mounts only media and static assets, both read-only.

### Database relationships

```mermaid
erDiagram
    Category ||--o{ Product : groups
    Product ||--o{ ProductUnit : contains
    ProductUnit ||--o{ Auction : "has rounds"
    Auction ||--o{ Bid : receives
    User ||--o{ Bid : places
    User o|--o{ Auction : wins
    User ||--o| Cart : owns
    Cart ||--o{ CartItem : contains
    Product ||--o{ CartItem : references
    User ||--o{ Order : places
    Order ||--o{ OrderItem : contains
    ProductUnit ||--o{ OrderItem : identifies
    Auction o|--o{ OrderItem : "relates to"
```

- [Users](users/models.py) sign in with a unique email and password. A username is optional. Staff privileges and Django permissions control management operations. Administrators cannot bid or shop.
- [Catalogue](catalogue/models.py) stores one listing per product and one physical instrument per unit. Five identical guitars appear as one listing with five units. Available stock excludes sold units and units reserved for auction winners. Sold-out and ended listings drop off the grid but remain accessible by direct link.
- [Auctions](auctions/models.py) use one physical unit per listing. A unit may have multiple historical rounds and at most one ongoing round. Each accepted bid belongs to a round and a buyer.
- [Orders](orders/models.py) store one cart per buyer on first use. A cart line holds a product and quantity. A paid order records the purchase price of each physical unit, preserving historical prices after listing edits.

## Auction rules

| Event | Server behavior |
| --- | --- |
| Opening | The worker moves `SCHEDULED` to `ACTIVE`. The server accepts bids from the start time up to, but excluding, the end time. |
| Minimum bid | The first bid must reach the starting price. Each subsequent bid must reach the highest accepted bid plus the minimum increment. |
| Simultaneous bids | The [bid service](auctions/services.py) locks the product, unit and auction rows inside a transaction. It rechecks eligibility, time and price after waiting. Of two identical valid bids, only one can be accepted. |
| Anti-sniping | An accepted bid with two minutes or less remaining adds two minutes to the existing deadline. Later bids can extend it again. Rejected bids never extend it. |
| Closing | The worker rechecks the deadline under lock. No bids or a highest bid below reserve gives `UNSOLD`. Meeting the reserve gives `AWAITING_PAYMENT` and reserves the unit for the winner. |
| Payment | Only the winner can pay for a competitive win. Success marks the round `SOLD`. A declined mock payment leaves the reservation available for retry. |

The [browser polling hook](frontend/src/hooks/useAuctionPolling.ts) targets one refresh per second and waits for each request to finish. It uses server time for countdowns. The UI shows the reserve amount, whether it has been met, and auction-specific bidder aliases. The signed-in viewer's result is `WON`, `LOST` or `null`. A successful bid confirms acceptance only. The worker determines the result at closing.

The [checkout service](orders/services.py) rechecks cart contents, available units, prices and Buy Now eligibility under database locks. Adding an item reserves no stock. Payments default to simulated success. The application does not collect card details.

## API reference

Use the same origin as the frontend. Keep trailing slashes on API paths. IDs in examples are illustrative. Use `product.id` for a listing, `product.auction.id` for bidding or payment, and the cart item's own ID to edit its quantity.

### Sessions

1. Call `GET /api/auth/csrf/`. Retain the cookie and send the returned `csrf_token` as `X-CSRFToken` on every POST, PATCH and DELETE, including login.
2. Send JSON to `POST /api/auth/login/` with `email` and `password`. Keep the session cookie and fetch a new CSRF token after login because Django rotates it.
3. Read the current account with `GET /api/auth/me/`. End the session with `POST /api/auth/logout/`.
4. To create a buyer, use `POST /api/auth/register/` with `first_name`, `last_name`, `email`, `password`, `confirm_password` and optional `username`. Registration and login are separate operations.

The [frontend session client](frontend/src/api/auth.ts) handles cookies and tokens. Monetary values use INR decimal strings. Timestamps use ISO 8601. Admin scheduling and auction displays use IST.

### Public catalogue and auctions

```sh
curl 'http://127.0.0.1:8080/api/categories/'
curl 'http://127.0.0.1:8080/api/products/?search=guitar&sort=price&page=1&page_size=12'
curl 'http://127.0.0.1:8080/api/products/?sort=ending_soon'
```

| GET endpoint | Response |
| --- | --- |
| `/api/categories/` | The four category IDs and display names |
| `/api/products/` | Visible listings with image, price, stock and auction summary |
| `/api/products/{id}/` | Full listing with description, JSON specifications, tags, update timestamp and auction terms |
| `/api/auctions/{id}/` | Server time, deadlines, prices, reserve status, bid count, minimum next bid, eligibility flags and viewer result |
| `/api/auctions/{id}/bids/` | Accepted bids, newest first, with masked bidder aliases |

Search matches names, descriptions, tags and category names. Pass `category` as an ID. Supported sorts are `newest` (default), `price`, `-price` and `ending_soon`. Price sorting uses the current auction price for auction listings. Paginated responses contain `count`, `next`, `previous` and `results`. Products default to 12 per page and histories to 20. Use `page` and `page_size` up to 50 records per page.

Before the first bid, `current_bid` is `null` and `current_price` is the starting price. Check `can_bid` and `can_buy_now` before offering either action. An expired round may still show `ACTIVE` briefly while the worker processes it.

### Buyer operations

| Method and endpoint | Request or result |
| --- | --- |
| GET / DELETE `/api/cart/` | Read or clear the signed-in buyer's cart |
| POST `/api/cart/items/` | `{"product_id":1,"quantity":2}` adds to the existing quantity |
| PATCH / DELETE `/api/cart/items/{id}/` | `{"quantity":1}` replaces the quantity. DELETE removes the line. |
| POST `/api/checkout/` | Send `{}` or supply `expected_updated_at` using the cart's exact `updated_at` value to detect intervening edits |
| GET `/api/orders/` and `/api/orders/{id}/` | Buyer order history and individual receipts |
| POST `/api/auctions/{id}/bids/` | `{"amount":"18500.00"}` returns the accepted bid and updated auction snapshot |
| GET `/api/auctions/my-wins/` | Competitive wins, winning prices, payment flags and associated order IDs |
| POST `/api/auctions/{id}/pay/` | Send `{}` to pay for a reserved win and create an order |

Send positive integer quantities. Use a decimal string with up to two fractional digits for bids. The API rejects fractional JSON numbers. The server derives the buyer from the session and the purchase price from the database.

For shopping and bidding, handle `400` for invalid inputs, `402` for a declined mock payment, `403` for access or CSRF failures, `404` for missing or inaccessible records, and `409` for state conflicts. On a conflict, refresh before retrying. For example, a competing bid may produce

```json
{
  "code": "below_minimum_bid",
  "detail": "The bid is below the current minimum.",
  "minimum_next_bid": "18500.00"
}
```

### Staff and AI operations

| Method and endpoint | Purpose |
| --- | --- |
| GET / POST `/api/admin/products/` | Read inventory and permissions or create a listing |
| PATCH / DELETE `/api/admin/products/{id}/` | Edit a listing or delete it if history permits |
| POST `/api/admin/products/{id}/stock/` | Append `quantity` units to a fixed-price listing |
| POST `/api/admin/products/{id}/reschedule/` | Supply `auction_id`, `start_time` and `end_time` to schedule a future round |
| POST `/api/ai/generate-listing/` | Staff submit `product_information` to generate editable suggestions |
| POST `/api/ai/products/{id}/ask/` | Any visitor can submit a `question` of up to 500 characters about the product |

Use `multipart/form-data` for image uploads. Send `name`, `category` (ID), `description`, `specifications` (JSON object), `tags` (JSON array), `image`, `initial_quantity` and `listing_type`. A `FIXED_PRICE` listing uses `price`. Both `AUCTION` and `AUCTION_BUY_NOW` require one unit, `starting_price`, `reserve_price`, `minimum_increment`, `start_time` and `end_time`. For the hybrid type, `price` is the Buy Now amount.

## Configuration

[.env.example](.env.example) lists the available settings. For overrides, copy it to `.env` in the repository root if that file does not already exist. Keep local secrets out of version control.

| Variable | Behavior |
| --- | --- |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Compose defaults to `marketplace_db` and `marketplace_user`. Leaving the password blank on a new cluster generates a persistent password. Keep the original credentials when reusing a database. |
| `DB_HOST`, `DB_PORT` | Local Django connection. Compose overrides these with `db` and `5432`. |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` | Docker generates a persistent signing key when blank and forces debug off. Local development defaults to debug on. |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_SECURE_COOKIES` | Defaults support loopback HTTP. Secure cookies require HTTPS. |
| `SEED_DEMO` | Defaults to `1`. Set to `0` before first startup for regular scheduling. |
| `SEED_ADMIN1_PASSWORD`, `SEED_BUYER1_PASSWORD`, `SEED_BUYER2_PASSWORD` | Optional initial passwords. Blank values generate individual passwords. Changing them later leaves existing accounts unchanged. |

### Optional AI assistance

The [provider selector](ai/services.py) reads `AI_PROVIDER`. The included adapter is `openai`. For live requests set `OPENAI_API_KEY` and `OPENAI_MODEL` to your own key and a model supporting structured outputs. `AI_TIMEOUT` defaults to 30 seconds. Apply changed settings with `docker compose up -d`. Live calls may incur charges.

Staff review the generated title, description, category, specifications and tags before saving. Product Q&A sends the question and selected descriptive product fields to the provider. With missing credentials or an unsupported provider, both endpoints return `503` with a user-facing message. Manual listing entry and shopping remain available.

## Local development

This alternative uses Python 3.13, PostgreSQL 19, Node.js 22 and npm. Create a dedicated development database and role. Configure the root `.env` with their credentials and the actual host and port. The example uses `localhost:5433`. Use a stable `DJANGO_SECRET_KEY` to keep sessions valid across local restarts.

From the repository root, install the dependencies and initialize the development database. The following shell commands assume macOS or Linux.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_marketplace --demo
(cd frontend && npm ci)
```

Save the newly generated credentials printed by the local seed command. Run each process in its own terminal from the repository root.

| Process | Command |
| --- | --- |
| Django | `.venv/bin/python manage.py runserver 127.0.0.1:8000` |
| Worker | `.venv/bin/python manage.py run_auction_worker` |
| Vite | `cd frontend && npm run dev` |

Open [127.0.0.1:5173](http://127.0.0.1:5173/). Vite proxies `/api/` and `/media/` to Django. Local Django Admin is at [127.0.0.1:8000/admin/](http://127.0.0.1:8000/admin/).

## Testing

Run the Django suite from the source checkout. The runtime image excludes test files. Use a dedicated PostgreSQL development role that can create a temporary test database. Django creates and removes `test_<DB_NAME>`. Keep the OpenAI key blank for offline checks.

```sh
.venv/bin/python manage.py test
```

To run just the required bidding scenarios, use

```sh
.venv/bin/python manage.py test \
  auctions.test_bid_placement.BidPlacementTests.test_minimum_increments_repeat_bids_and_immutable_history \
  auctions.test_api.PlaceBidAPITests.test_early_expired_and_closed_rounds \
  auctions.test_bid_placement.BidConcurrencyTests.test_identical_bids_only_one_succeeds \
  auctions.test_lifecycle.AntiSnipingTests
```

The concurrency tests use separate PostgreSQL connections. Checkout tests cover the last available unit, competing submissions, Buy Now versus bidding, and mock declines.

The [Playwright configuration](frontend/playwright.config.cts) uses installed Google Chrome and `http://127.0.0.1:5173`. Start the local processes above and keep at least one listing visible for the live catalogue checks. Run from a separate terminal.

```sh
cd frontend
npm run typecheck
npm test
npm run build
```

**Submission verification.** The regression run used isolated PostgreSQL and the rebuilt Nginx application with a temporary Playwright base URL. Across the full runs and two targeted reruns, all 330 Django tests and 25 Playwright tests passed with zero skips. TypeScript and the clean Docker build passed. AI fallback was checked without live provider calls.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Django shows a 404 at `/` | Open the frontend on port 8080 for Docker or 5173 for local development. Django serves the API and admin. |
| Startup fails | Check `docker compose ps` and `docker compose logs --tail=80 db backend`. Confirm ports 8080, 8001 and 5434 are free and credentials match the existing database. |
| The catalogue shows fewer than 30 products | Ended auctions and unavailable units leave the public grid. Check **Manage products** for the full inventory. |
| Bidding is unavailable or an auction appears stuck | Check the bidding window, buyer session and `docker compose logs --tail=50 auction-worker`. Confirm the worker is running. |
| A write returns 403 | Use one hostname consistently, keep cookies enabled and renew the CSRF token after login. Check account permissions. |

The submission is configured for local evaluation over loopback HTTP. Payments are simulated, auction updates use polling, and live AI requires separate credentials.

## Image credits

The demo uses bundled WebP photos. See [instrument image credits and licenses](catalogue/seed_images/CREDITS.md) for the original sources, authors and license terms.
