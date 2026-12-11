# Inkwell Backend

Inkwell Backend is an asynchronous REST API built with FastAPI and PostgreSQL. The project is
organized into small, domain-focused modules so that API routes, business logic, database access,
validation, and infrastructure concerns remain separate as the application grows.

## Backend restructure: authentication and workspaces

On the pivot branch, registration accepts only `email`, `username`, and `password`, and creates
one default workspace with an `owner` membership. Extra registration fields, including the retired
`experience` choice, return `422`. Registration no longer depends on the consultant feature flag.
Registration, login, and `/api/v1/auth/me` return public identity fields without `preferred_experience`.
`GET /api/v1/workspaces/current` returns the authenticated user's default workspace; it has no
experience selector. Legacy database columns and the remaining product modules are retained until
their respective cleanup groups. The frontend must adopt this revised authentication contract.

## Experiences

- **Content marketing:** clients, source collection, briefs, outlines, section drafting, and review.
- **Consultant:** personal workspace, live or typed self-interview, automatic full-article drafting
  based on the current interview, and explicit revision proposals.

One account can enable both experiences. Consultant articles and interviews remain private to their
owner, separate from marketing workspace membership. Existing accounts and articles default to marketing.

See [Consultant API reference](#consultant-api-reference) for endpoints and payloads,
[Consultant setup](#consultant-setup) for the worker, and [rollout guidance](CONSULTANT_ROLLOUT.md).

## Tech Stack

- Python 3.12+
- FastAPI and Uvicorn
- PostgreSQL 17
- SQLAlchemy 2 with async psycopg
- Alembic database migrations
- Pydantic and pydantic-settings
- OpenRouter with DeepSeek, or Gemini on Vertex AI for marketing generation
- OpenAI Responses for consultant writing and OpenAI live audio for consultant interviews
- Argon2 password hashing with pwdlib
- JWT authentication with PyJWT
- uv for dependency and virtual-environment management
- Pytest, Ruff, and mypy for testing and code quality
- Docker Compose for local PostgreSQL services

## Project Structure

```text
inkwell-backend/
|-- alembic/                  # Database migration environment
|   |-- versions/             # Versioned schema migrations
|   |-- env.py                # Alembic runtime configuration
|   `-- script.py.mako        # Migration file template
|-- app/
|   |-- api/                  # HTTP endpoints and routers
|   |   |-- health.py         # Health and database-readiness endpoints
|   |   `-- v1/               # Version 1 API routes
|   |-- core/                 # Settings, security, and shared exceptions
|   |-- db/                   # Database engine, sessions, models, and repositories
|   |   |-- models/           # SQLAlchemy database models
|   |   `-- repositories/     # Domain-specific database queries
|   |-- prompts/              # AI prompt definitions
|   |-- schemas/              # Pydantic request and response models
|   |-- services/             # Application and business logic
|   |-- tests/                # Unit and PostgreSQL integration tests
|   |-- workers/              # Background job entry points
|   `-- main.py               # FastAPI application factory and entry point
|-- .env.example              # Example environment configuration
|-- alembic.ini               # Alembic configuration
|-- docker-compose.yml        # Development and test PostgreSQL services
|-- pyproject.toml            # Dependencies and tool configuration
`-- uv.lock                   # Locked dependency versions
```

## Prerequisites

Install the following tools before starting:

- Python 3.12 or 3.13
- [uv](https://docs.astral.sh/uv/)
- Docker Desktop or Docker Engine with Docker Compose

## Getting Started

### 1. Install dependencies

From the project root, run:

```powershell
uv sync
```

### 2. Configure the environment

Create a local `.env` file from the example:

```powershell
Copy-Item .env.example .env
```

Replace `JWT_SECRET_KEY` in `.env` with a private random value containing at least 32 characters.
Do not commit the `.env` file.

### 3. Configure an AI provider

The marketing generation backend supports OpenRouter and Vertex AI. `AI_PROVIDER` selects between
those providers; there is no automatic fallback between them. Consultant writing and live interviews
use separate OpenAI settings described under [Consultant setup](#consultant-setup).

#### OpenRouter

Create an OpenRouter API key and configure:

```env
AI_PROVIDER=openrouter
OPENROUTER_API_KEY=your-openrouter-api-key
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_MODEL_ID=deepseek/deepseek-v4-pro-0813
OPENROUTER_REQUEST_TIMEOUT_SECONDS=60
OPENROUTER_MAX_OUTPUT_TOKENS=4096
OPENROUTER_DATA_COLLECTION=deny
OPENROUTER_ALLOW_FALLBACKS=true
```

The API key stays server-side and must not be committed. OpenRouter may fail over among eligible
providers serving the configured model, but it does not switch models or fall back to Vertex.
`OPENROUTER_DATA_COLLECTION=deny` excludes upstream providers that may retain prompts for training,
and required-parameter routing ensures the selected endpoint supports JSON response formatting.

DeepSeek V4 Pro returns JSON without enforcing the supplied JSON Schema. The backend therefore
validates every response with Pydantic and makes one repair request before returning a generation
failure.

#### Vertex AI

Vertex requires a Google Cloud project with billing and the Vertex AI API enabled. Install
the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), then run:

```powershell
gcloud init
gcloud config set project YOUR_PROJECT_ID
gcloud services enable aiplatform.googleapis.com --project=YOUR_PROJECT_ID
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
```

The authenticated developer or runtime service account needs the Vertex AI User
(`roles/aiplatform.user`) role. An administrator can grant it to a developer with:

```powershell
gcloud projects add-iam-policy-binding YOUR_PROJECT_ID `
  --member="user:YOUR_EMAIL" `
  --role="roles/aiplatform.user"
```

Configure the backend in `.env`:

```env
AI_PROVIDER=vertex
VERTEX_PROJECT_ID=your-google-cloud-project-id
VERTEX_LOCATION=global
VERTEX_MODEL_ID=gemini-2.5-flash
VERTEX_REQUEST_TIMEOUT_SECONDS=45
VERTEX_MAX_OUTPUT_TOKENS=4096
```

Application Default Credentials are discovered automatically and must not be copied into `.env`.
For production on Google Cloud, attach a dedicated service account to the workload. For deployments
outside Google Cloud, prefer Workload Identity Federation instead of a downloadable service-account
key. If the selected provider's credentials are unset, the API still starts, but generation
endpoints return their existing operation-specific `503` errors.

### 4. Start PostgreSQL

```powershell
docker compose up -d postgres
```

The development database will be available on port `5432` using the connection configured in
`.env`.

### 5. Apply database migrations

```powershell
uv run alembic upgrade head
```

### 6. Start the API and background worker

Local development uses two backend processes:

- The **API** handles browser requests, authentication, interviews, and queues generation jobs.
- The **consultant worker** picks up queued jobs and writes directly from the interview transcript,
  then checks and, when needed, repairs consultant drafts.

Open two PowerShell terminals in the backend directory. Start the API in the first terminal:

```powershell
uv run uvicorn app.main:app --reload
```

The API will be available at `http://127.0.0.1:8000`.

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI schema: `http://127.0.0.1:8000/openapi.json`

Start the consultant worker in the second terminal:

```powershell
uv run python -m app.workers.consultant
```

Keep both terminals running while using the consultant experience. The API can queue a draft without
the worker, but the draft will remain in the `queued` state until a worker is running. The worker uses
the same `.env` file and PostgreSQL database as the API, including `DATABASE_URL`, `OPENAI_API_KEY`,
and the consultant model settings.

If Windows Application Control blocks executables launched through `uv run`, invoke the project
virtual environment directly instead:

```powershell
# Terminal 1: API
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# Terminal 2: consultant worker
.\.venv\Scripts\python.exe -m app.workers.consultant
```

When a consultant draft stays queued, first confirm that the second terminal is still running and
has not reported a database, OpenAI credential, or rate-limit error. Starting the worker later will
allow it to claim jobs that were already queued; the interview does not need to be repeated.

## Database Migrations

Create a migration after changing a database model:

```powershell
uv run alembic revision --autogenerate -m "describe the change"
```

Review the generated migration, then apply it:

```powershell
uv run alembic upgrade head
```

Only roll back after reviewing the migration and its data implications. The consultant migration
refuses downgrade when consultant articles exist; use the feature flag for rollout rollback.

Roll back the most recent migration:

```powershell
uv run alembic downgrade -1
```

## Testing

Run tests that do not require PostgreSQL:

```powershell
uv run pytest -m "not database"
```

Run the complete test suite with the isolated test database:

```powershell
docker compose --profile test up -d postgres-test
uv run pytest
docker compose --profile test stop postgres-test
```

The test database runs on port `5433` and uses temporary in-memory storage. It is separate from
the development database.

To make one real Vertex AI request after configuring credentials, run the opt-in smoke test:

```powershell
$env:RUN_VERTEX_SMOKE_TEST="true"
uv run pytest app/tests/integration/test_vertex_smoke.py
```

To exercise all OpenRouter output schemas with real requests, run:

```powershell
$env:RUN_OPENROUTER_SMOKE_TEST="true"
uv run python -m pytest app/tests/integration/test_openrouter_smoke.py
```

To roll back from OpenRouter to Vertex, restore valid Google credentials, set
`AI_PROVIDER=vertex`, and restart the API.

## Deploying to Render

The repository includes a `render.yaml` Blueprint for a free Render web service and managed
PostgreSQL database, plus a separate consultant worker configured on the `starter` plan.
The worker is required for consultant drafting. The web service installs the locked dependencies with uv, applies Alembic migrations, and
starts Uvicorn on Render's assigned port.

1. Push this repository to GitHub, GitLab, or Bitbucket.
2. In Render, create a new Blueprint and select the repository.
3. Set `CORS_ORIGINS` to a JSON list containing the deployed frontend origin, for example
   `["https://app.example.com"]`.
4. Set `OPENROUTER_API_KEY` to a newly generated OpenRouter key.
5. Apply the Blueprint and wait for `/ready` to pass its health check.

Render generates `JWT_SECRET_KEY` and wires `DATABASE_URL` to the managed database automatically.
The free tier does not support a separate pre-deploy command, so the start command applies database
migrations before launching the API. If the web service is upgraded to a paid plan, move
`uv run alembic upgrade head` to `preDeployCommand` and leave only Uvicorn in `startCommand`.

## Code Quality

```powershell
uv run ruff format --check .
uv run ruff check .
uv run mypy app
```

To format the code automatically:

```powershell
uv run ruff format .
```

## Stopping Local Services

Stop the development database without deleting its stored data:

```powershell
docker compose stop postgres
```

Stop all services and remove their containers:

```powershell
docker compose down
```

## API Reference

This section is the integration contract for the endpoints currently exposed by the backend.
Article intake routes persist source material and can generate structured editorial briefs and
outlines through the configured AI provider and persists editable article drafts. Review routes remain
scaffolds.

### Connection Details

| Setting | Development value |
| --- | --- |
| Base URL | `http://127.0.0.1:8000` |
| Versioned API base | `http://127.0.0.1:8000/api/v1` |
| Request and response format | JSON |
| Interactive documentation | `http://127.0.0.1:8000/docs` |
| OpenAPI schema | `http://127.0.0.1:8000/openapi.json` |

For requests with a JSON body, send this header:

```http
Content-Type: application/json
```

The registration and login endpoints return a 30-minute JWT access token and a rotating refresh
credential with a 30-day absolute expiry. Keep the refresh credential in a secure, HTTP-only
browser cookie; exchange it through `/api/v1/auth/refresh` when the access token expires. Send the access token to protected
endpoints such as `/api/v1/auth/me` in the bearer format:

```http
Authorization: Bearer <access_token>
```

Browser clients must run from an origin included in `CORS_ORIGINS` in `.env`. The default example
allows `http://localhost:3000`.

### Endpoint Summary

| Method | Path | Authentication | Success status | Purpose |
| --- | --- | --- | --- | --- |
| `GET` | `/health` | None | `200 OK` | Check whether the API process is running |
| `GET` | `/ready` | None | `200 OK` | Check whether the API can connect to PostgreSQL |
| `POST` | `/api/v1/auth/register` | None | `201 Created` | Create an account and receive an access token |
| `POST` | `/api/v1/auth/login` | None | `200 OK` | Authenticate by email and receive an access token |
| `POST` | `/api/v1/auth/refresh` | Refresh credential | `200 OK` | Rotate the refresh credential and issue a new access token |
| `POST` | `/api/v1/auth/logout` | Refresh credential | `204 No Content` | Revoke the long-lived session |
| `GET` | `/api/v1/auth/me` | Bearer token | `200 OK` | Return the authenticated user |
| `GET` | `/api/v1/workspaces/current` | Bearer token | `200 OK` | Return the user's default workspace and role |
| `GET` | `/api/v1/clients` | Bearer token | `200 OK` | List clients in the default workspace |
| `POST` | `/api/v1/clients` | Bearer token | `201 Created` | Create a reusable workspace client |
| `GET` | `/api/v1/clients/{client_id}` | Bearer token | `200 OK` | Retrieve a workspace client |
| `PATCH` | `/api/v1/clients/{client_id}` | Bearer token | `200 OK` | Update a client and its brand profile |
| `POST` | `/api/v1/articles` | Bearer token | `201 Created` | Create an article intake |
| `GET` | `/api/v1/articles` | Bearer token | `200 OK` | List the current user's articles |
| `GET` | `/api/v1/articles/{article_id}` | Bearer token | `200 OK` | Retrieve an owned article |
| `PATCH` | `/api/v1/articles/{article_id}` | Bearer token | `200 OK` | Partially update an owned article |
| `DELETE` | `/api/v1/articles/{article_id}` | Bearer token | `204 No Content` | Permanently delete an owned article |
| `POST` | `/api/v1/articles/{article_id}/brief` | Bearer token | `200 OK` | Generate or replace an article brief |
| `GET` | `/api/v1/articles/{article_id}/brief` | Bearer token | `200 OK` | Retrieve an article brief |
| `PATCH` | `/api/v1/articles/{article_id}/brief` | Bearer token | `200 OK` | Partially update an article brief |
| `POST` | `/api/v1/articles/{article_id}/outline` | Bearer token | `200 OK` | Generate or replace an article outline |
| `GET` | `/api/v1/articles/{article_id}/outline` | Bearer token | `200 OK` | Retrieve an article outline |
| `PATCH` | `/api/v1/articles/{article_id}/outline` | Bearer token | `200 OK` | Replace an outline's sections |
| `DELETE` | `/api/v1/articles/{article_id}/outline` | Bearer token | `204 No Content` | Delete an article outline |
| `GET` | `/api/v1/articles/{article_id}/draft` | Bearer token | `200 OK` | Retrieve and reconcile an article draft |
| `POST` | `/api/v1/articles/{article_id}/draft` | Bearer token | `200 OK` | Idempotently create an article draft |
| `PATCH` | `/api/v1/articles/{article_id}/draft` | Bearer token | `200 OK` | Replace a draft's ordered sections |
| `POST` | `/api/v1/articles/{article_id}/draft/sections/{section_id}/talking-points` | Bearer token | `200 OK` | Generate transient talking points for a draft section |
| `POST` | `/api/v1/articles/{article_id}/draft/sections/{section_id}/generate` | Bearer token | `200 OK` | Generate a transient complete section draft |
| `POST` | `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews` | Bearer token | `200 OK` | Generate and persist section interview questions |
| `GET` | `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/latest` | Bearer token | `200 OK` | Retrieve the latest section interview |
| `GET` | `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/{interview_id}` | Bearer token | `200 OK` | Retrieve a specific section interview |
| `PATCH` | `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/{interview_id}/answers` | Bearer token | `200 OK` | Replace the saved interview answers |
| `POST` | `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/{interview_id}/generate` | Bearer token | `200 OK` | Generate a structured section proposal from saved answers |

### Standard Error Format

All handled API errors use the same top-level structure:

```json
{
  "error": {
    "code": "machine_readable_code",
    "message": "Human-readable explanation",
    "details": null
  }
}
```

The `details` field is included only when extra information is available. Client applications
should use `error.code` for program logic and `error.message` for display or logging.

### GET `/health`

Checks whether the FastAPI process is running. This endpoint does not contact PostgreSQL, making it
suitable for a lightweight application liveness check.

Request body: none

Example request:

```bash
curl http://127.0.0.1:8000/health
```

Successful response - `200 OK`:

```json
{
  "status": "ok"
}
```

### GET `/ready`

Checks whether the application can connect to PostgreSQL and execute a simple query. Use it for
deployment readiness checks or to confirm that the local database configuration is working.

Request body: none

Example request:

```bash
curl http://127.0.0.1:8000/ready
```

Successful response - `200 OK`:

```json
{
  "status": "ready"
}
```

Database unavailable - `503 Service Unavailable`:

```json
{
  "error": {
    "code": "database_unavailable",
    "message": "The database is unavailable"
  }
}
```

### POST `/api/v1/auth/register`

Creates a user account, stores an Argon2 password hash, and returns the public user data together
with a signed JWT access token.

Authentication: none

Request body:

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `email` | string | Yes | Valid email; surrounding whitespace is removed and the value is lowercased |
| `username` | string | Yes | 3-30 characters; lowercase letters, numbers, and underscores only |
| `password` | string | Yes | 8-128 characters; the value is not trimmed or otherwise changed |

The username is trimmed and lowercased before validation and storage. For example, `Writer_01`
becomes `writer_01`. Email and username uniqueness checks are therefore case-insensitive.

Example request:

```bash
curl --request POST http://127.0.0.1:8000/api/v1/auth/register \
  --header "Content-Type: application/json" \
  --data '{
    "email": "writer@example.com",
    "username": "writer_01",
    "password": "correct horse battery staple"
  }'
```

Successful response - `201 Created`:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "<rotating-refresh-credential>",
  "refresh_expires_at": "2026-09-10T12:00:00Z",
  "token_type": "bearer",
  "user": {
    "id": "46a42280-6ad8-4bb6-a29c-1604adbf0c31",
    "email": "writer@example.com",
    "username": "writer_01",
    "created_at": "2026-08-11T12:00:00Z",
    "updated_at": "2026-08-11T12:00:00Z"
  }
}
```

The plaintext password and stored password hash are never included in the response. The token's
`sub` claim contains the returned user ID. Token lifetime, issuer, and audience come from the JWT
settings in `.env`.

Frontend example:

```javascript
const response = await fetch("http://127.0.0.1:8000/api/v1/auth/register", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    email: "writer@example.com",
    username: "writer_01",
    password: "correct horse battery staple",
  }),
});

