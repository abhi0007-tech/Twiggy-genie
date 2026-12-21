# Twiggy Genie architecture

Twiggy Genie is a modular monolith: one Python backend owns the commerce API
and will host the MCP server and LangGraph agent. A separate React frontend
provides the browser interface.

## Current implementation

- `backend/main.py`: FastAPI application, development CORS, production signing-key
  guard, validation-error redaction and `GET /health`.
- `backend/api/auth.py` and `backend/schemas/auth.py`: register/login routes and
  input/public response schemas; the existing nullable `User` fields are reused.
- `backend/api/profile.py` and `backend/schemas/profile.py`: token-scoped profile
  and address APIs, typed input/response validation and six-city restrictions.
  Missing coordinates reuse `backend.locations.get_city_default_coordinates`;
  no profile/address migration or additional table is needed.
- `backend/auth.py`: Argon2id password hashing, 30-minute HS256 JWTs, a shared
  token-to-user resolver for REST/future MCP and a REST bearer dependency.
- `backend/config.py`: typed configuration from environment variables and the
  root `.env`, with optional secrets and local non-secret defaults.
- `backend/database.py`: lazy synchronous SQLAlchemy/psycopg engine, session
  factory, shared declarative base, and closing FastAPI session dependency.
- `backend/models/`: the 13-table commerce and conversation schema with snapshots
  and database constraints; see [schema notes](docs/SCHEMA.md).
- `backend/migrations/` and `alembic.ini`: initial Alembic revision and a
  development-only online migration guard.
- `backend/tests/`: isolated settings, database, health, CORS, and dependency
  tests, plus opt-in Neon connection and rollback-based constraint tests.
- `frontend/`: React with JavaScript, Vite, and Tailwind CSS through its Vite plugin.

The frontend development server uses port 5173 and the backend uses port 8000.
Only `http://localhost:5173` and `http://127.0.0.1:5173` are allowed by default
for cross-origin GET, POST, PUT and DELETE requests. `FRONTEND_URL` changes the frontend origin;
the existing `CORS_ORIGINS` override remains supported. Environment variables
take precedence over the root `.env`. Loading configuration does not connect
to databases, call an LLM, or enable MCP access checks. Database connections
are opened only when used. App startup does not create tables or run migrations.
Production startup requires a private `JWT_SECRET` of at least 32 UTF-8 bytes.
Development health checks can run without it; auth endpoints then return 503.
User identity is resolved from a verified JWT subject, never a caller-supplied
user ID. Password hashes stay internal; authentication responses explicitly expose
only user ID/email. Profile reads/writes and address ownership queries always use
the authenticated user's ID. Profile/address input rejects extra fields and query
parameters, so callers cannot supply an owner. Missing and foreign addresses
return the same 404. API tests wrap route commits in savepoints under outer
transactions and roll back their writes.

## Reserved modules

Most packages reserve space for future functionality. Authentication routes and
schemas are implemented alongside the existing models:

| Package | Intended responsibility |
| --- | --- |
| `api` | Authentication, profile and address routes; future commerce routes |
| `models` | Implemented SQLAlchemy persistence schema |
| `schemas` | Authentication/profile/address schemas; future commerce schemas |
| `services` | Commerce business logic |
| `guardrails` | Dietary, allergen, and budget checks |
| `mcp_server` | MCP server and tools |
| `agent` | LangGraph agent workflows |
| `approval` | Human approval handling |
| `simulator` | Simulated commerce integrations |

`data/raw` and `data/seed` reserve space for data sources and seed data.
`evals/sample_cases`, `evals/custom_cases`, and `evals/results` reserve space
for evaluation inputs and outputs. `.gitkeep` files preserve empty directories.

MCP tools, agent workflows, and commerce business logic remain unimplemented.
MCP, LangChain MCP adapters, and LangGraph
dependencies are installed and pinned; the corresponding modules remain empty.
See [MCP dependency verification](docs/MCP_DEPENDENCIES.md) for installed APIs
and integration notes.
