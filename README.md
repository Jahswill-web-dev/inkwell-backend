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
and `evals` remain placeholders. See [architecture](docs/architecture.md).

## Shared AI integration

Feature modules call `AIService.generate` with an `AITask`, instructions, input, and a Pydantic
output schema. The service validates JSON output and returns the provider and model with the result.
Provider-specific HTTP code stays in `app/infrastructure/ai/providers`. Adapters support an
Oracle-hosted Qwen service, OpenRouter chat completions and the direct OpenAI Responses API.

For direct OpenAI SEO reviews set `OPENAI_API_KEY` (or `AI_OPENAI_API_KEY`),
`AI_ENABLED_TASKS=["seo_fix_recommendations"]` and
`AI_PROVIDER_OVERRIDES={"seo_fix_recommendations":"openai"}`. The default
`AI_OPENAI_MODEL=gpt-6-luna` uses structured output with reasoning effort set to none.
Set `AI_DEFAULT_PROVIDER=openai` to route all enabled tasks without overrides to OpenAI.
Direct requests use OpenAI billing and do not fall back to another provider.

AI calls are disabled by default. Configure `AI_QWEN_BASE_URL` (ending in `/v1`),
`AI_QWEN_MODEL`, and optionally `AI_QWEN_API_KEY` in the server's private environment. Set
`AI_ENABLED_TASKS=["seo_fix_recommendations"]` to opt in. For OpenRouter, set
`AI_OPENROUTER_API_KEY`, `AI_OPENROUTER_MODEL` (a model slug), and
`AI_DEFAULT_PROVIDER=openrouter`. `AI_PROVIDER_OVERRIDES={"seo_fix_recommendations":"openrouter"}`
can route a task separately. `AI_MODEL_OVERRIDES={"seo_fix_recommendations":"provider/other-model"}`
can select a different model for a task. The existing environment names `OPENROUTER_API_KEY`,
`OPENROUTER_MODEL_ID`, `OPENROUTER_MAX_OUTPUT_TOKENS`, and `AI_PROVIDER` are also accepted. Keep API
keys in the server's private environment. Changing these settings requires restarting the API and
worker containers. When enabled, the SEO audit worker sends bounded crawl observations and
rule-based findings to the selected model after crawling. The technical review returns up to ten fixes and ten opportunities, constrained by the output budget. Each cites observed evidence. The worker stores `ai_recommendation` and `ai_opportunity` separately from rule counts and records execution metadata in `seo_audit_runs.ai_reviews`. The audit response exposes
`ai_status` as `pending`, `reviewing`, `completed`, `failed`, `credits_required`, or `disabled`.
Completed audits left pending by an older worker are reviewed from saved page observations. An AI
failure leaves the rule-based audit results available. See [the prompt library](app/prompts/README.md) for active versions and evidence requirements. Run migrations and restart the API and worker before using v2.

After configuring a provider and enabling the task, check it from the server with
`uv run python -m app.infrastructure.ai.smoke`. This sends a short test prompt through the same
task routing and costs one inference request. An unavailable provider fails the task without
falling back to another provider. AI task logs contain routing, duration, and outcome, never prompts
or credentials. The OpenRouter adapter requests JSON mode; the shared service validates the result
against the task's Pydantic schema. The AI receives page URLs, HTTP status, metadata, headings,
canonical and robots directives, redirects, discovery sources, and rule findings. It does not
receive raw HTML. Only fetched pages can support a confirmed broken-link recommendation.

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

## SEO Growth Agent

See [tools, setup, evidence and example report](docs/growth-agent.md).

## Technical coverage

New audits run only the [15 essentials](app/prompts/seo/technical_audit/essentials.json).
The worker uses app/modules/seo/essentials.py and the seo.technical_essentials v3 prompt.
Only checks with observations can receive a suggestion. Empty audits skip the model call.
Historical [extended coverage](docs/technical-coverage.md) is inactive.
Run a new audit for a current report.
Run `uv sync --frozen`, `uv run playwright install --only-shell chromium`, then
`uv run alembic upgrade head` and restart the API and worker. The worker needs a
non-root environment supporting the Chromium sandbox. Docker installs the browser.
Browser replay uses captured HTML and up to SEO_ASSET_LIMIT (36 by default) same-origin
scripts, stylesheets and images. The replay uses offline contexts, disables service workers
and blocks uncaptured requests and WebSockets. Turn it off with SEO_BROWSER_ENABLED=false.
It cannot reproduce arbitrary third-party scripts or personalized sessions. The crawler still
limits pages to 20 and sitemap files to three. Link queries are preserved.

Optional Google sources are disabled without credentials. Configure server-side SEO_CRUX_KEY
and SEO_PAGESPEED_KEY for the corresponding enabled Google APIs. Setting them sends public
page URLs to those services. SEO_GSC_TOKENS maps Inkwell website UUIDs to short-lived read-only
Search Console OAuth access tokens. SEO_GSC_PROPERTIES maps those UUIDs to verified property
IDs, defaulting to the website origin plus slash. Renew access tokens externally. This does
not implement a user OAuth flow.

GET /api/v1/seo/audits/{run_id} includes checks with sampled counts, reasons and observations.
The technical JSON column preserves only the essential results. Raw HTML and response bodies are not persisted. Technical observations
can reach the AI as evidence. Availability and discovery depend on the sampled URLs.
