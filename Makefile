# Thin wrappers around docker compose and uv. On Windows, either use Git Bash/WSL
# or run the underlying commands from README.md directly.

COMPOSE ?= docker compose
SVC ?= api
API_DIR ?= services/api
AN_DIR ?= services/analytics
NETWORK ?= cfa-kit_default
AN_TEST_URL ?= postgresql+asyncpg://analytics:analytics@postgres-analytics:5432/analytics

.PHONY: help up dev down clean ps logs build restart seed psql api-shell obs \
        migrate migration admin lock fmt lint type test test-analytics check \
        analytics-rebuild analytics-ro

help:
	@echo "up        build and start the whole stack (dev target + reload)"
	@echo "prod      start production-like: no bind mounts, no reload"
	@echo "down      stop containers, keep volumes"
	@echo "clean     stop containers and delete volumes (databases included)"
	@echo "ps        container status"
	@echo "logs      follow logs of all services"
	@echo "build     rebuild images without starting"
	@echo "restart   restart one service: make restart SVC=api"
	@echo "seed      load demo history into the databases"
	@echo "migrate   apply migrations (runs automatically before the api starts)"
	@echo "migration create a migration: make migration M=\"add wishlist\""
	@echo "admin     create/promote an admin: make admin ARGS=\"--email me@example.com\""
	@echo "psql      open psql in the shop database"
	@echo "api-shell shell inside the api container"
	@echo "obs       start with prometheus + grafana"
	@echo "--- backend without docker ---"
	@echo "lock      rewrite uv.lock for both services"
	@echo "fmt       ruff format (writes changes)"
	@echo "lint      ruff check"
	@echo "type      mypy app (api and analytics)"
	@echo "test      pytest inside the api container (needs a real Postgres)"
	@echo "test-analytics  build the analytics test target and run its suite"
	@echo "analytics-rebuild  replay the raw event log into the projections"
	@echo "analytics-ro    create/refresh the dashboard's read-only role"
	@echo "check     lint + type + test, the same gate CI runs"

up:
	$(COMPOSE) up -d --build

prod:
	$(COMPOSE) -f compose.yml up -d --build

obs:
	$(COMPOSE) --profile observability up -d --build

down:
	$(COMPOSE) down

clean:
	$(COMPOSE) down -v

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100

build:
	$(COMPOSE) build

restart:
	$(COMPOSE) restart $(SVC)

seed:
	$(COMPOSE) run --rm api python -m scripts.seed_demo

migrate:
	$(COMPOSE) run --rm migrate

migration:
	$(COMPOSE) run --rm --no-deps api alembic revision --autogenerate -m "$(M)"

admin:
	$(COMPOSE) run --rm api python -m scripts.create_admin $(ARGS)

psql:
	$(COMPOSE) exec postgres psql -U cfa -d cfa

api-shell:
	$(COMPOSE) exec api /bin/sh

lock:
	uv --directory $(API_DIR) lock
	uv --directory $(AN_DIR) lock

fmt:
	uv --directory $(API_DIR) run ruff format .
	uv --directory $(AN_DIR) run ruff format .

lint:
	uv --directory $(API_DIR) run ruff check .
	uv --directory $(AN_DIR) run ruff check .

type:
	uv --directory $(API_DIR) run mypy app
	uv --directory $(AN_DIR) run mypy app

test:
	$(COMPOSE) exec -T api python -m pytest $(ARGS)

test-analytics:
	docker build -f $(AN_DIR)/Dockerfile --target test -t cfa-kit/analytics:test $(AN_DIR)
	docker run --rm --network $(NETWORK) -e ANALYTICS_DATABASE_URL=$(AN_TEST_URL) \
		cfa-kit/analytics:test

analytics-rebuild:
	$(COMPOSE) exec -T analytics-worker python -m app.rebuild

analytics-ro:
	$(COMPOSE) exec -T postgres-analytics sh /docker-entrypoint-initdb.d/01-readonly.sh

check: lint type test
