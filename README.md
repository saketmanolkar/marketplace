# Music Marketplace

A single-vendor shop for musical instruments. Buyers can purchase at a fixed price, compete in a timed auction, or use Buy Now while an auction is open. The store administrator manages inventory and acts as the seller. All prices are in Indian rupees and all payments are simulated.

[Setup](#setup) · [Live demo](#live-demo) · [Docker commands](#docker-commands) · [Architecture](#architecture) · [Data model](#data-model) · [Bidding](#concurrent-bidding) · [AI](#ai-features) · [API](#api-reference) · [Tests](#automated-testing) · [Trade-offs](#engineering-decisions-and-trade-offs)

## Features

- **Catalogue.** Search names, descriptions, tags and categories. Filter by instrument family, sort by price, newest or ending soon, and open a listing with its photo and specifications.
- **Accounts.** Register and sign in with email and password. Buyers have a cart, order history and a separate My Wins page. Staff permissions control the seller dashboard.
- **Seller dashboard.** Create and edit listings, upload photos, add stock, configure auction terms and reschedule eligible rounds in India Standard Time (IST). Listings with bids, winners, sales or order history are protected from deletion.
- **Live bidding.** Follow the highest bid, minimum next bid, reserve indicator, masked bid history and server-synchronized countdown. The winner can pay from the product page or My Wins.
- **AI assistance.** Staff can draft an editable listing from notes. Visitors can ask questions grounded in one product's published details.

## Setup

**You need Git, Docker Desktop and an internet connection for the first build.** Start Docker Desktop and wait for the engine to run. On Linux, Docker Engine with the Compose plugin also works. Docker supplies Python, Node.js and PostgreSQL.

### 1. Download the project

For a fresh installation, open Terminal (macOS or Linux) or PowerShell (Windows) and run these commands in order. If you already have the project and a `.env` file, open the project folder in your terminal and skip this block.

```sh
git clone --branch master https://github.com/saketmanolkar/marketplace.git
cd marketplace
cp .env.example .env
```

Stay in the `marketplace` folder for the remaining commands.

**The default settings are ready to use.** You can browse, bid and check out without an OpenAI key. To try both AI features during the timed demo, expand the instructions below before starting the app.

<details>
<summary>Optional — Enable the AI listing assistant and product Q&A</summary>

Open `.env` in a text editor. Find `OPENAI_API_KEY=` and paste your own key after the equals sign. Update the following lines to match the development setup, then save the file.

```dotenv
AI_PROVIDER=openai
OPENAI_MODEL=gpt-6-luna
AI_TIMEOUT=15
```

If your account lacks access to this model, use another model that supports the Responses API and strict structured outputs. Live requests may incur charges. Keep `.env` out of Git and screen recordings.

If the app is already running, apply the changes with `docker compose up -d`.

</details>

### 2. Start all four services

```sh
docker compose up -d --build
```

The first build may take a few minutes. Docker runs everything in the background. You can skip activating `.venv` and starting PostgreSQL, Django, Vite or the auction worker separately.

### 3. Check that the app is ready

```sh
docker compose ps
```

Look for these four services in the output. The **Status** column may show `Up` for a running service.

| Service | What it does | Expected status |
| --- | --- | --- |
| `db` | Stores the marketplace data in PostgreSQL | Up (healthy) |
| `backend` | Runs the Django REST APIs and Django Admin | Up (healthy) |
| `frontend` | Serves the React app through Nginx | Up |
| `auction-worker` | Opens and closes auctions automatically | Up |

If a service is still starting, wait a few seconds and run `docker compose ps` again. If it keeps restarting, [check the logs](#view-logs).

**First run only.** The backend automatically loads 30 products with photos, one administrator and two buyers into a fresh database. The demo auctions are scheduled to end **5, 7 and 9 minutes after the data loads**. Go straight to sign-in to try live bidding.

### 4. Get the demo logins and open the site

Run this in the same terminal to see the three email addresses, generated passwords and auction times. Keep the output private.

```sh
docker compose exec backend cat /var/lib/marketplace/seed-logins.txt
```

| Page | URL | What to try |
| --- | --- | --- |
| **Marketplace** | [localhost:8080](http://localhost:8080/) | Browse the catalogue and sign in as a buyer. |
| Seller dashboard | [localhost:8080/manage/products](http://localhost:8080/manage/products) | Sign in as the administrator to manage listings and stock. |
| Django Admin | [localhost:8080/admin/](http://localhost:8080/admin/) | Use the administrator account to inspect records. |
| Products API | [localhost:8001/api/products/](http://localhost:8001/api/products/) | Inspect product data directly from Django. |

For the **[two-buyer demo](#live-demo)**, sign in as the first buyer in a regular window and the second buyer in a private window.

<details>
<summary>Having trouble starting or signing in?</summary>

- **Docker cannot connect.** Check that Docker is running. Try `docker compose ps` again from the folder containing `docker-compose.yml`.
- **Port already in use.** The app needs ports `8080`, `8001` and `5434` available on your computer.
- **The page won't load.** Use [http://localhost:8080/](http://localhost:8080/). If the backend is unhealthy, inspect `docker compose logs --tail=50 db backend`.
- **The login report is missing or says “password from environment”.** An existing database keeps its original logins and may have no report. If you configured `SEED_ADMIN1_PASSWORD`, `SEED_BUYER1_PASSWORD` or `SEED_BUYER2_PASSWORD` before the first run, use those passwords.

</details>

## Live demo

A fresh [catalogue](catalogue/seed_data.py) has **30 products with photos** across string (8), percussion (8), keyboard (7) and wind (7) instruments. It contains 18 fixed-price listings, 6 auctions and 6 auctions with Buy Now. Select **Ending Soon** once bidding opens.

| Instrument | Starting price | Reserve | Increment | Buy Now | Initial end after seeding |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hindustani Concert Sitar | ₹14,000 | ₹18,000 | ₹500 | — | 5 min |
| Fender Stratocaster Electric Guitar | ₹35,000 | ₹46,000 | ₹1,000 | ₹62,000 | 7 min |
| Yamaha Alto Saxophone | ₹65,000 | ₹89,000 | ₹1,500 | — | 9 min |

1. [Sign in](http://localhost:8080/login) as different buyers in a regular and a private window. Search for “sitar” and open the same product in both.
2. Bid ₹18,000 as the first buyer. In the other window, watch the reserve indicator and highest bid update. Bid ₹18,500 as the second buyer. To observe a five-minute close, finish bidding before the last two minutes. To demonstrate an extension, submit a qualifying bid inside that window.
3. While waiting, add a fixed-price instrument to the [cart](http://localhost:8080/cart), confirm mock checkout and open [My Orders](http://localhost:8080/orders). A separate Buy Now purchase is available on the electric guitar while eligible.
4. At closing, compare the winner and losing bidder views. The winner can use **Pay Now** in [My Wins](http://localhost:8080/my-wins). A round with no qualifying bid ends unsold.
5. With AI configured, ask which playing tool the sitar uses. Check the answer against “Mizrab” in its specifications. In a separate staff session, try **Generate Listing** with a few facts about an instrument. Review the draft before saving.

## Docker commands

Run these commands from the `marketplace` folder containing `docker-compose.yml`.

### Seed the database manually (optional)

**Skip this step on a fresh installation.** The [backend initializer](docker/initialize.py) applies migrations at startup and loads sample data only when the database has no tables. To use normal auction times from the beginning, set `SEED_DEMO=0` in `.env` before the first startup.

Choose **one** command depending on what you need.

**Normal mode** fills gaps in the sample catalogue and accounts.

```sh
docker compose exec backend python manage.py seed_marketplace
```

**Demo mode** also schedules three eligible auctions to end within ten minutes, before any late-bid extensions.

```sh
docker compose exec backend python manage.py seed_marketplace --demo
```

The [seed command](catalogue/management/commands/seed_marketplace.py) preserves existing accounts and prints any new logins in the terminal. Demo mode needs three eligible sample auctions across both auction formats. If too few remain without bids or purchases, schedule a new auction in **Manage products**.

### View logs

Follow all four services in real time.

```sh
docker compose logs -f
```

To watch auction openings and closings only, follow the worker.

```sh
docker compose logs -f auction-worker
```

Press **Ctrl+C** to leave the log view. The containers keep running.

### Everyday commands

| Action | Command |
| --- | --- |
| Stop all services | `docker compose stop` |
| Start previously stopped services | `docker compose start` |
| Restart all services | `docker compose restart` |
| Apply changes to `.env` | `docker compose up -d` |
| Rebuild after code changes | `docker compose up -d --build` |
| Remove containers and keep the named volumes | `docker compose down` |
| Recreate the containers after `down` | `docker compose up -d` |
| Open the Django shell | `docker compose exec backend python manage.py shell` |
| Open a terminal inside the backend container | `docker compose exec backend sh` |

Auction deadlines continue while the app is stopped. Restarting preserves the existing auction schedule.

> **Data loss warning.** Only run `docker compose down -v` if you intend to delete the project's persistent volumes, including the database, uploaded photos and generated credentials.

## Architecture

### Technology stack

- **Backend** — [Python 3.13](Dockerfile), [Django 6.1, Django REST Framework, Gunicorn and psycopg](requirements.txt), PostgreSQL 19.
- **Frontend** — [Node.js 22](frontend/Dockerfile), [React 19, TypeScript and Vite](frontend/package.json), served by [Nginx](frontend/nginx.conf).
- **AI and testing** — OpenAI Python SDK, Pydantic, Django's test runner and Playwright.

### Request and storage paths

```mermaid
flowchart TD
    Browser["Browser · React and TypeScript"] -->|HTTP 8080| Nginx["frontend · Nginx"]
    Nginx -->|API and admin| Gunicorn["backend · Gunicorn"]
    Gunicorn --> Django["Django and DRF"]
    Django --> DB[("db · PostgreSQL 19")]
    Worker["auction-worker · Django command"] --> DB
    DB --> Data[("PostgreSQL volume")]
    Django --> Files[("Media and static volumes")]
    Nginx -->|Read only| Files
    Django --> State[("Signing key and seed report")]
    Worker -->|Read only| State
    Django -->|Optional| Provider["OpenAI Responses API"]
```

[Compose](docker-compose.yml) waits for PostgreSQL at `db:5432`. The [startup script](docker/backend-start.sh) prepares the signing key, initializes Django, collects static files and starts Gunicorn. The worker and Nginx wait for backend health. The worker uses the backend image with its own command. Only the API server receives AI credentials.

| Storage | Purpose |
| --- | --- |
| `postgres_data` and `db_credentials` | PostgreSQL cluster and fallback password generated when `DB_PASSWORD` is blank |
| `backend_media` and `backend_static` | Uploaded and seeded images, collected assets and Django Admin files, mounted read-only by Nginx |
| `backend_state` | Persistent signing key when `DJANGO_SECRET_KEY` is blank and the private seed report |

The frontend uses relative URLs. Nginx forwards cookies, host and protocol headers and serves the React shell for browser routes. Docker disables Django debug mode. Port `8001` exposes Gunicorn for direct API inspection and `5434` exposes PostgreSQL. Both bind to loopback.

## Data model

The diagram shows the ten application models. Django's framework tables are omitted. The AI app has no database tables.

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
    Product ||--o{ CartItem : "appears in"
    User ||--o{ Order : places
    Order ||--o{ OrderItem : contains
    ProductUnit ||--o{ OrderItem : "appears in"
    Auction o|--o{ OrderItem : "relates to"
```

| App | Models and constraints |
| --- | --- |
| [users](users/models.py) | **User** has a case-insensitive unique email, optional username and Django staff permissions. The store owns all listings. |
| [catalogue](catalogue/models.py) | **Category** is one of four fixed families. **Product** stores listing type, price, photo, description, JSON specifications and tags. **ProductUnit** tracks one physical instrument and its sold flag. |
| [auctions](auctions/models.py) | **Auction** holds a unit's terms, deadline, status, current price and optional winner. A conditional unique constraint permits at most one ongoing round per unit. **Bid** records the bidder, positive amount and timestamp. |
| [orders](orders/models.py) | **Cart** belongs to one buyer. **CartItem** stores a positive quantity and is unique per cart and product. **Order** records a payment attempt and total. **OrderItem** links one unit to its purchase price, purchase type and optional auction. |

## Concurrent bidding

The first bid must reach the starting price. After that, the minimum is the highest accepted bid plus the configured increment. The browser displays this value, but the [bid service](auctions/services.py) makes the decision.

1. Inside `transaction.atomic()`, Django locates the listing and locks rows with `select_for_update()` in the order **Product → ProductUnit → Auction**. It verifies the relationships again while taking the locks. The auction worker uses the same order.
2. After waiting, the service rechecks the buyer, unit, auction status and server time. It compares the latest and highest bids against the stored price and calculates the minimum from the locked state.
3. It writes the bid, current price and any extension in the same transaction. An error rolls back all three changes.

**Example.** Two buyers submit ₹18,500 when the highest bid is ₹18,000 and the increment is ₹500. The first transaction commits ₹18,500. The waiting transaction then sees a minimum of ₹19,000 and receives HTTP 409 with `below_minimum_bid` and the updated minimum. Only one ₹18,500 bid enters the history.

## Auction lifecycle

The [worker](auctions/management/commands/run_auction_worker.py) checks due rounds every second. The [product page](frontend/src/hooks/useAuctionPolling.ts) polls independently, using `server_time` to adjust the countdown and `end_time` to reflect extensions. It waits for each response before scheduling another request. If a round appears stuck, check `docker compose logs --tail=50 auction-worker`.

| State | Behavior |
| --- | --- |
| `SCHEDULED` | Visible before opening. The worker activates the round at its start time. |
| `ACTIVE` | Accepts bids until the exclusive deadline. Each accepted bid in the final two minutes adds two minutes to the existing deadline, including a bid exactly at the two-minute boundary. |
| `AWAITING_PAYMENT` | At closing, the worker locks the listing and checks the latest deadline. If the highest bid meets the visible reserve, the unit is reserved for that bidder. Other bidders see a loss. |
| `SOLD` | Successful winner payment or Buy Now checkout marks the unit sold. Only a competitive win has a winning bidder. |
| `UNSOLD` | No bid met the reserve. There is no winner or payment due. |
| `CANCELLED` | Bidding is closed. Staff can schedule a new round for an eligible unsold unit while retaining the previous round's history. |

The server rejects expired bids even if the worker has not yet updated the status. Bid history uses a keyed alias per bidder and auction. Staff can reschedule eligible rounds before the first bid. The dashboard requires a future start and a later end. Both times use IST (UTC+05:30).

## Inventory and checkout

Five identical guitars appear as one listing with five units. Auction listings have one unit. Available stock excludes sold units and units reserved for winners. Placing an item in a cart does not reserve it.

The [checkout service](orders/services.py) locks the buyer's cart and lines, then locks products, available units and relevant auction rows in a consistent order. It checks stock, prices and eligibility again. If two buyers request the last unit, the second checkout cannot allocate the sold unit after the first commits.

**Buy Now** adds one unit to the cart while the auction is active and its current price is below the Buy Now price. Checkout checks the deadline again before payment. **Auction wins** use a separate winner-only payment endpoint and leave the cart untouched.

Mock payment defaults to success. A paid order records each unit's purchase price, updates stock and clears purchased cart lines. A decline records a cancelled order without consuming stock. A winner can retry a declined payment. Buyers can inspect both outcomes in order history.

## AI features

Both features use the [provider interface](ai/providers/base.py) and [OpenAI Responses adapter](ai/providers/openai.py). The configured model is `gpt-6-luna`. `OPENAI_MODEL` selects another compatible model without a code change. `AI_PROVIDER` selects the adapter. OpenAI is the only adapter shipped.

- **Seller Listing Assistant.** The administrator submits notes. The model proposes a title, description, category, specifications and tags. The [prompt](ai/prompts.py) asks it to leave unsupported details empty. The seller can revise the draft before saving. The assistant cannot set prices, stock or auction terms.
- **Product Q&A.** The [service](ai/services.py) loads the selected product's name, category, description, filtered specifications and tags. It sends these facts and the question separately from trusted instructions. The model is asked to acknowledge missing information. The AI app stores no conversation history.

The adapter requests strict JSON Schema output. [Pydantic validation](ai/serializers.py) checks field types, categories, duplicate specification keys, tags and answer length. Sellers still need to verify the facts. Both endpoints have a five-requests-per-minute throttle. Timeouts, refusals, unavailable providers and malformed responses return controlled errors. The client leaves manual editing and shopping available. The SDK does not automatically retry.

## API reference

<details>
<summary>Session flow, endpoints and request examples</summary>

Use the frontend origin. Get `/api/auth/csrf/` first, retain the cookies and send the returned `csrf_token` as `X-CSRFToken` on POST, PATCH and DELETE. Refresh it after login because Django rotates the token. The [session client](frontend/src/api/auth.ts) handles this in React.

| Access | Methods and paths |
| --- | --- |
| Accounts | GET `/api/auth/csrf/` and `/api/auth/me/`. POST `/api/auth/register/`, `/api/auth/login/` and `/api/auth/logout/`. |
| Catalogue | GET `/api/categories/`, `/api/products/` and `/api/products/{id}/`. |
| Auctions | GET `/api/auctions/{id}/` and `/api/auctions/{id}/bids/`. Buyers POST to the same bids path with `{"amount":"18500.00"}`. |
| Buyer cart | GET or DELETE `/api/cart/`. POST `/api/cart/items/` with `{"product_id":1,"quantity":2}`. PATCH or DELETE `/api/cart/items/{id}/` using the line ID. |
| Buyer orders | POST `/api/checkout/` with `{}` or `expected_updated_at` from the cart. GET `/api/orders/` and `/api/orders/{id}/`. |
| Winner | GET `/api/auctions/my-wins/`. POST `{}` to `/api/auctions/{id}/pay/`. |
| Staff | GET or POST `/api/admin/products/`. PATCH or DELETE `/api/admin/products/{id}/`. POST `/api/admin/products/{id}/stock/` or `/api/admin/products/{id}/reschedule/`. |
| AI | Staff POST `product_information` to `/api/ai/generate-listing/`. Visitors POST `question` to `/api/ai/products/{id}/ask/`. |

Use JSON for ordinary requests and multipart forms for image uploads. Auction actions use the nested auction ID from the product response. Money uses decimal strings and timestamps use ISO 8601. Catalogue filters include `search`, `category`, `page`, `page_size` and `sort` (`newest`, `price`, `-price` or `ending_soon`).

```sh
curl 'http://localhost:8080/api/products/?search=guitar&sort=price&page=1'
```

</details>

## Engineering decisions and trade-offs

| Choice | Benefit and cost |
| --- | --- |
| Django and Django REST Framework | Shared models, migrations, permissions, serializers and admin speed up delivery. Business rules spanning several models still need explicit transaction boundaries. |
| PostgreSQL | Row locks and conditional unique constraints enforce auction and stock rules. Bids for a popular listing serialize and may queue. |
| React and TypeScript | Typed components share catalogue, cart and auction data. The client must still handle stale responses and server rejections. |
| One-second polling | Plain HTTP targets the two-second update goal without WebSocket connection management. More viewers mean more reads, and a slow network can exceed the target. |
| Django management-command worker | A single process can handle the scheduled transitions without Celery or Redis. It needs monitoring, and outages delay visible state changes. |
| Individual product units | Each sale identifies a physical instrument. Large inventories require more rows and more work to count availability. |
| Session authentication | Same-origin cookies work with Django's login and permissions. Writes require CSRF handling and sessions need a stable signing key. |
| Mock payments | Deterministic success and failure make checkout testable. A real gateway would require asynchronous confirmation and reconciliation outside database locks. |
| Docker Compose | One command starts the database, web services and worker. Local volumes simplify restarts but require separate backups. |

## Automated testing

The last regression run included targeted reruns after correcting a product response expectation and a browser image fixture.

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Django on isolated PostgreSQL | 330 | 0 | 0 |
| Playwright in Chrome | 25 | 0 | 0 |
| **Total** | **355** | **0** | **0** |

TypeScript, a clean Docker rebuild and isolated fresh-install verification passed. The fresh install checked migrations, seed counts, all 30 images, session login, CSRF, demo timing and restart behavior. The final regression checked AI fallback and excluded live OpenAI responses to avoid charges.

### Run the suites locally

The runtime image excludes Django tests. Use the source checkout with Python 3.13, PostgreSQL, Node.js 22, npm and Google Chrome. In `.env`, configure `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWORD` for a **dedicated local development database**. The example uses `localhost:5433`. The role needs permission to create Django's temporary test database. Leave the AI key blank for offline checks.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py test
```

Run the four required auction scenarios separately with

```sh
.venv/bin/python manage.py test \
  auctions.test_bid_placement.BidPlacementTests.test_minimum_increments_repeat_bids_and_immutable_history \
  auctions.test_api.PlaceBidAPITests.test_early_expired_and_closed_rounds \
  auctions.test_bid_placement.BidConcurrencyTests.test_identical_bids_only_one_succeeds \
  auctions.test_lifecycle.AntiSnipingTests
```

The [Playwright configuration](frontend/playwright.config.cts) targets Vite at `http://127.0.0.1:5173`. The verified Docker run used a temporary base URL for isolated Nginx. For the checked-in configuration, initialize a fresh development database and install the frontend dependencies.

```sh
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_marketplace --demo
(cd frontend && npm ci)
```

Start each process in a separate terminal from the repository root. Keep at least one product visible for the live catalogue tests.

| Process | Command |
| --- | --- |
| Django | `.venv/bin/python manage.py runserver 127.0.0.1:8000` |
| Worker | `.venv/bin/python manage.py run_auction_worker` |
| Vite | `cd frontend && npm run dev` |

Run the frontend checks from another terminal.

```sh
cd frontend
npm run typecheck
npm test
npm run build
```

## Known limitations

- The demo uses loopback HTTP and simulated payments. Shipping and production deployment are outside its scope.
- Unpaid wins reserve inventory until payment. There is no automated expiry or reassignment. Bidding is manual.
- Live AI needs internet access, credentials and an accessible model. A different provider requires implementing and registering an adapter. Grounding reduces the risk of unsupported answers but cannot eliminate it.

## What I would build with one more week

1. **Protect inventory after unpaid wins.** Add an explicit payment deadline and a worker transition that releases the unit. Test payment and expiry racing for the same unit.
2. **Measure auction behavior under load.** Track lock wait time, worker lag and bid-to-screen latency with simultaneous viewers. Use the results to decide whether server-sent events would justify replacing polling.
3. **Improve AI reliability.** Add provider contract tests and a small evaluation set covering missing specifications, unsupported claims and malformed output. Verify a second adapter against the same cases.

## Image credits

The seeded instruments use representative photos and illustrative prices. See [image sources, authors and licenses](catalogue/seed_images/CREDITS.md).