const body = await response.json();

if (!response.ok) {
  throw new Error(body.error?.message ?? "Registration failed");
}

const { access_token, user } = body;
```

Possible responses:

| Status | Error code | Meaning |
| --- | --- | --- |
| `201 Created` | N/A | Account created successfully |
| `409 Conflict` | `email_already_registered` | An account already uses the normalized email |
| `409 Conflict` | `username_taken` | An account already uses the normalized username |
| `422 Unprocessable Entity` | `validation_error` | One or more request fields failed validation |
| `500 Internal Server Error` | `internal_server_error` | An unexpected server error occurred |

Duplicate email example - `409 Conflict`:

```json
{
  "error": {
    "code": "email_already_registered",
    "message": "An account with this email already exists"
  }
}
```

Duplicate username example - `409 Conflict`:

```json
{
  "error": {
    "code": "username_taken",
    "message": "This username is already taken"
  }
}
```

Validation errors return `422 Unprocessable Entity`. The `details` array identifies the invalid
field and validation rule so that clients can map errors back to form inputs:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed",
    "details": [
      {
        "type": "string_too_short",
        "loc": ["body", "password"],
        "msg": "String should have at least 8 characters"
      }
    ]
  }
}
```

### POST `/api/v1/auth/login`

Authenticates an existing user by email and password. A successful request returns the same user
and access-token structure as registration.

