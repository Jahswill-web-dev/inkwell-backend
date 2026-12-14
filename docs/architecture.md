# Backend boundaries

The active foundation contains authentication, default workspaces, database sessions, health
checks, and shared HTTP errors. Modules own their routes, schemas, models, repositories, and
services. `app/api/router.py` registers module routers; `app/api/dependencies.py` resolves the
authenticated user for requests.

SEO, Content Autopilot, GEO, and Authority have directory and contract placeholders only. Shared
businesses, knowledge, websites, integrations, approvals, runs, performance, runtime, workers,
and evaluations also await their first workflow. Build each feature in its owning module when
its behavior and evaluation are defined.

Historical Alembic migrations still create the retired clients, articles, interviews, and
consultant tables. No active routes use those tables. Their removal requires a separate data
migration and backup plan.
