# Render backend deployment

This prepares one backend web service containing REST and MCP. It does not host
the Vite frontend. No deployment, commit or push is performed by these files.

Run from the repository root; leave Render's **Root Directory** blank.

Build command:

```sh
python -m pip install -r backend/requirements.txt
```

Start command (Render's Linux shell expands `$PORT`):

```sh
python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT
```

The root `.python-version` pins Python 3.12.4, matching the verified local
interpreter. Do not set `PYTHON_VERSION` unless deliberately overriding this pin.
Render supplies `PORT`. The root `render.yaml` records equivalent Blueprint
settings, a paid Starter instance, `/health` and disabled automatic deployments.
The manual Web Service flow below requires entering these settings yourself.
See Render's [FastAPI instructions](https://render.com/docs/deploy-fastapi),
[Python version rules](https://render.com/docs/python-version) and
[Blueprint reference](https://render.com/docs/blueprint-spec).

## Environment variables

Set these variable names privately in Render's **Environment** page:

- `APP_ENV`
- `DATABASE_URL`
- `JWT_SECRET`
- `MCP_SERVER_URL`
- `MCP_ALLOWED_HOSTS`
- `MCP_ALLOWED_ORIGINS`
- `FRONTEND_URL`

Use production mode for `APP_ENV`. Supply the existing Neon connection URL,
retaining its SSL query parameters, and a private random JWT signing secret of
at least 32 UTF-8 bytes. Do not upload `.env` or paste credentials into Git/logs.

`MCP_SERVER_URL` is the service's public HTTPS URL ending in `/mcp`.
`MCP_ALLOWED_HOSTS` is a JSON array containing the **bare Render hostname**:
no scheme, port, path, trailing slash or wildcard. Use the exact hostname Render
assigns, including any suffix; a service name alone is insufficient.
`MCP_ALLOWED_ORIGINS` is a JSON array of explicitly permitted browser origins
(scheme and hostname, plus port when needed), without paths or trailing slashes.
An empty array permits no browser origins; non-browser MCP clients omit Origin.
`FRONTEND_URL` is the frontend's browser origin, which may still be the local
Vite origin until the frontend is hosted. Add that origin to the MCP allowlist
only if browser MCP access is needed. Set both frontend-related variables
explicitly for the intended clients; never use wildcard host/origin access.

`CHECK_OPENING_HOURS` is optional and defaults off. Leave the legacy
`CORS_ORIGINS` override unset unless intentionally overriding `FRONTEND_URL`.
LLM settings remain deferred to Day 4. No DEV MCP tokens are used.

Production application creation refuses missing/short `JWT_SECRET` and
missing/invalid `DATABASE_URL`, with messages naming the setting and hiding
connection details. Development health-only startup still needs neither.
Production startup validates configuration without opening a database
connection. `/health` is liveness, not a database readiness check.

## Database prerequisite

Point to the already migrated and seeded Neon database, or prepare the intended
database separately through the reviewed migration/import workflow. The current
Alembic environment deliberately allows development configuration only. Do not
add migrations or imports to Render's build/start commands: neither startup nor
build creates tables or imports data. The eval-token/search smoke needs the
existing 13 application tables and imported Bengaluru catalogue.

## Dashboard steps

1. Review these local changes. Publish them to the intended GitHub branch only
   when you approve doing so; Render cannot read uncommitted local files.
2. Open the Render dashboard and choose **New > Web Service**. Connect
   `abhi0007-tech/Twiggy-genie` and select the branch containing these changes.
3. Choose **Python 3**, a unique service name, and a region near the Neon
   database. Leave **Root Directory** blank. Select a paid always-on instance
   (Starter in `render.yaml`), as required by `docs/PLAN.md`.
4. Paste the build and start commands above. Set **Health Check Path** to
   `/health`. Disable **Auto-Deploy** (in Advanced or the service Settings).
5. Add the seven environment variables above. Use the actual assigned public
   hostname for MCP. If Render only reveals it after service creation, finish
   the MCP URL/host entries once it appears, then manually redeploy before
   testing MCP. Keep host validation enabled throughout.
6. Click **Create Web Service** when ready to deploy. Check that the build
   installs successfully and Uvicorn starts. Confirm Auto-Deploy is off in
   Settings before publishing any later changes.
7. Verify the assigned service URL and environment configuration. After any
   correction, save the environment and manually deploy the selected commit.
   Wait for the service to become live and open its `/health` URL.
8. Send the HTTPS base URL in chat. The live smoke script will be run only after
   you provide it; no Render deployment has been tested during preparation.

These steps follow Render's [Web Service guide](https://render.com/docs/web-services)
and [HTTP health-check instructions](https://render.com/docs/health-checks).

## Live smoke check

From the repository root, with backend dependencies installed:

```powershell
.\.venv\Scripts\python.exe scripts/smoke_live.py <BASE_URL>
```

Replace `<BASE_URL>` with the HTTPS service URL without a path. On Linux/macOS,
use `.venv/bin/python`. The script does not read `.env` or import application
settings. It checks `/health`, posts a veg/peanut/Bengaluru/budget eval profile,
initializes Streamable HTTP at `/mcp`, lists the three existing tools, and calls
`search_restaurants`. Redirects are rejected. Exit code is zero only after all
checks pass; diagnostics omit tokens, response bodies and restaurant descriptions.

Each live run creates one new eval user, profile and address in the target
database. It does not edit existing records or delete test identities. Local
integration coverage uses the existing transaction/savepoint fixtures and rolls
back these writes. Search may legitimately return zero items; the count is
reported without claiming catalogue completeness. This smoke does not replace
the auth/isolation/host regression suite.

Render's Linux build and the actual public service remain **NOT VERIFIED** until
you deploy and supply the URL.