Authentication: none

Request body:

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `email` | string | Yes | Valid email; surrounding whitespace is removed and the value is lowercased |
| `password` | string | Yes | 1-128 characters; the value is not trimmed or otherwise changed |

Example request:

```bash
curl --request POST http://127.0.0.1:8000/api/v1/auth/login \
  --header "Content-Type: application/json" \
  --data '{
    "email": "writer@example.com",
    "password": "correct horse battery staple"
  }'
```

Successful response - `200 OK`:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "user": {
    "id": "46a42280-6ad8-4bb6-a29c-1604adbf0c31",
    "email": "writer@example.com",
    "username": "writer_01",
    "created_at": "2026-08-11T12:00:00Z",
    "updated_at": "2026-08-11T12:00:00Z"
  }
}
```

Frontend example:

```javascript
const response = await fetch("http://127.0.0.1:8000/api/v1/auth/login", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    email: "writer@example.com",
    password: "correct horse battery staple",
  }),
});

const body = await response.json();

if (!response.ok) {
  const retryAfter = response.headers.get("Retry-After");
  throw new Error(
    retryAfter
      ? `${body.error.message} Try again in ${retryAfter} seconds.`
      : body.error.message,
  );
}

const { access_token, user } = body;
```

Possible responses:

| Status | Error code | Meaning |
| --- | --- | --- |
| `200 OK` | N/A | Credentials accepted |
| `401 Unauthorized` | `invalid_credentials` | Email is unknown or the password is incorrect |
| `422 Unprocessable Entity` | `validation_error` | Email or password failed request validation |
| `429 Too Many Requests` | `too_many_login_attempts` | The email or client IP exceeded the failure limit |
| `500 Internal Server Error` | `internal_server_error` | An unexpected server error occurred |

Unknown emails and incorrect passwords intentionally return the same response to avoid revealing
whether an account exists:

```json
{
  "error": {
    "code": "invalid_credentials",
    "message": "Invalid email or password"
  }
}
```

A `401 Unauthorized` response includes:

```http
WWW-Authenticate: Bearer
```

Login failures are limited to 5 attempts per normalized email and 20 attempts per client IP during
each 15-minute window. These defaults can be changed with
`LOGIN_RATE_LIMIT_EMAIL_FAILURES`, `LOGIN_RATE_LIMIT_IP_FAILURES`, and
`LOGIN_RATE_LIMIT_WINDOW_SECONDS`.

Rate-limited response - `429 Too Many Requests`:

```json
{
  "error": {
    "code": "too_many_login_attempts",
    "message": "Too many login attempts. Please try again later"
  }
}
```

The response includes a `Retry-After` header containing the number of seconds before the current
limit window expires:

```http
Retry-After: 742
```

The backend derives the rate-limit IP from `request.client.host`. When deploying behind a reverse
proxy, configure Uvicorn's trusted proxy settings so forwarded client addresses are accepted only
from known proxy IPs. Without this configuration, all requests may appear to come from the proxy
and share one IP limit. Never trust forwarded IP headers from arbitrary internet clients.

### GET `/api/v1/auth/me`

Validates an access token and returns the user identified by its `sub` claim. Frontends can call
this endpoint when the application loads to restore authentication state and decide whether to
show protected pages.

Authentication: bearer access token required

Example request:

```bash
curl http://127.0.0.1:8000/api/v1/auth/me \
  --header "Authorization: Bearer <access_token>"
