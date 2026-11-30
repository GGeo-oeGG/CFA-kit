**English** | [Русский](README.ru.md)

# CFA kit

**C**ontainer · **F**rontend · **A**PI — an event-driven shop: a small e-commerce system
shipped as nine containers, plus a separate analytics pipeline that is fed only by the
shop's own events.

## What this is about

CFA kit is a working e-commerce backend. A customer browses a catalogue, puts items in a
server-side cart, checks out (stock is reserved) and "pays". Every business event travels
through a message broker into a second database, where a dashboard turns it into a
checkout funnel, revenue, category and cohort numbers.

The point of the repository is the seam between the services, not the number of features.
It exists to show, in code that runs on a fresh clone:

- **service boundaries** — four domains inside one deployable API, each owning its tables;
- **no dual writes** — a transactional outbox instead of "save, then publish";
- **at-least-once delivery** — an idempotent consumer and projections that survive replay;
- **data isolation** — analytics runs on its own database with credentials that cannot
  read the shop;
- **derived data that can be rebuilt** — the raw event log is history, the facts are cache;
- **a demo that starts with one command** and can be filled with believable history.

It is not a production store: payment is mocked, the storefront is deliberately thin, and
Kubernetes, Terraform and i18n are out of scope. The value is the event pipeline and the
operational story around it.

## What it solves (with caveats)

1. **Routing and a single entry point**
   - nginx proxies `/` to the frontend, `/api/` to the API and `/dash/` to the dashboard; `/healthz` is also available (`infra/nginx`, `compose.yml`).

2. **Users and access**
   - Registration, login with a JWT issued.
   - Passwords are hashed; the user's role is re-read from the database on authenticated requests.
   - Admin catalogue operations are role-guarded; promotion to admin is a separate CLI script, not an HTTP endpoint.

3. **Product catalogue**
   - Products store slug, name, description, category, price in minor units, currency, stock and visibility.
   - Public paginated list with category filter/search and lookup by slug.
   - Admin create/update.
   - For authenticated users a product view is recorded as the domain event `product.viewed`.

4. **Server-side cart**
   - The cart belongs to a user; lines are added, changed and removed through the API.
   - Product availability is checked; a cart cannot mix currencies.
   - Prices and totals on read come from current catalogue data.

5. **Checkout and payment**
   - Checkout creates an order as a snapshot (item name, category and price are copied), reserves stock with row locks and clears the cart.
   - Payment moves the order to `paid`. No external payment integration is visible in the code — it is a status change in the system.
   - An order is visible to its owner or an admin; someone else's order returns 404. Paying twice is rejected with a conflict.

6. **Event delivery**
   - The system records important shop actions: registration, product views, cart additions, order creation and payment.
   - Those events are passed to RabbitMQ for further processing.

7. **Analytics processing**
   - A separate worker consumes shop events and stores them in the other analytics database.
   - Reports are built from them; when needed, report data can be rebuilt from the event history.

8. **Analytics dashboard**
   - Shows summary metrics for the shop: the action funnel, revenue, category metrics, repeat purchases and recent orders.

9. **Operational scenarios**
   - Database preparation at startup, generation of users and order history through the real services.
   - Admin creation via a service command.
   - Filling the system with demo data to verify that it works.

## Stack by service

| Service | Stack | Responsibility | From the host |
| --- | --- | --- | --- |
| `edge` | nginx 1.27 | single entry point, path routing | `:8080` |
| `frontend` | Next.js (App Router, standalone) | storefront, SSR | via `edge` |
| `api` | FastAPI, SQLAlchemy 2.0 async, Alembic, Pydantic v2, Python 3.12 | users, auth, catalogue, cart, orders, outbox | via `edge`, plus `127.0.0.1:8000` for debugging |
| `postgres` | PostgreSQL 17 | transactional store of the shop | not published |
| `rabbitmq` | RabbitMQ 4 (management) | event bus, quorum queue, DLQ | `127.0.0.1:15672` |
| `analytics-worker` | Python 3.12, aio-pika | consume, deduplicate, project | no |
| `analytics-dashboard` | Streamlit, psycopg | funnel, revenue, categories, cohorts | via `edge` (`/dash/`) |
| `postgres-analytics` | PostgreSQL 17 | raw events and fact tables | not published |
| `migrate` | Alembic in the api image | one-shot schema step | no |

