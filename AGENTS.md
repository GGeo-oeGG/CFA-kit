# Working rules for this repository

This is a portfolio demo, not a product. The rules below exist so that the demo stays
honest: it should keep working on a fresh clone and it should not pretend to be more
than it is.

## Commands

```bash
docker compose up -d --build                  # full stack; auto-includes compose.override.yml
docker compose -f compose.yml up -d --build   # production-like: no mounts, no reload
docker compose logs -f api

docker compose up -d                          # applies migrations via the one-shot `migrate` service
make migration M="add wishlist"               # alembic revision --autogenerate
make migrate                                  # alembic upgrade head (also runs on every `up`)
make admin ARGS="--email ops@example.com"     # create or promote an admin
```

Backend without Docker:

```bash
cd services/api
uv sync                                       # installs into services/api/.venv
uv run uvicorn app.main:app --reload --root-path /api
```

Quality gates (run all four before a commit; CI runs the same):

```bash
cd services/api
uv run ruff format --check .
uv run ruff check .
uv run mypy app
```

`pytest` is the fourth gate, but it needs a real PostgreSQL — the suite derives
`<database>_test`, creates it and truncates it between tests. Run it inside the api
container; there is no SQLite fallback on purpose:

```bash
docker compose up -d
docker compose exec -T api python -m pytest -q
```

The analytics consumer has the same gates, plus its own test target:

```bash
cd services/analytics
uv run ruff format --check .
uv run ruff check .
uv run mypy app
make test-analytics                # build the test stage and run against postgres-analytics
make analytics-rebuild             # replay the raw log into the projections
make analytics-ro                  # create the dashboard's SELECT-only role on an existing volume
```

`mypy app` deliberately excludes `tests`: pointing it at both causes "Source file found
twice under different module names". Tests are typed by the same config when imported by
pytest, not by a separate mypy invocation.

Dependencies are managed with uv. `uv add <package>`, `uv lock`, and always commit
`uv.lock` — the image builds with `uv sync --frozen`.

## Non-negotiable invariants

1. **Outbox only.** Any state change that analytics cares about writes an `outbox` row
   in the same transaction as the change. Nothing is published to the broker from a
   request handler.
2. **Relay only, with confirms.** The API's outbox relay publishes committed rows;
   `published_at` is stamped only after RabbitMQ confirms. A failed publish bumps
   `attempts` and is retried, it never fails the request.
3. **At-least-once.** Consumers deduplicate on `event_id` and commit the dedupe row
   before acking. A handler that is not idempotent is a bug.
4. **Events are contracts.** Additive changes only inside a schema version. Renaming or
   removing a field means a new `schema_version` and a new file in `contracts/events/`.
5. **Money is integer minor units + ISO-4217 currency.** Never floats, never implicit
   currency. Timestamps are UTC and stored as `timestamptz`.
6. **Analytics cannot read the shop database.** Separate instance, separate credentials.
   The dashboard gets a read-only role.
7. **No secrets in the repository.** Defaults live in `.env.example`; anything real comes
   from the environment.
8. **Domains own their tables.** Cross-domain reads call the owning domain's public
   service functions; nothing queries another domain's tables. See
   `services/api/app/domains/README.md`.
9. **Projections are derived.** `events` is history; `orders_fact` and `order_items_fact`
   are upserts keyed by the business id, so a replay converges instead of doubling
   revenue. `make analytics-rebuild` must stay idempotent, and the dashboard never writes.

## Ask before touching

- `contracts/events/**` — this is the interface between two services.
- Migrations — always generated, never hand-edited.
- `uv.lock` — regenerate deliberately (`uv lock`), not as a side effect.
- Service topology in `compose.yml` — adding a container is an architecture change, and
  it belongs in the README table too.

## Definition of done

Formatting, lint, types and tests are green; container healthchecks still pass; the
roadmap in `README.md` reflects reality. If a feature is not finished, it is listed as
planned rather than described as working.

## Scope discipline

Deliberately out of scope: Kubernetes, Terraform, i18n, auth providers, an abstraction
layer over the broker "for later". The value of this repository is the event pipeline and
the operational story around it, not the number of technologies.