```

Successful response - `200 OK`:

```json
{
  "id": "46a42280-6ad8-4bb6-a29c-1604adbf0c31",
  "email": "writer@example.com",
  "username": "writer_01",
  "created_at": "2026-08-11T12:00:00Z",
  "updated_at": "2026-08-11T12:00:00Z"
}
```

Frontend session-restoration example:

```javascript
async function loadCurrentUser(accessToken) {
  const response = await fetch("http://127.0.0.1:8000/api/v1/auth/me", {
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });

  if (response.status === 401) {
    // Clear local authentication state and redirect to the login page.
    return null;
  }

  if (!response.ok) {
    throw new Error("Unable to load the current user");
  }

  return response.json();
}
```

Possible responses:

| Status | Error code | Meaning |
| --- | --- | --- |
| `200 OK` | N/A | Token is valid and its user exists |
| `401 Unauthorized` | `authentication_required` | Bearer credentials were not supplied |
| `401 Unauthorized` | `invalid_token` | Token is invalid, expired, or references a missing user |
| `500 Internal Server Error` | `internal_server_error` | An unexpected server error occurred |

Missing credentials response - `401 Unauthorized`:

```json
{
  "error": {
    "code": "authentication_required",
    "message": "Authentication is required"
  }
}
```

Invalid token response - `401 Unauthorized`:

```json
{
  "error": {
    "code": "invalid_token",
    "message": "The access token is invalid or expired"
  }
}
```

Both authentication errors include:

```http
WWW-Authenticate: Bearer
```

### Agency workspaces and clients

Registration atomically creates a personal default workspace and an `owner` membership. Existing
users receive the same workspace and membership when migration `20260910_0010` is applied.
Milestones 10-11 expose only the default workspace; workspace switching, invitations, and member
management are not yet available.

All endpoints in this section require a bearer token. Client and article access is checked through
workspace membership. A resource in another workspace is returned as `404 Not Found` rather than
revealing that it exists.

#### GET `/api/v1/workspaces/current`

```json
{
  "id": "675bd099-ae1f-4246-b91e-a49b8077f65c",
  "name": "writer_01's workspace",
  "role": "owner",
  "created_at": "2026-09-10T12:00:00Z",
  "updated_at": "2026-09-10T12:00:00Z"
}
```

The role is `owner` or `member`. A missing default workspace returns
`404 workspace_not_found`.

#### GET and POST `/api/v1/clients`

`GET` accepts `offset` (default `0`) and `limit` (default `100`, maximum `100`). Results
are sorted by client name and use the standard `items`, `total`, `offset`, and `limit`
pagination envelope.

`POST` creates a client. Names are trimmed and unique case-insensitively inside one workspace;
the same name may be used in a different workspace.

```json
{
  "name": "Northstar Labs",
  "website": "https://northstar.example",
  "industry": "B2B software",
  "brand_profile": {
    "default_audience": "Content leaders at growing software companies",
    "brand_voice": "Direct, credible, and practical",
    "preferred_terminology": ["customers"],
    "avoided_terminology": ["users"],
    "default_calls_to_action": ["Book a strategy call"]
  }
}
```

Successful response - `201 Created`:

```json
{
  "id": "8d9dd792-78d8-4c9a-84bb-67d84c78b62a",
  "workspace_id": "675bd099-ae1f-4246-b91e-a49b8077f65c",
  "name": "Northstar Labs",
  "website": "https://northstar.example",
  "industry": "B2B software",
  "brand_profile": {
    "id": "0f11cdfa-d317-4ea4-99eb-3704f7659235",
    "client_id": "8d9dd792-78d8-4c9a-84bb-67d84c78b62a",
    "default_audience": "Content leaders at growing software companies",
    "brand_voice": "Direct, credible, and practical",
    "preferred_terminology": ["customers"],
    "avoided_terminology": ["users"],
    "default_calls_to_action": ["Book a strategy call"],
    "created_at": "2026-09-10T12:00:00Z",
    "updated_at": "2026-09-10T12:00:00Z"
  },
  "created_at": "2026-09-10T12:00:00Z",
  "updated_at": "2026-09-10T12:00:00Z"
}
```

`website`, `industry`, and `brand_profile` are optional. Websites must be absolute HTTP or
HTTPS URLs. Terminology and call-to-action lists accept at most 20 unique, nonblank values.

#### GET and PATCH `/api/v1/clients/{client_id}`

`GET` returns the client response above. `PATCH` accepts any non-empty subset of `name`,
`website`, `industry`, and `brand_profile`. Send `null` for `website`, `industry`, or
`brand_profile` to clear it. A duplicate normalized name returns `409 client_name_taken`.

| Status | Error code | Meaning |
| --- | --- | --- |
| `401 Unauthorized` | `authentication_required` or `invalid_token` | A valid bearer token is required |
| `404 Not Found` | `workspace_not_found` or `client_not_found` | The default workspace or client is unavailable |
| `409 Conflict` | `client_name_taken` | The normalized client name already exists in this workspace |
| `422 Unprocessable Entity` | `validation_error` | A request or pagination value failed validation |

### Article intake

Article intake endpoints require a bearer access token. They save the user's notes and planning
choices used for brief generation. Every read and mutation is scoped to a workspace the
authenticated user belongs to. Cross-workspace articles return `404 article_not_found`.

The five accepted `article_goal` values map to frontend labels as follows:

| API value | Display label |
| --- | --- |
| `inform_and_inspire` | Inform and inspire |
| `educate_with_practical_guidance` | Educate with practical guidance |
| `persuade_or_change_a_perspective` | Persuade or change a perspective |
| `inspire_readers_to_take_action` | Inspire readers to take action |
| `entertain_with_a_compelling_story` | Entertain with a compelling story |

All text fields are trimmed and must contain non-whitespace content. `notes` accepts at most
20,000 characters and `working_title` at most 200. `target_audience` must be a JSON array containing
1 through 10 strings. Each audience accepts at most 500 characters. Audiences must be unique when
compared case-insensitively; their original spelling, casing, and order are otherwise preserved.
Sending a single string instead of an array fails validation.

#### POST `/api/v1/articles`

Creates an article. The original four intake fields remain required. The structured agency fields
are optional for compatibility with older clients; omitted fields receive the defaults shown
below. `workspace_id`, `status`, `draft_readiness`, and `published_at` cannot be selected at
creation. The server derives the workspace, starts the article in `setup`, and assigns it to the
current user unless a workspace member is supplied as `assignee_id`.

```json
{
  "notes": "Research notes and an early idea",
  "working_title": "How small teams can publish consistently",
  "target_audience": [
    "Independent writers",
    "Small content teams"
  ],
  "article_goal": "educate_with_practical_guidance",
  "client_id": "8d9dd792-78d8-4c9a-84bb-67d84c78b62a",
  "content_type": "thought_leadership",
  "due_date": "2026-10-01",
  "target_length": "long",
  "interview_method": "client",
  "interviewee_name": "Avery Chen",
  "interview_instructions": "Ask for measurable examples",
  "main_angle": "Expert evidence builds trust",
  "key_message": "Interview before drafting",
  "call_to_action": "Book a strategy call",
  "tone": "Clear and credible",
  "seo_keyword": "expert-led content"
}
```

Successful response - `201 Created`:

```json
{
  "id": "be5579e3-24fd-4272-a35f-f74740c3887e",
  "user_id": "46a42280-6ad8-4bb6-a29c-1604adbf0c31",
  "workspace_id": "675bd099-ae1f-4246-b91e-a49b8077f65c",
  "client_id": "8d9dd792-78d8-4c9a-84bb-67d84c78b62a",
  "client": {
    "id": "8d9dd792-78d8-4c9a-84bb-67d84c78b62a",
    "name": "Northstar Labs"
  },
  "assignee_id": "46a42280-6ad8-4bb6-a29c-1604adbf0c31",
  "assignee": {
    "id": "46a42280-6ad8-4bb6-a29c-1604adbf0c31",
    "username": "writer_01"
  },
  "notes": "Research notes and an early idea",
  "working_title": "How small teams can publish consistently",
  "target_audience": [
    "Independent writers",
    "Small content teams"
  ],
  "article_goal": "educate_with_practical_guidance",
  "status": "setup",
  "content_type": "thought_leadership",
  "due_date": "2026-10-01",
  "target_length": "long",
  "interview_method": "client",
  "interviewee_name": "Avery Chen",
  "interview_instructions": "Ask for measurable examples",
  "main_angle": "Expert evidence builds trust",
  "key_message": "Interview before drafting",
  "call_to_action": "Book a strategy call",
  "tone": "Clear and credible",
  "seo_keyword": "expert-led content",
  "draft_readiness": false,
  "published_at": null,
  "created_at": "2026-08-12T12:00:00Z",
  "updated_at": "2026-08-12T12:00:00Z"
}
```

Frontend example:

```javascript
const targetAudience = ["Independent writers", "Small content teams"];

