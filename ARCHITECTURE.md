# Twiggy Genie architecture

Twiggy Genie is a modular monolith: one Python backend owns the commerce API
and will host the MCP server and LangGraph agent. A separate React frontend
provides the browser interface.

## Current implementation

- `backend/main.py`: FastAPI application, development CORS, and `GET /health`.
- `backend/tests/`: health contract and development CORS tests.
- `frontend/`: React with JavaScript, Vite, and Tailwind CSS through its Vite plugin.

The frontend development server uses port 5173 and the backend uses port 8000.
Only `http://localhost:5173` and `http://127.0.0.1:5173` are allowed by default
for cross-origin GET requests. `CORS_ORIGINS` can override this list.

## Reserved modules

These Python packages contain only initialization files. Their responsibilities
describe future work, not implemented functionality:

| Package | Intended responsibility |
| --- | --- |
| `api` | Commerce HTTP routes |
| `models` | Persistence models |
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

Authentication, persistence, MCP tools, agent workflows, and business logic
are outside this initialization step. MCP and LangGraph dependencies will be
added when those modules are implemented.
