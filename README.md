# Inkwell Backend

FastAPI and PostgreSQL foundation for Inkwell's organic growth platform.

## Active API

- `GET /health` and `GET /ready`
- `POST /api/v1/auth/register`, `/login`, `/refresh`, and `/logout`
- `GET /api/v1/auth/me`
- `GET /api/v1/workspaces/current`

Registration accepts `email`, `username`, and `password`, creates a default workspace, and makes
the new user its owner. The former clients, articles, consultant, and interview APIs are retired.
Their historical database tables remain until a separate data migration is reviewed.

## Layout

`app/modules` owns domain code. `app/api` connects module routers and request dependencies.
`app/infrastructure` owns database and provider integration code. `app/runtime`, `app/workers`,
`evals`, and the four growth pillars are scaffolded for future implementation. Placeholder modules
contain no active workflows. See [architecture](docs/architecture.md).

## Local development

```powershell
uv sync --frozen
Copy-Item .env.example .env
docker compose up -d postgres
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

Replace the example `JWT_SECRET_KEY` in `.env` with a private value of at least 32 characters.

## Tests

```powershell
docker compose --profile test up -d postgres-test
uv run pytest
docker compose --profile test stop postgres-test
uv run ruff check app tests alembic/env.py
uv run mypy app tests
```

The test database uses port 5433. Legacy migrations remain in `alembic/versions`; do not
autogenerate a schema change that drops their tables until the data cleanup is planned.