### `edge` — nginx

One origin for the browser means no CORS and no reason to publish anything else: `/` goes
to the frontend, `/api` to FastAPI, `/dash/` to Streamlit. It is an **edge proxy**, not an
API gateway — no rate limiting, auth offloading or service discovery.

### `frontend` — Next.js

Server components reach the API over the Docker network (`API_INTERNAL_URL`), the browser
uses `/api` through the edge — two variables, because `localhost` means different things
inside a container and in a browser. `output: "standalone"` keeps the runtime image small
and makes the frontend a real separate deployment rather than files served by nginx.

### `api` — FastAPI

Async SQLAlchemy 2.0 over asyncpg gives explicit transactions, which is what the outbox
needs; Pydantic v2 validates requests and event payloads with one model layer; Alembic owns
the schema. Code is split by domain (`auth`, `catalog`, `cart`, `orders`): a domain may call
another domain's public service functions, never query its tables. The outbox relay is a
lifespan background task, so the process that commits an event is the process that
publishes it.

### `postgres` — PostgreSQL 17

Chosen for the features the pipeline actually uses: JSONB payloads, a partial index on
`published_at IS NULL`, and `SELECT ... FOR UPDATE SKIP LOCKED` for the relay and stock
reservation. A database without them would turn the core of the demo into workarounds.

### `rabbitmq` — RabbitMQ 4

Publisher confirms make "the event is out" a fact the relay can act on, quorum queues
survive a broker restart, and a dead-letter exchange keeps a poison message visible instead
of losing it. The management UI is also the demo's observability: queue depth and DLQ size
are one click away.

### `analytics-worker` — Python + aio-pika

A consumer is a loop, not a web app: no framework, one dependency, and the same language as
the API. It declares its own topology (exchange binding, queue arguments, DLX), because the
queue and its retry policy belong to the consumer — analytics can change them without a
shop deploy.

### `analytics-dashboard` — Streamlit

A dashboard in a day, and the metrics stay reviewable: every number is one `.sql`
file in `queries/`, not a Python expression spread across widgets. There is no JS build to
maintain for a demo UI, and Streamlit's rerun model maps directly onto "read the facts
again".

### `postgres-analytics` — PostgreSQL 17

A second instance, not a second schema: analytics needs aggregates, not password hashes, so
it gets its own credentials and its own volume. Plain PostgreSQL is enough because
projections are derived state — rebuilding them from `events` is a supported operation, so
no warehouse is required.

### `migrate` — one-shot Alembic

The schema is a deploy step, not an import side effect. Running `alembic upgrade head` in a
container that exits, with `depends_on: service_completed_successfully`, fails fast: a
broken migration stops the API from starting instead of letting it serve against a
half-old schema. It uses the API image, so migrations see the same code and dependencies.

## Service interaction

![Service interaction: request path, outbox, broker, analytics](docs/diagrams/services.svg)

1. **Request path** (cyan): the browser talks to `edge` only; `edge` routes to the
   frontend, the API or the dashboard.
2. **Write path**: a state change and its event are one transaction in `postgres (shop)` —
   the API inserts the domain rows and the `outbox` row together.
3. **Event path** (violet): the relay picks unpublished rows with `SKIP LOCKED`, publishes
   them to RabbitMQ, and stamps `published_at` only after a publisher confirm. The worker
   consumes at-least-once, deduplicates on `event_id`, and writes the raw log and the
   projection in one transaction before acking.
4. **Read path**: the dashboard runs `SELECT` as `analytics_ro`; the worker keeps the
   owning role.

The important arrow is the one that does **not** exist: there is no path from analytics to
the shop database. Different instance, different credentials, different volume — the worker
can only see what was published as an event.

The same flow as a sequence diagram, plus a container-by-container access table, is in
[`docs/architecture.md`](docs/architecture.md).

## Container topology

![Container topology: nine containers, one network, three published ports](docs/diagrams/containers.svg)

- **One bridge network.** Containers address each other by service name (`api`, `postgres`,
  `rabbitmq`); only `edge` is published on all interfaces.
- **Three published ports.** `0.0.0.0:8080` → edge, `127.0.0.1:8000` → API (debugging),
  `127.0.0.1:15672` → RabbitMQ management. The databases are not published at all.