const response = await fetch("http://127.0.0.1:8000/api/v1/articles", {
  method: "POST",
  headers: {
    Authorization: `Bearer ${accessToken}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    notes: "Research notes and an early idea",
    working_title: "How small teams can publish consistently",
    target_audience: targetAudience,
    article_goal: "educate_with_practical_guidance",
  }),
});

const article = await response.json();

if (!response.ok) {
  throw new Error(article.error?.message ?? "Unable to create article");
}

// target_audience is always string[] in article responses.
console.log(article.target_audience);
```

#### GET `/api/v1/articles`

Returns the current user's articles newest first. `offset` defaults to `0`; `limit` defaults to
`20` and accepts values from 1 through 100.

```http
GET /api/v1/articles?offset=0&limit=20
Authorization: Bearer <access_token>
```

```json
{
  "items": [],
  "total": 0,
  "offset": 0,
  "limit": 20
}
```

#### GET `/api/v1/articles/{article_id}`

Returns one article in the authenticated user's workspace. A missing or cross-workspace article
returns `404 Not Found` with the `article_not_found` error code.

#### PATCH `/api/v1/articles/{article_id}`

Updates any non-empty subset of the intake and workflow fields. `client_id`, `assignee_id`,
`due_date`, and `published_at` may be cleared with `null`; other explicit nulls fail
validation. Client and assignee IDs must belong to the article's workspace. Publishing requires
`status: "published"` and a non-null `published_at` in the same or existing state; moving away
from `published` requires clearing `published_at`.

```json
{
  "working_title": "A revised working title",
  "target_audience": ["Editors", "Publishers"],
  "article_goal": "inform_and_inspire"
}
```

#### DELETE `/api/v1/articles/{article_id}`

Permanently deletes an owned article and returns `204 No Content` with an empty response body.

Possible article endpoint responses:

| Status | Error code | Meaning |
| --- | --- | --- |
| `401 Unauthorized` | `authentication_required` or `invalid_token` | A valid bearer token is required |
| `404 Not Found` | `article_not_found` | The article is missing or belongs to another user |
| `422 Unprocessable Entity` | `validation_error` | A body, path, enum, date, or pagination value failed validation |
| `422 Unprocessable Entity` | `invalid_article_client` | The selected client is outside the article workspace |
| `422 Unprocessable Entity` | `invalid_article_assignee` | The selected assignee is outside the article workspace |
| `422 Unprocessable Entity` | `invalid_article_workflow` | Published status and timestamp are inconsistent |

Allowed workflow values:

- `status`: `setup`, `waiting_for_client`, `interview_in_progress`, `ready_to_draft`,
  `drafting`, `in_review`, `ready_to_publish`, `published`.
- `content_type`: `blog_post`, `thought_leadership`, `case_study`, `guide`,
  `landing_page`.
- `target_length`: `short`, `standard`, `long`.
- `interview_method`: `client`, `self`, `notes`.

The migration backfills each legacy article into its creator's default workspace and assigns the
creator while leaving `client_id` null. Secure guest links, cross-browser interview activity,
whole-article AI interviews, synthesis, and source-aware generation remain scheduled for later
milestones.

### Article briefs

Article brief endpoints synchronously call the configured AI provider and may take several seconds. The
backend sends the saved article's working title, notes, target audiences, and goal to Gemini and
validates the generated JSON before saving it. It does not send user credentials or authentication
tokens to Gemini.

#### POST `/api/v1/articles/{article_id}/brief`

Generates the first brief or replaces the current brief. Send no request body. Regeneration keeps
the brief ID but replaces its generated content and metadata.

```http
POST /api/v1/articles/be5579e3-24fd-4272-a35f-f74740c3887e/brief
Authorization: Bearer <access_token>
```

Successful response - `200 OK`:

```json
{
  "id": "ccbfce42-98bf-4f44-b4cf-206cc3661f11",
  "article_id": "be5579e3-24fd-4272-a35f-f74740c3887e",
  "summary": "A practical guide to building a repeatable publishing process for small teams.",
  "core_angle": "Consistency comes from a clear workflow rather than individual discipline.",
  "audience_insights": [
    "Independent writers need a lightweight process they can maintain alone",
    "Small teams need explicit ownership and review stages"
  ],
  "tone_and_style": "Practical, encouraging, and specific",
  "key_takeaways": [
    "Define a small repeatable workflow",
    "Assign ownership for every stage",
    "Review the process using a consistent cadence"
  ],
  "evidence_gaps": ["Examples showing the workflow in use"],
  "call_to_action": "Create a one-page checklist for the next article.",
  "seo": {
    "suggested_titles": [
      "A Repeatable Publishing Process for Small Teams",
      "How Small Teams Can Publish Consistently",
      "Build a Content Workflow Your Team Can Sustain"
    ],
    "primary_keyword": "publishing process",
    "secondary_keywords": ["content workflow", "consistent publishing"],
    "meta_description": "Build a practical publishing process that helps writers and small teams create content consistently."
  },
  "model_id": "gemini-2.5-flash",
  "prompt_version": "article_brief_v1",
  "input_token_count": 275,
  "output_token_count": 640,
  "generation_duration_ms": 3240,
  "is_stale": false,
  "created_at": "2026-08-14T12:00:00Z",
  "updated_at": "2026-08-14T12:00:00Z"
}
```

Frontend example:

```javascript
async function generateBrief(articleId, accessToken) {
  const response = await fetch(
    `http://127.0.0.1:8000/api/v1/articles/${articleId}/brief`,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}` },
    },
  );
  const body = await response.json();

  if (!response.ok) {
    throw new Error(body.error?.message ?? "Unable to generate brief");
  }

  return body;
}
```

#### GET `/api/v1/articles/{article_id}/brief`

Returns the saved brief without calling Gemini. If the article inputs have changed since generation,
the brief remains available with `is_stale: true`. The frontend should offer regeneration when this
flag is true.

#### PATCH `/api/v1/articles/{article_id}/brief`

Partially updates saved brief content without calling Gemini. Send at least one content field; empty
bodies and explicit `null` values are rejected. Generation metadata is read-only. SEO supports
nested partial updates, so a client can update only `meta_description`, for example:

```json
{
  "core_angle": "Consistency comes from reducing handoffs and making ownership visible.",
  "seo": {
    "meta_description": "Build a visible publishing workflow with clear ownership."
  }
}
```

Changes to non-SEO brief content mark an existing outline stale. SEO-only changes do not.

Possible brief endpoint responses:

| Status | Error code | Meaning |
| --- | --- | --- |
| `401 Unauthorized` | `authentication_required` or `invalid_token` | A valid bearer token is required |
| `404 Not Found` | `article_not_found` or `brief_not_found` | The owned article or its brief does not exist |
| `422 Unprocessable Entity` | `brief_generation_blocked` | The configured provider rejected the supplied content |
| `502 Bad Gateway` | `brief_generation_failed` | The provider returned missing or invalid structured output |
| `503 Service Unavailable` | `brief_generation_unavailable` | Provider configuration, credentials, quota, or service is unavailable |
| `504 Gateway Timeout` | `brief_generation_timeout` | Generation exceeded the configured timeout |

### Article outlines

An outline is generated from the current saved, non-SEO brief content. A brief must exist first.
Outline generation does not accept a request body and does not read directly from frontend-provided
brief fields.

#### POST `/api/v1/articles/{article_id}/outline`

Generates the first outline or replaces the current outline while keeping its ID. Generation is
synchronous and returns `200 OK`:

```json
{
  "id": "a8d789b6-6e71-436e-a981-51d25e66f538",
  "article_id": "be5579e3-24fd-4272-a35f-f74740c3887e",
  "sections": [
    {
      "id": "10000000-0000-4000-8000-000000000000",
      "heading": "Why publishing consistency breaks down",
      "purpose": "Establish the operational causes of inconsistent publishing",
      "key_points": ["Unclear ownership", "Irregular review cycles"]
    },
    {
      "id": "10000000-0000-4000-8000-000000000001",
      "heading": "Design a workflow the team can sustain",
      "purpose": "Show how to choose a minimal set of publishing stages",
      "key_points": ["Limit work in progress", "Define completion criteria"]
    },
    {
      "id": "10000000-0000-4000-8000-000000000002",
      "heading": "Turn the workflow into a habit",
      "purpose": "Give readers a practical implementation path",
      "key_points": ["Choose a cadence", "Review and improve the process"]
    }
  ],
  "model_id": "gemini-2.5-flash",
  "prompt_version": "article_outline_v1",
  "input_token_count": 310,
  "output_token_count": 420,
  "generation_duration_ms": 2410,
  "is_stale": false,
  "created_at": "2026-08-18T12:00:00Z",
  "updated_at": "2026-08-18T12:00:00Z"
}
```

#### GET `/api/v1/articles/{article_id}/outline`

Returns the saved outline without calling Gemini. `is_stale` becomes `true` after a relevant brief
edit or full brief regeneration. The outline remains available and editable.

#### PATCH `/api/v1/articles/{article_id}/outline`

Replaces the complete `sections` array. Supply 3-10 sections; each section requires a non-empty
`heading`, `purpose`, and 1-5 `key_points`. Include `id` to preserve an existing section; omit it
for a new section. Omitted existing sections are deleted, unknown or duplicate IDs are rejected,
and request order is preserved. Editing a stale outline preserves its stale state. Regeneration
creates new section IDs because it is a full semantic replacement.

#### DELETE `/api/v1/articles/{article_id}/outline`

Permanently deletes the outline and returns `204 No Content`.

Possible outline endpoint responses:

| Status | Error code | Meaning |
| --- | --- | --- |
| `401 Unauthorized` | `authentication_required` or `invalid_token` | A valid bearer token is required |
| `404 Not Found` | `article_not_found`, `brief_not_found`, or `outline_not_found` | A required owned resource does not exist |
| `422 Unprocessable Entity` | `validation_error` or `outline_generation_blocked` | Input validation failed or the provider rejected the brief |
| `502 Bad Gateway` | `outline_generation_failed` | The provider returned missing or invalid structured output |
| `503 Service Unavailable` | `outline_generation_unavailable` | Provider configuration, credentials, quota, or service is unavailable |
| `504 Gateway Timeout` | `outline_generation_timeout` | Generation exceeded the configured timeout |

### Article drafts

An article has at most one draft. Draft creation requires a current outline, accepts no request
body, and is idempotent. Each initial draft section copies the outline heading to `title`, purpose
to `goal`, and ID to `outline_section_id`; checklist items start empty and editor content starts as
valid empty Lexical JSON.

#### GET `/api/v1/articles/{article_id}/draft`

Returns the saved draft and reconciles it with the current outline. Linked titles and goals are
refreshed by `outline_section_id` while editor content, checklist progress, section IDs, and draft
ordering are preserved. Removed outline links become `null`; new outline sections append in outline
order. If the outline itself was deleted, the draft remains available with all links set to `null`.

#### POST `/api/v1/articles/{article_id}/draft`

Creates and returns a draft from the current outline, or returns the existing draft unchanged.
Returns `outline_not_found` if an initial draft cannot be created because no outline exists.

#### PATCH `/api/v1/articles/{article_id}/draft`

Replaces the complete ordered section collection. Section and linked outline IDs must be unique,
checklist IDs must be unique within their section, and `editor_state` must contain a valid Lexical
root object. A nullable `outline_section_id` represents a section created directly in the editor.

```json
{
  "id": "30000000-0000-4000-8000-000000000000",
  "article_id": "be5579e3-24fd-4272-a35f-f74740c3887e",
  "sections": [
    {
      "id": "20000000-0000-4000-8000-000000000000",
      "outline_section_id": "10000000-0000-4000-8000-000000000000",
      "title": "Why publishing consistency breaks down",
      "goal": "Establish the operational causes of inconsistent publishing",
      "checklist": [],
      "editor_state": "{\"root\":{\"children\":[],\"direction\":\"ltr\",\"format\":\"\",\"indent\":0,\"type\":\"root\",\"version\":1}}"
    }
  ],
  "created_at": "2026-08-21T12:00:00Z",
  "updated_at": "2026-08-21T12:05:00Z"
}
```

#### POST `/api/v1/articles/{article_id}/draft/sections/{section_id}/talking-points`

Generates three to five concise talking points that complement the selected draft section's saved
content and the rest of the article. `section_id` is the draft section ID, so both outline-linked
and directly-created sections are supported. The generated points are not persisted; the frontend
can insert them into the Lexical editor and save them with the draft `PATCH` endpoint.

The request body is optional. When present, `instruction` can provide up to 1,000 characters of
additional focus:

```json
{
  "instruction": "Focus on the operational costs"
}
```

```json
{
  "section_id": "20000000-0000-4000-8000-000000000000",
  "points": [
    "Clarify who owns each publishing stage.",
    "Show how inconsistent review cycles create delays.",
    "Connect unclear completion criteria to repeated rework."
  ]
}
```

Possible draft endpoint responses:

| Status | Error code | Meaning |
| --- | --- | --- |
| `401 Unauthorized` | `authentication_required` or `invalid_token` | A valid bearer token is required |
| `404 Not Found` | `article_not_found`, `brief_not_found`, `outline_not_found`, `draft_not_found`, or `draft_section_not_found` | A required owned resource does not exist |
| `422 Unprocessable Entity` | `validation_error` or `talking_points_generation_blocked` | Input validation failed or the provider rejected the article content |
| `502 Bad Gateway` | `talking_points_generation_failed` | The provider returned invalid talking-point output |
| `503 Service Unavailable` | `talking_points_generation_unavailable` | Provider configuration, credentials, quota, or service is unavailable |
| `504 Gateway Timeout` | `talking_points_generation_timeout` | Talking-point generation exceeded the configured timeout |

#### POST `/api/v1/articles/{article_id}/draft/sections/{section_id}/generate`

Generates a complete proposed replacement for one draft section. The API builds the generation
context from the saved article, brief, current outline, selected section, and surrounding draft
sections. Existing selected-section prose is treated as source material to improve and incorporate,
not as text to append to blindly.

The request body is optional. When present, `instruction` must be nonblank after trimming and can
contain up to 1,000 characters:

```json
{
  "instruction": "Emphasize practical steps and keep the tone conversational"
}
```

A successful response contains the selected draft section ID and structured content blocks:

```json
{
  "section_id": "20000000-0000-4000-8000-000000000000",
  "blocks": [
    {
      "type": "paragraph",
      "text": "A reliable publishing process starts by making ownership visible."
    },
    {
      "type": "subheading",
      "text": "Define the handoff"
    },
    {
      "type": "numbered_list",
      "items": [
        "Assign one owner to each stage.",
        "Record the completion criteria.",
        "Set a deadline for the next handoff."
      ]
    }
  ]
}
```

The generated proposal is transient: it does not change the Lexical editor, create an interview,
or persist generation history. The frontend should preview the blocks, convert accepted blocks to
Lexical nodes, and save them with `PATCH /api/v1/articles/{article_id}/draft`. Paragraph,
subheading, bulleted-list, and numbered-list blocks use the same payloads documented under section
interviews.

| Status | Error code | Meaning |
| --- | --- | --- |
| `401 Unauthorized` | `authentication_required` or `invalid_token` | A valid bearer token is required |
| `404 Not Found` | `article_not_found`, `draft_not_found`, `brief_not_found`, or `draft_section_not_found` | Required owned context does not exist |
| `422 Unprocessable Entity` | `validation_error` or `section_draft_generation_blocked` | Input validation failed or the provider rejected the content |
| `502 Bad Gateway` | `section_draft_generation_failed` | The provider returned invalid structured output |
| `503 Service Unavailable` | `section_draft_generation_unavailable` | Generation is not configured or the provider is unavailable |
| `504 Gateway Timeout` | `section_draft_generation_timeout` | Generation exceeded the configured timeout |

### Section interviews

Section interviews are persistent and scoped to one embedded draft section. Creating an interview
uses the selected section as the primary context and generates two to four questions about missing
experience, examples, decisions, lessons, or outcomes. An optional `instruction` field accepts up
to 1,000 characters.

The intended frontend flow is:

1. Create an interview and display its questions.
2. Save the complete current answer collection whenever the user edits or leaves the form.
3. Generate a proposal after at least one question has a nonblank answer.
4. Render the returned blocks for review.
5. If accepted, convert the blocks to Lexical nodes and save them through the existing draft
   `PATCH` endpoint. Interview generation never changes the draft itself.

All endpoints require the same bearer token used by the other article endpoints. The `section_id`
is the ID of an item in the draft's `sections` array, not an outline section ID.

#### Shared response shape

All five endpoints return the current interview on success:

```json
{
  "id": "40000000-0000-4000-8000-000000000000",
  "draft_id": "30000000-0000-4000-8000-000000000000",
  "section_id": "20000000-0000-4000-8000-000000000000",
  "status": "awaiting_answers",
  "questions": [
    {
      "id": "50000000-0000-4000-8000-000000000000",
      "missing_piece": "A concrete personal example",
      "question": "Can you describe a time when unclear ownership delayed publishing?",
      "answer_guidance": "Mention what happened, who was involved, and the outcome."
    },
    {
      "id": "50000000-0000-4000-8000-000000000001",
      "missing_piece": "A lesson learned",
      "question": "What did you change after that experience?",
      "answer_guidance": null
    }
  ],
  "answers": [],
  "generated_blocks": null,
  "is_stale": false,
  "created_at": "2026-08-25T12:00:00Z",
  "updated_at": "2026-08-25T12:00:00Z"
}
```

`status` is either `awaiting_answers` or `generated`. `is_stale` means relevant article, brief,
outline, or draft context changed after the questions were created. A stale interview can still be
displayed and its answers can still be saved, but it cannot generate a proposal.

Newly generated `question` values contain exactly one direct question sentence and are limited to
120 characters. `answer_guidance` is an optional short hint: it is either `null` or a string of at
most 80 characters. Older persisted interviews may contain longer values and remain readable.

#### POST `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews`

Creates a new interview every time it is called. Existing interviews are not deleted. The request
body is optional:

```json
{
  "instruction": "Focus on the writer's experience managing a small team"
}
```

`instruction` must be nonblank when provided and cannot exceed 1,000 characters. Send no body or
`{}` when no additional direction is needed. A successful response contains two to four questions
and returns `200 OK` with `status: "awaiting_answers"`. Every newly generated question is one
sentence of at most 120 characters.

```javascript
const response = await fetch(
  `${apiBase}/articles/${articleId}/draft/sections/${sectionId}/interviews`,
  {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ instruction: "Focus on practical lessons" }),
  },
);
const interview = await response.json();
```

#### GET `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/latest`

Returns the most recently created interview for the section without calling the AI. Use this when
restoring the editor after a reload. Returns `404 section_interview_not_found` if the section has no
interviews.

#### GET `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/{interview_id}`

Returns a particular interview without calling the AI. The interview must belong to the article's
current draft and the section specified in the URL.

#### PATCH `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/{interview_id}/answers`

Replaces the complete saved answer collection; it is not a partial merge. Send the frontend's full
current collection on every save:

```json
{
  "answers": [
    {
      "question_id": "50000000-0000-4000-8000-000000000000",
      "answer": "Our editor and marketing lead both assumed the other person owned approval."
    },
    {
      "question_id": "50000000-0000-4000-8000-000000000001",
      "answer": null
    }
  ]
}
```

Each question may appear at most once. `answer` accepts a trimmed string of up to 10,000
characters; use `null`, an empty string, or omit that question from the collection to skip it.
Unknown question IDs return `422 unknown_section_question`. Saving changed answers resets a
previously generated interview to `awaiting_answers` and clears its previous proposal.

#### POST `/api/v1/articles/{article_id}/draft/sections/{section_id}/interviews/{interview_id}/generate`

Accepts no request body. It uses the currently saved answers and returns a complete proposed
replacement for the section. At least one answer must contain nonblank text, otherwise the endpoint
returns `422 section_answers_required`.

Successful generation returns `200 OK`, changes the interview status to `generated`, and populates
`generated_blocks`. Selected fields from the response look like this:

```json
{
  "status": "generated",
  "generated_blocks": [
    {
      "type": "paragraph",
      "text": "Publishing delays often look like scheduling problems, but our biggest delay came from unclear ownership."
    },
    {
      "type": "subheading",
      "text": "Make approval ownership explicit"
    },
    {
      "type": "bulleted_list",
      "items": [
        "Name one owner for every publishing stage.",
        "Document who can approve and who only provides feedback."
      ]
    },
    {
      "type": "numbered_list",
      "items": [
        "Assign the final approver.",
        "Set a review deadline.",
        "Publish or escalate when the deadline passes."
      ]
    }
  ],
  "is_stale": false
}
```

The complete response also contains the shared interview fields shown above, including all saved
questions and answers. Block payloads are:

| Block type | Payload |
| --- | --- |
| `paragraph` | `{ "type": "paragraph", "text": "..." }` |
| `subheading` | `{ "type": "subheading", "text": "..." }` |
| `bulleted_list` | `{ "type": "bulleted_list", "items": ["..."] }` |
| `numbered_list` | `{ "type": "numbered_list", "items": ["..."] }` |

Calling the endpoint again regenerates and replaces the stored proposal. If `is_stale` is true,
generation returns `409 section_interview_stale`; create a new interview to capture the latest
context.

#### Frontend types

```typescript
type SectionContentBlock =
  | { type: "paragraph"; text: string }
  | { type: "subheading"; text: string }
  | { type: "bulleted_list"; items: string[] }
  | { type: "numbered_list"; items: string[] };

