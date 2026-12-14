# Inkwell Backend

FastAPI and PostgreSQL foundation for Inkwell's organic growth platform.

## Active API

- `GET /health` and `GET /ready`
- `POST /api/v1/auth/register`, `/login`, `/refresh`, and `/logout`
- `GET /api/v1/auth/me`
- `GET /api/v1/workspaces/current`
- `POST /api/v1/websites` and `GET /api/v1/websites`
- `POST /api/v1/seo/websites/{website_id}/audits`
- `GET /api/v1/seo/websites/{website_id}/audits` and `GET /api/v1/seo/audits/{run_id}`

Registration accepts `email`, `username`, and `password`, creates a default workspace, and makes
the new user its owner. The former clients, articles, consultant, and interview APIs are retired.
Their historical database tables remain until a separate data migration is reviewed.

## Layout

`app/modules` owns domain code. `app/api` connects module routers and request dependencies.
`app/infrastructure` owns database and provider integration code. The SEO module owns a bounded,
read-only audit workflow, and `app/workers/main.py` processes queued audits. Other growth pillars,
shared integrations, and `evals` remain placeholders. See [architecture](docs/architecture.md).

## Local development

```powershell
uv sync --frozen
Copy-Item .env.example .env
docker compose up -d postgres
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
# In a second terminal, with the same environment:
uv run python -m app.workers.main
```

Replace the example `JWT_SECRET_KEY` in `.env` with a private value of at least 32 characters.

## First SEO audit

Authenticated users add a public website URL and queue a run with up to 20 pages. The worker
checks the exact host entered, follows same-host redirects, respects `robots.txt`, and discovers
pages through links and up to three sitemap files. It stores page observations and findings for
later review. Audit requests return immediately; poll the detail endpoint for progress.

The first audit is read-only and does not verify ownership or edit the site. Enter the site's final
host (`www` or bare domain) if its initial URL redirects to another host. Pages that cannot be
checked are reported as such. Findings describe observable signals, not Google's indexing decision.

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
