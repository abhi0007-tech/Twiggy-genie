# Twiggy-genie
An MCP-powered AI food ordering platform enabling conversational food discovery, personalized recommendations, secure checkout, and order tracking with dietary, allergen, and budget guardrails.

## Day 1: project foundation

The current implementation includes a FastAPI health endpoint, a minimal React
frontend, and the initial 13-table database schema. Commerce services and the
agent remain unimplemented. See [ARCHITECTURE.md](ARCHITECTURE.md) for module roles.

## Prerequisites

- Python 3.12 or newer.
- Node.js 20.19+ or 22.12+ with npm (Node 22 recommended).
- Git.

Run the following PowerShell commands from the repository root.

## Backend

Create the local virtual environment and install dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
```

Start the backend from the repository root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

- Health: <http://127.0.0.1:8000/health> returns `{"status":"healthy"}`.
- API documentation: <http://127.0.0.1:8000/docs>.
- Development CORS allows `http://localhost:5173` and `http://127.0.0.1:5173`.

Optional local configuration:

```powershell
Copy-Item .env.example .env
# Edit .env, then use the normal backend start command above.
```

`backend/config.py` uses `pydantic-settings` to load the root `.env` automatically,
regardless of the working directory. Environment variables override `.env`, and
both override code defaults. Blank values fall back to defaults. Local `.env`
files are ignored by Git; `.env.example` is tracked and contains no secrets.
No database, API keys, or external services are required to start the app.

| Variables | What to fill in |
| --- | --- |
| `DATABASE_URL` | Set your Neon PostgreSQL connection URL for database access or the opt-in live test. It is optional for `/health`. |
| `JWT_SECRET` | Leave blank now; supply a strong random secret when authentication is implemented. |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | Leave blank now; set the selected provider, model, and API key when the agent is implemented. |
| `DEV_MCP_TOKEN_1`, `DEV_MCP_TOKEN_2` | Leave blank now; supply separate random development tokens when MCP token checks are implemented. |
| `MCP_SERVER_URL`, `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_ORIGINS` | Keep the local defaults for now; these are configuration placeholders, not an active MCP server or access checks. |
| `FRONTEND_URL`, `APP_ENV` | Keep the local defaults unless changing the frontend URL or application environment. |

MCP host and origin lists use JSON arrays, as shown in `.env.example`.
Database URLs, JWT secrets, API keys, and development tokens use `SecretStr`
so normal settings representations and JSON serialization mask their values.
Do not log raw environment variables or extracted secret values.

`FRONTEND_URL` determines HTTP CORS origins. The default also allows
`http://127.0.0.1:5173`. The existing comma-separated `CORS_ORIGINS` setting
remains available as an explicit override.

## PostgreSQL connection

Set `DATABASE_URL` privately in the root `.env` or environment to the connection
URL from Neon, including its TLS query parameters such as `sslmode=require`.
`backend/database.py` changes only `postgresql://` to `postgresql+psycopg://`;
the username, encoded password, hostname, database, and query parameters are
preserved. An existing `postgresql+psycopg://` URL also works.

The synchronous SQLAlchemy engine uses psycopg, `pool_pre_ping`, and a 10-second
connection timeout. The engine and session factory are cached and created only
on first database use. `Base` is the shared declarative base for the 13 models
registered by `backend.models`. Future routes can use `Depends(get_db)` with
`from backend.database import get_db`; this dependency always closes the session
and does not automatically commit. Missing or malformed URLs raise a clear
`DatabaseConfigurationError` with connection details hidden.

Alembic is configured through `alembic.ini` and `backend/migrations/`, using the
same settings and base metadata. The first revision is `0001_initial_schema`;
see [schema and migration notes](docs/SCHEMA.md). Online migrations require
`APP_ENV=development`. App startup does not connect, create tables, or run migrations.

Run the read-only Neon test explicitly:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_neon.py --run-neon -q --tb=no
```

This test requires a Neon hostname, executes `SELECT 1`, closes its connection,
and disposes its engine. Connection failures are reported without driver details
that could expose credentials. The ordinary test suite skips this live test.

## Frontend

In a second terminal, from the repository root:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open <http://localhost:5173>. The development server uses a fixed port so it
matches the backend CORS configuration. Tailwind CSS uses `@tailwindcss/vite`
and the CSS import in `src/index.css`; no separate PostCSS configuration is needed.

## Verification

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
.\.venv\Scripts\python.exe -m pip check
npm.cmd --prefix frontend run build
```

The frontend production build is generated in `frontend/dist/` (ignored by Git).
Local backend tests isolate configuration from the real `.env` and shell settings;
configuration tests use temporary files and synthetic values only. Only the
explicitly enabled `--run-neon` tests use the real database configuration.
Constraint tests require the migrated development schema and roll back every
test-owned write, including successful writes:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_neon_constraints.py --run-neon -q --tb=short
```

On macOS/Linux, use `.venv/bin/python` in place of the Windows Python path
and `npm` in place of `npm.cmd`.

## AI usage log

- 2026-12-21: Codex generated the 13 SQLAlchemy models, initial Alembic migration, schema notes, and rollback-based constraint tests from the project plan and inspected dataset fields.