- **Three named volumes.** `pgdata`, `analytics_pgdata`, `rabbitmq_data`.
  `docker compose down` keeps them; `down -v` is the only thing that erases data.
- **One-shot `migrate`.** Applies migrations and exits; the API waits for that exit.
- **Optional profile.** `--profile observability` adds Prometheus and Grafana; nothing else
  depends on them.

## Run it

Prerequisites: Docker Desktop with Compose v2 and git. Python and Node run inside
containers, so nothing else is needed.

```bash
git clone https://github.com/GGeo-oeGG/CFA-kit.git CFA-kit
cd CFA-kit
cp .env.example .env      # Windows PowerShell: Copy-Item .env.example .env
docker compose up -d --build
```

First build takes a few minutes. `compose up` also starts the one-shot `migrate` service and
waits for it before the API; re-running `compose up` applies new migrations and is a no-op
when there are none. The stack is ready when `docker compose ps` shows the long-running
services as healthy.

Fill the dashboard with three months of history (about 10 minutes; the seed goes through the
real services, so Argon2 hashing dominates):

```bash
docker compose run --rm api python -m scripts.seed_demo

# Git Bash / WSL: make seed
# a longer story: docker compose run --rm api python -m scripts.seed_demo --months 6 --users 800 --orders 3000
```

The seed creates 400 customers and 1 200 paid orders, spreads them over weekdays and
weekends, gives ~10% of buyers an unpaid order and ~30% of non-buyers an abandoned cart, and
refuses to run twice on the same database. Expect the funnel to read
`400 → 293 → 240 → 216` and revenue `76 879 EUR` with the default seed. Give the relay a
minute after the script ends: it publishes in `occurred_at` order.

Create an admin (no HTTP endpoint grants the role, by design):

```bash
docker compose run --rm -e ADMIN_PASSWORD=admin-demo-password api \
  python -m scripts.create_admin --email ops@example.com
```

Rebuild the projections at any time; the command is idempotent:

```bash
make analytics-rebuild
# docker compose exec -T analytics-worker python -m app.rebuild
```

Stop and clean up:

```bash
docker compose down            # keep data
docker compose down -v         # wipe both databases and broker state
```

`make` targets are thin wrappers for Git Bash/WSL; every one is a single compose, docker or
`uv` command listed in the [`Makefile`](Makefile). On Windows, PowerShell works for compose
itself — only `make` needs Git Bash.

## What is available after startup

| URL | What |
| --- | --- |
| <http://localhost:8080> | storefront |
| <http://localhost:8080/dash/> | analytics dashboard (funnel, revenue, categories, cohorts) |
| <http://localhost:8080/api/docs> | OpenAPI / Swagger UI |
| <http://localhost:8080/api/health> | API liveness |
| <http://localhost:8080/api/ready> | API readiness: database, broker, outbox backlog |
| <http://localhost:15672> | RabbitMQ management UI |

Credentials and demo accounts:

| Account | Where | Login |
| --- | --- | --- |
| seeded customers | storefront | `seed-0001@example.com` … `seed-0400@example.com`, password `seed-demo-password` |
| admin | storefront, `/api/docs` | the address you pass to `create_admin` |
| RabbitMQ management | `:15672` | `cfa` / `cfa` (the shop's user accounts do not work there) |

Port 8080 is used instead of 80 so the stack does not fight with anything already bound on
the host. If 8080 is taken, set `EDGE_PORT` in `.env` and shift the URLs above; the API's
debug port is `API_DEBUG_PORT` (8000 by default) and is loopback-only.

## Local run screenshots

Captured from a running stack with the default demo seed (ports may differ if you set `EDGE_PORT`).

| Backend — API docs | Storefront |
| --- | --- |
| ![Swagger UI for the CFA kit API](docs/screenshots/backend.png) | ![CFA kit storefront](docs/screenshots/frontend.png) |

| Analytics dashboard | RabbitMQ management |
| --- | --- |
| ![Analytics dashboard with the funnel and revenue](docs/screenshots/dashboard.png) | ![RabbitMQ queues view](docs/screenshots/rabbitmq.png) |

| Running containers |
| --- |
| ![PowerShell showing docker compose ps with healthy containers](docs/screenshots/containers.png) |

## License

MIT — see [`LICENSE`](LICENSE).
