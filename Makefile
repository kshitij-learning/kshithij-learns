.PHONY: check fmt openapi up down migrate smoke evidence

# Override where Compose is a standalone binary: make up COMPOSE=docker-compose
COMPOSE ?= docker compose

check:  ## everything CI runs before the image build
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest
	uv run python -m tools.openapi_snapshot check

fmt:
	uv run ruff format .
	uv run ruff check --fix .

openapi:  ## refresh openapi.json after an API change
	uv run python -m tools.openapi_snapshot write

up:
	$(COMPOSE) up --build --detach --wait

down:
	$(COMPOSE) down

migrate:  ## make migrate [TARGET="downgrade base"]; runs inside the image, as in Cloud Run
	$(COMPOSE) run --rm --build api python -m kshitij.db.migrate $(or $(TARGET),upgrade head)

smoke:  ## the running container serves its OpenAPI document
	curl --fail --silent --retry 15 --retry-all-errors --retry-delay 1 http://localhost:$(or $(API_PORT),8080)/openapi.json

evidence:  ## make evidence BRICK=B00 [BASE=origin/main]
	uv run python -m tools.evidence $(BRICK) --base $(or $(BASE),origin/main)
