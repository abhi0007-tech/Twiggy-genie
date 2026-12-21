# Twiggy-genie
An MCP-powered AI food ordering platform enabling conversational food discovery, personalized recommendations, secure checkout, and order tracking with dietary, allergen, and budget guardrails.

## Day 1: project foundation

The current implementation is a FastAPI health endpoint and a minimal React
frontend. The remaining backend modules are empty Python packages reserved for
later implementation. See [ARCHITECTURE.md](ARCHITECTURE.md) for module roles.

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
| `DATABASE_URL` | Leave blank now; set your connection URL when persistence is implemented. |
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
Backend tests isolate configuration from the real `.env` and shell settings;
configuration tests use temporary files and synthetic values only.
On macOS/Linux, use `.venv/bin/python` in place of the Windows Python path
and `npm` in place of `npm.cmd`.