type SectionQuestion = {
  id: string;
  missing_piece: string;
  question: string; // One sentence; newly generated values have at most 120 characters
  answer_guidance: string | null; // Newly generated hints have at most 80 characters
};

type SectionAnswer = {
  question_id: string;
  answer: string | null;
};

type SectionInterview = {
  id: string;
  draft_id: string;
  section_id: string;
  status: "awaiting_answers" | "generated";
  questions: SectionQuestion[];
  answers: SectionAnswer[];
  generated_blocks: SectionContentBlock[] | null;
  is_stale: boolean;
  created_at: string;
  updated_at: string;
};
```

#### Section interview errors

| Status | Error code | Meaning |
| --- | --- | --- |
| `401 Unauthorized` | `authentication_required` or `invalid_token` | A valid bearer token is required |
| `404 Not Found` | `article_not_found`, `draft_not_found`, `brief_not_found`, or `draft_section_not_found` | Required owned context does not exist |
| `404 Not Found` | `section_interview_not_found` | No matching interview exists in this draft section |
| `409 Conflict` | `section_interview_stale` | Relevant writing context changed after question generation |
| `422 Unprocessable Entity` | `validation_error` | Request fields, UUIDs, answer lengths, or duplicate IDs are invalid |
| `422 Unprocessable Entity` | `unknown_section_question` | An answer references a question outside this interview |
| `422 Unprocessable Entity` | `section_answers_required` | No saved answer contains substantive text |
| `422 Unprocessable Entity` | `section_questions_generation_blocked` or `section_draft_generation_blocked` | The provider rejected the supplied content |
| `502 Bad Gateway` | `section_questions_generation_failed` or `section_draft_generation_failed` | The provider returned invalid structured output |
| `503 Service Unavailable` | `section_questions_generation_unavailable` or `section_draft_generation_unavailable` | Generation is not configured or the provider is unavailable |
| `504 Gateway Timeout` | `section_questions_generation_timeout` or `section_draft_generation_timeout` | Generation exceeded the configured timeout |


## Consultant setup

After installing dependencies and applying `uv run alembic upgrade head`, configure the API and worker:

```env
OPENAI_API_KEY=your-server-side-key
CONSULTANT_ENABLED=true
CONSULTANT_MODEL=gpt-5.6-luna
CONSULTANT_REQUEST_TIMEOUT_SECONDS=120
OPENAI_LIVE_MODEL=gpt-live-1
OPENAI_INTERVIEW_QUESTION_MODEL=gpt-5.6-luna
OPENAI_KNOWLEDGE_EXTRACTION_MODEL=gpt-5.6-luna
OPENAI_REASONING_EFFORT=medium
OPENAI_REALTIME_REQUEST_TIMEOUT_SECONDS=20
```

`CONSULTANT_MODEL` controls the write/check/repair pipeline independently of marketing models.
Typed follow-up questions and delegated voice workflow use `OPENAI_INTERVIEW_QUESTION_MODEL`.
Reusable knowledge extraction uses `OPENAI_KNOWLEDGE_EXTRACTION_MODEL`. Applicable OpenAI Responses
calls use `OPENAI_REASONING_EFFORT`. Consultant voice uses OpenAI live
regardless of `VOICE_INTERVIEW_PROVIDER`, which still controls marketing voice sessions.

Start the API and, in a second terminal with the same database configuration, start the worker:

```powershell
uv run python -m app.workers.consultant
```

The worker uses PostgreSQL jobs, atomic claiming, renewable leases, stage checkpoints, and bounded
transient retries. No Redis or broker is required. Jobs continue after the browser closes. Without
this process, jobs remain queued. Configure the OpenAI key on **both** API and worker services.

The private consultant generation-performance page is `/consultant/performance`. Set
`GENERATION_PERFORMANCE_OWNER_EMAIL` to the same existing sign-in email in both backend and
frontend server environments, then restart them. The backend checks the authenticated account on
every performance API request; an unset value denies everyone. The owner sees jobs across all
consultant accounts. The page is absent from other accounts' navigation, and direct requests are
forbidden. Run the latest Alembic migration and restart the worker to record new timelines.
Historical jobs retain any `usage` totals but correctly say “Detailed timing unavailable.”

`CONSULTANT_ENABLED` defaults to true, so the signup option appears without extra configuration.
Setting it to false stops new consultant signup/workspace enablement while preserving
access to existing consultant work. Do not delete records or downgrade to roll back the UI rollout.
See [CONSULTANT_ROLLOUT.md](CONSULTANT_ROLLOUT.md) for deployment, recovery, and evaluation details.

## Consultant API reference

All paths below are relative to `/api/v1/consultant`. All require bearer authentication except
`GET /availability`. Successful calls return `200` unless stated otherwise. UUID path parameters
refer to owned resources; marketing workspace membership does not grant access to consultant work.
The generated [OpenAPI schema](http://127.0.0.1:8000/openapi.json) describes request schemas.

### Account and profile endpoints

| Method | Path | Purpose / response |
| --- | --- | --- |
| GET | `/availability` | Public feature availability: `{"enabled": true}` by default |
| GET | `/experience` | Preferred `experience` and `enabled_experiences` |
| PUT | `/experience` | Enable/select `marketing` or `consultant`; creates the workspace if needed |
| GET | `/profile` | Display name, specialty, audience, and onboarding flag |
| PUT | `/profile` | Save onboarding/profile fields and mark onboarding complete |

Registration at `POST /api/v1/auth/register` accepts optional `experience: "marketing" | "consultant"`
alongside the existing registration fields. Omission retains the marketing default. User responses
include `preferred_experience`. Account, initial workspace, and preference are created together.
`GET /api/v1/workspaces/current?experience=consultant` resolves the personal workspace; without the
query parameter the existing default-workspace behavior is preserved. Enable an experience before
resolving a workspace that does not yet exist.

```json
{"experience": "consultant"}
```

Use that body for `PUT /experience`. Profile updates accept:

```json
{"display_name": "Alex Morgan", "specialty": "Operations consulting", "audience": "Small business owners"}
```

Only `display_name` is required (1–120 characters); specialty and audience default to empty strings
and allow up to 500 characters each.

### Articles, interviews, and drafts

| Method | Path | Purpose / response |
| --- | --- | --- |
| GET | `/articles?offset=0&limit=50` | List owned consultant articles as `items`; maximum limit 100 |
| POST | `/articles` | Save minimal setup; `201` with `{"id":"..."}` |
| GET | `/articles/{article_id}` | Setup, status, interviews, latest job, accepted sections, draft timestamp, revisions |
| PUT | `/articles/{article_id}/details` | Update title and description; blocked during active generation |
| POST | `/articles/{article_id}/interviews` | Create or resume unfinished interview; returns its `id` |
| GET | `/interviews/{interview_id}` | Setup, questions, state, original turns, and separate corrections |
| GET | `/interviews/{interview_id}/current-question` | Last delivered question and next pending question, without downloading the transcript |
| POST | `/interviews/{interview_id}/voice/session` | Exchange SDP offer for authenticated OpenAI WebRTC session |
| POST | `/interviews/{interview_id}/voice/sessions/{session_id}/questions/{question_id}/delivery` | Acknowledge completed or interrupted question playback |
| POST | `/interviews/{interview_id}/transcript` | Append deduplicated transcript turns |
| POST | `/interviews/{interview_id}/answer` | Save typed answer and generate next question; returns `saved` and `complete` |
| PUT | `/interviews/{interview_id}/corrections` | Merge corrections/exclusions keyed by existing turn IDs |
| POST | `/interviews/{interview_id}/pause` | Persist pause; does not enqueue generation |
| POST | `/interviews/{interview_id}/finish` | Finalize and queue one generation job atomically; returns job |
| POST | `/interviews/{interview_id}/generate` | Request updated/rewrite proposal from completed interview |
| POST | `/jobs/{job_id}/retry` | Requeue failed job; returns job |
| PUT | `/articles/{article_id}/draft` | Save edited sections with optimistic concurrency and revision history |
| POST | `/articles/{article_id}/revisions/{revision_id}/apply` | Explicitly accept proposal or restore a stored revision |

There is no separate consultant job-status endpoint: poll article detail and read `job`.
A job response includes `id`, `state`, `stage`, `error`, `attempts`, and `created_at`.

#### Live current-question state

Consultant voice sessions register adaptive questions using the private `present_question` workflow
tool. The workflow supplies `question`, `kind` (`question`, `follow_up`, `clarification`, `final`),
and the full `spoken_text` containing that question verbatim. The voice model is instructed to
preserve the question's wording. These are the actual adaptive questions, not entries inferred
from the coverage-objective list. Guest/marketing interview tool configuration is unchanged.

Both interview detail and `GET /interviews/{interview_id}/current-question` return:

```json
{
  "current_question": null,
  "pending_question": {
    "id": "<question UUID>",
    "voice_session_id": "<voice-session UUID>",
    "sequence": 1,
    "text": "What happened at the handoff?",
    "kind": "question",
    "status": "pending",
    "created_at": "2026-11-24T12:00:00Z",
    "delivered_at": null,
    "transcript_item_ids": []
  }
}
```

`current_question` is the latest confirmed question and remains visible while a new one is
pending. Old interviews return null until structured questions are registered and acknowledged;
the API does not guess a question from historical dialogue. Question state uses the existing
`voice_state` and voice-session `provider_metadata` JSON fields; no migration is required.

Frontend integration contract (the UI/voice hook is intentionally not wired in this backend change):

1. Read pending question metadata from the lightweight GET endpoint. The workflow tool output
   also carries its question ID and voice-session ID; any event used as a notification should
   trigger an authoritative GET after the server has registered it.
2. Accumulate spoken transcript fragments. Save interviewer turns through the existing transcript
   endpoint, including their `voice_session_id`, and wait for successful persistence.
3. After the voice client confirms that the question audio was actually played, POST to the
   question's `/delivery` endpoint with
   `{"status":"delivered","transcript_item_ids":["<saved interviewer item ID>"]}`.
   Multiple IDs are supported for a question split across contiguous, ordered interviewer
   fragments in the same voice session. Registration, generated text, a tool acknowledgment,
   transcript arrival, or a silence timeout alone do not prove completed browser playback.
4. For interrupted/undelivered audio, send `{"status":"interrupted"}` instead; do not promote
   the pending question. If playback cannot be established, leave it unconfirmed.
5. Use the returned `current_question` for the display. Re-fetch on refresh/resume. Pause, finish,
   or a replacement voice session clears pending state and preserves the last confirmed question.

Delivery returns the same state shape. Repeated acknowledgments with identical evidence are
idempotent. Superseded questions, inactive sessions and conflicting acknowledgments return `409`;
missing/wrong interviewer words, reused evidence or another session's transcript return `422`.
Other owners' interviews and unrelated session/question IDs return `404`. Playback acknowledgment
is an authenticated client report, checked against saved words; the server cannot independently
prove that audio reached the listener. No additional extraction-model call or drafting worker is
needed. A real provider/audio smoke test is still required when wiring the frontend.

Create an article before requesting microphone access:

```json
{
  "title": "Why more dashboards will not fix your handoffs",
  "description": "I want to explain how unclear ownership creates expensive confusion.",
  "audience": "Operations leaders",
  "takeaway": "Assign an owner to the next step",
  "length": "standard"
}
```

`title` (1–200) and `description` (1–20,000) are required. Audience and takeaway are optional
(up to 500 each). Consultant length choices are `short` (400–700 words), `standard` (default,
800–1,200), `long` (1,200–1,800), `extended` (1,800–3,000), and `in_depth` (3,000–5,000).
These are targets; sparse interviews produce shorter supported articles rather than padded text.
Apply migrations with `uv run alembic upgrade head` before using the longer choices, and restart
the consultant worker after updating its code. Longer drafts have larger output budgets and a
minimum 240-second model-request timeout; existing lengths retain the configured timeout.
No client or brief is needed.
The backend maps this to a self-interview blog post. Article audience falls back to the profile,
then a provisional topic audience. Detail updates accept only `title` and `description`.

For live sessions, send `{"sdp":"<WebRTC offer>"}` and use the returned `sdp` answer,
`session_id`, `provider: "openai_live"`, and `transport: "openai_webrtc"`.
Persist completed transcript turns before finishing:

```json
{
  "turns": [
    {"item_id": "turn-1", "speaker": "participant", "text": "I call that expensive confusion."}
  ]
}
```

A batch allows up to 100 turns. Each has a stable `item_id` (up to 200 characters), speaker
`participant` or `interviewer`, and text (1–10,000 characters). Optional metadata is `provider`,
`voice_session_id`, and nonnegative `occurred_at_ms`. Session IDs must belong to this interview.
Retries with the same ID do not append duplicates; use corrections to change an existing turn.

Typed answers accept `{"item_id":"answer-1","text":"My perspective...","skip":false}`.
Keep the same item ID on retry. Text allows up to 20,000 characters, and item IDs up to 190.
After a configured provider call fails, the saved answer can be retried without duplicating it.
Fetch the interview again for the next question. If `complete` is true, call `/finish` after all
pending transcript writes are acknowledged; the typed answer endpoint does not itself finalize.

Corrections preserve the original recording text:

```json
{"corrections":{"turn-1":{"text":"I call that costly confusion.","excluded":false}}}
```

Use `excluded: true` for material that must not enter generation. To restore a turn to its original
text, send `text: null` and `excluded: false`. A correction increments the transcript revision.

### Generation, revision safety, and errors

`POST /finish` takes no body and is idempotent. Silence, pause, or disconnect does not finish an
interview. Finalized interviews reject new turns; create a follow-up interview to add material.
The snapshot includes corrected, non-excluded participant evidence, interview context, and article
settings. The worker extracts style evidence from that interview for the current article only and
stores model/prompt metadata and stage results.

Explicit regeneration uses a stable request key for retries:

```json
{"request_key":"revision-request-1","instruction":"closer"}
```

Allowed instructions are `initial`, `updated`, `clearer`, `concise`, and `closer`. A new intentional
request needs a new key (1–120 characters). Only one queued/running generation is allowed per article.
The first successful draft is saved automatically. Later generations produce proposals and preserve
accepted edits. Source checks and one targeted repair pass run before a candidate is marked ready.

Draft saving accepts the existing `ArticleDraftUpdate` schema (`sections` containing IDs, title,
goal, checklist, and serialized Lexical `editor_state`). When a draft exists, both save and apply
require `If-Unmodified-Since` set to the **exact ISO timestamp** returned as `draft_updated_at`.
This API uses the returned ISO value, not a reformatted HTTP-date. Refetch after each mutation.
Missing or stale timestamps return `409 draft_conflict`. Generated proposals whose interview
revision is outdated return `409 stale_proposal`; generate a fresh proposal before applying it.

Other useful errors include `409 generation_running`, `409 interview_finalized`,
`409 interview_not_finished`, `422 invalid_turn`, `422 voice_session_mismatch`,
`422 voice_sdp_required`, `503 ai_unavailable`, and `502 interviewer_unavailable`.
Validation failures return `422`; unavailable owned resources return `404`. Errors use the existing
API error envelope. Failed jobs carry an error and remain retryable rather than pretending a draft
was created. Read the job response as well as the HTTP status when displaying generation progress.

### Consultant verification and source map

```powershell
uv run pytest app/tests/unit/test_consultant.py
# Requires the isolated PostgreSQL test service:
uv run pytest app/tests/integration/test_consultant.py
```

- Routes: `app/api/v1/consultant.py`; request contracts: `app/schemas/consultant.py`.
- Ownership, snapshots, and revisions: `app/services/consultant_service.py`.
- Versioned interview/writing policy: `app/prompts/consultant.py`.
- Structured generation and source validation: `app/services/consultant_writer.py`.
- Durable worker: `app/workers/consultant.py`.
- Additive schema: `alembic/versions/20261017_0016_consultant_experience.py`.
- Human voice evaluation fixtures: `app/tests/fixtures/consultant_voice_eval.json`.

Mocked tests do not establish real microphone reliability or voice quality. Validate a real provider
session and have consultants review the evaluation cases before broad release. Application transcript
text is retained with the article; this implementation does not store raw audio. Keep transcript
contents out of routine logs and analytics.
