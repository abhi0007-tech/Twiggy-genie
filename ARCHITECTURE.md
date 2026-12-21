# Twiggy Genie architecture

Twiggy Genie is a modular monolith: one Python backend owns the commerce API
and will host the MCP server and LangGraph agent. A separate React frontend
provides the browser interface.

## Current implementation

- `backend/main.py`: FastAPI application, development CORS, and `GET /health`.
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
for cross-origin GET requests. `FRONTEND_URL` changes the frontend origin;
the existing `CORS_ORIGINS` override remains supported. Environment variables
take precedence over the root `.env`. Loading configuration does not connect
to databases, call an LLM, or enable MCP access checks. Database connections
are opened only when used. App startup does not create tables or run migrations.

## Reserved modules

Except for the implemented `models` package, these packages reserve space for
future functionality:

| Package | Intended responsibility |
| --- | --- |
| `api` | Commerce HTTP routes |
| `models` | Implemented SQLAlchemy persistence schema |
| `schemas` | Request and response schemas |
| `services` | Commerce business logic |
| `guardrails` | Dietary, allergen, and budget checks |
| `mcp_server` | MCP server and tools |
| `agent` | LangGraph agent workflows |
| `approval` | Human approval handling |
| `simulator` | Simulated commerce integrations |

`data/raw` and `data/seed` reserve space for data sources and seed data.
`evals/sample_cases`, `evals/custom_cases`, and `evals/results` reserve space
for evaluation inputs and outputs. `.gitkeep` files preserve empty directories.

Authentication, MCP tools, agent workflows, and business logic remain unimplemented.
MCP, LangChain MCP adapters, and LangGraph
dependencies are installed and pinned; the corresponding modules remain empty.
See [MCP dependency verification](docs/MCP_DEPENDENCIES.md) for installed APIs
and integration notes.
