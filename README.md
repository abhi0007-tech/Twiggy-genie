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

Optional environment overrides:

```powershell
Copy-Item .env.example .env
# Edit .env, then start with:
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --env-file .env --host 127.0.0.1 --port 8000
```

The `.env` file is loaded only when `--env-file .env` is supplied. Shell
environment variables also work. Local `.env` files are ignored by Git.
No API keys or external services are required for this step.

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
On macOS/Linux, use `.venv/bin/python` in place of the Windows Python path
and `npm` in place of `npm.cmd`.
