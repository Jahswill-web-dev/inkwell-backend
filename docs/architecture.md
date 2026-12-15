# Backend boundaries

The active foundation contains authentication, default workspaces, database sessions, health
checks, and shared HTTP errors. Modules own their routes, schemas, models, repositories, and
services. `app/api/router.py` registers module routers; `app/api/dependencies.py` resolves the
authenticated user for requests.

`app/modules/websites` stores workspace-scoped public website origins. `app/modules/seo` owns
the first read-only audit workflow: safe fetching, discovery, page checks, audit records, and API.
`app/workers/seo_audit.py` claims queued runs from PostgreSQL, records each page and finding,
and resumes abandoned runs after a timeout. It does not publish fixes. The shared AI layer in
`app/infrastructure/ai` routes named tasks to provider adapters, validates structured output, and
currently implements Oracle-hosted Qwen and OpenRouter adapters. The SEO audit worker optionally
uses it after crawling to create recommendations tied to observed findings or page fields. The
worker also recovers completed audits left with pending AI review. Content Autopilot,
GEO, Authority, non-AI integrations, approvals, and evaluations remain placeholders.

Historical Alembic migrations still create the retired clients, articles, interviews, and
consultant tables. No active routes use those tables. Their removal requires a separate data
migration and backup plan.
