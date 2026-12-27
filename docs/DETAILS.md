# Twiggy Genie: full details

The full project reference, moved here from the README on 27 Dec 2026 so the README could stay short.

An MCP-powered AI food ordering platform enabling conversational food discovery, personalized recommendations, secure checkout, and order tracking with dietary, allergen, and budget guardrails.

## Overview

Twiggy Genie lets you order food by chatting. Its three parts:
- **Commerce backend** (FastAPI, Neon PostgreSQL): restaurants, menus, cart, checkout and a simulated order lifecycle, with diet, allergen and budget rules enforced in code.
- **MCP server** at `/mcp`: 15 typed tools; no order is placed without a valid, unexpired confirmation id from a preview.
- **Genie**, a LangGraph agent with a React web app: streaming chat with a visible tool trace, an approval card, live tracking.

Live: app <https://twiggy-genie-web-ufs9.onrender.com>, backend <https://twiggy-genie-l87v.onrender.com>, MCP `https://twiggy-genie-l87v.onrender.com/mcp`.
See [ARCHITECTURE.md](../ARCHITECTURE.md), [How to sign in](#how-to-sign-in), [Quick start for graders](#quick-start-for-graders) and [Feature status](../README.md#feature-status).

## Quick start for graders

**1. Get a test token.** Each call creates a new user with that profile and an
address in the city; the token lasts seven days.

```bash
curl -X POST https://twiggy-genie-l87v.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

It returns `{"token": "..."}`. `diet` is `veg`, `eggetarian`, `nonveg` or `jain`;
`city` is Bengaluru, Mumbai, Delhi, Hyderabad, Pune or Chennai.

**2. Connect an MCP client** to `https://twiggy-genie-l87v.onrender.com/mcp`
(Streamable HTTP) with the header `Authorization: Bearer <token>`.

- MCP Inspector: run `npx @modelcontextprotocol/inspector`, set Transport Type to
  Streamable HTTP, the URL above, Connection Type to Via Proxy, and under
  Authentication the header `Authorization` with the value `Bearer <token>`.
- Claude Code:

  ```bash
  claude mcp add --transport http twiggy https://twiggy-genie-l87v.onrender.com/mcp \
    --header "Authorization: Bearer <token>"
  ```

**3. The eight required tools:** `search_restaurants`, `get_menu`, `add_to_cart`,
`view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`
(examples under "MCP tools" below).

**4. The order flow:** `search_restaurants` → `get_menu` → `add_to_cart` →
`view_cart` → `preview_order` (returns a five-minute `confirmation_id` and any
`warning_codes`) → `place_order` with that `confirmation_id` and the warnings in
`acknowledged_warnings` → `track_order` → `cancel_order` (allowed while PLACED,
ACCEPTED or PREPARING).

## How to sign in

**In the web app** (<https://twiggy-genie-web-ufs9.onrender.com>):
1. Choose **Create account** and enter an email and a password of 8 to 128
   characters. There's no other password rule and no email verification, so
   any well-formed address works and the account is ready at once. An email
   that's already registered is refused, and email matching ignores case.
2. Onboarding asks for your diet, allergies, an optional preferred budget, your
   city and a delivery address. Genie and the cart apply these to every order.
3. A sign-in lasts 30 minutes and is kept only for the browser tab. After it
   expires, or on any 401, the app goes back to the sign-in page.

**For graders and MCP clients** (no email or password):
`POST https://twiggy-genie-l87v.onrender.com/api/eval/token` with JSON such as
`{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}`
returns `{"token": "..."}`. It creates a new user with that profile and an
address in the city, and the token lasts seven days. Send it as
`Authorization: Bearer <token>` to `/mcp` or to the REST API. The allowed
values and a PowerShell example are under "Getting a test token from the live
URL" below. Each request creates a new user that stays in the database.

Feature status: moved to [README.md](../README.md#feature-status).

## Run locally

Python 3.12 (the audited interpreter is 3.12.4; newer versions are not verified), Node.js 20.19+ or 22.12+ with npm (22 recommended) and Git. The commands use PowerShell from the repository root; on macOS/Linux use `.venv/bin/python` and `npm`.

```powershell
git clone https://github.com/abhi0007-tech/Twiggy-genie.git twiggy-genie
Set-Location twiggy-genie
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # then fill it in
.\.venv\Scripts\python.exe -m alembic upgrade head            # a fresh database only
.\.venv\Scripts\python.exe -m data.seed.import_dataset --validate-only
.\.venv\Scripts\python.exe -m data.seed.import_dataset
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

- **Settings:** [`.env.example`](../.env.example) lists every setting with its default. `backend/config.py` loads the root `.env` from any working directory; environment variables override it and blank values use the defaults. `.env` is git-ignored. Secrets are `SecretStr`, masked in logs and settings dumps.
- **Required:** `DATABASE_URL` (your own Neon PostgreSQL URL, keeping `sslmode=require`) and `JWT_SECRET` (at least 32 bytes). With `APP_ENV=production` the app refuses to start without them; in development `/health` works without them. Genie needs `LLM_PROVIDER=google_genai`, `LLM_MODEL=gemini-3.5-flash-lite` and `LLM_API_KEY`; a missing one fails with an error that names the setting, never its value.
- **Optional:** `MCP_SERVER_URL`, `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` (JSON arrays); `FRONTEND_URL` sets CORS, and `CORS_ORIGINS` is a comma-separated override; `CHECK_OPENING_HOURS=true` also enforces opening hours in Indian time (a false `is_open` always closes a restaurant); `CHAT_STREAM_HEARTBEAT_SECONDS` (default 15).
- **Check it:** <http://127.0.0.1:8000/health> returns `{"status":"healthy"}`; API docs are at `/docs`.
- **Database:** Alembic revision `0002_cart_eta_source`, 13 application tables ([docs/SCHEMA.md](SCHEMA.md)). App start-up never connects, creates tables or migrates.
- **Dataset:** put the organizer's `twiggy_genie_v1` bundle, unchanged, in `data/raw/twiggy_genie_v1` (git-ignored). Without the bundle, the same validated files are in this repository's [historical snapshot](https://github.com/abhi0007-tech/Twiggy-genie/tree/c0d646cbe35b89de280bc9cd789e020dfb95e21b/data/raw/twiggy_genie_v1), a repository copy rather than a verified organizer download. The import is one transaction and safe to repeat: 120 restaurants, 3,000 dishes, six cities, 40 intents, nine closed restaurants, 430 spice-zero dishes and eight flagged restaurants (R007, R023, R041, R058, R077, R096, R111, R118); a second import changes nothing. Details: [docs/DATA_IMPORT.md](DATA_IMPORT.md).

**Web app.** In a second terminal: `cd frontend`, `npm.cmd ci`, `npm.cmd run dev`, then open <http://localhost:5173> (the port is fixed because it is the backend's default CORS origin). `VITE_API_BASE_URL` in `frontend/.env` (default `http://127.0.0.1:8000`, copied from `frontend/.env.example`) is the only setting; it is built into the bundle, so it must only hold the public backend URL. `npm.cmd run build` builds into `frontend/dist`. Screens: `/login` and `/register`; `/onboarding` (diet, allergens, preferred budget, first address); `/` with the chat (tool steps, approval cards), direct search with menus and the cart panel, which becomes order tracking with Cancel until the order is out for delivery (PLACED, ACCEPTED or PREPARING, about the first 90 s); `/profile`. On phones (under 640 px) the cart and tracking open as a bottom sheet. A sign-in lasts 30 minutes for the current tab, and any 401 returns to sign-in.

**Tests.** `.\.venv\Scripts\python.exe -m pytest backend/tests -q` runs the local tests; add `--run-neon -W error` for the database tests, which roll back every write they make (they need a stable connection to Neon). Also `pip check` and `npm.cmd --prefix frontend run build`. Agent tests use a scripted fake model. If Windows denies pytest's temporary directory, pass `--basetemp` with a folder under `.cache/`. The latest full result is under Feature status.

## MCP tools

Streamable HTTP at exactly `/mcp`. Every call needs `Authorization: Bearer <token>` (a login or eval token); the user always comes from the token, and no tool accepts a user ID. Success is in `data`. A rejection has `isError: true` and a fixed `error.code`, for example `INVALID_ARGUMENTS`, `ALLERGEN_VIOLATION` or `CONFIRMATION_EXPIRED`; unexpected failures return `INTERNAL_ERROR` without details. A missing or bad token gets 401, and a Host not in `MCP_ALLOWED_HOSTS` gets 421.

| Tool | One-line example |
| --- | --- |
| `search_restaurants` | `{"filters": {"cuisine": "Desserts", "max_price": 200, "limit": 10}}` finds safe dishes from open restaurants in your city. |
| `get_menu` | `{"request": {"restaurant_id": "R007"}}` returns the full menu, with each dish marked eligible, blocked or unverified. |
| `add_to_cart` | `{"request": {"dish_id": "D0153", "quantity": 2, "budget_limit": 400}}` adds a dish and sets a hard limit, which can only be tightened later. |
| `view_cart` | `{}` returns items, total, delivery minutes, limits and version. |
| `preview_order` | `{"request": {}}` returns a five-minute `confirmation_id`, the total and `warning_codes`. |
| `place_order` | `{"request": {"confirmation_id": "<from preview>", "acknowledged_warnings": ["HIGH_VALUE"]}}` places the order once. |
| `track_order` | `{"request": {"order_id": "<from place_order>"}}` returns the status and history. |
| `cancel_order` | `{"request": {"order_id": "<from place_order>"}}` cancels while the order is PLACED, ACCEPTED or PREPARING. |

The server also has `get_user_profile`, `update_cart_item`, `remove_from_cart`, `replace_cart_item`, `update_cart_constraints`, `list_orders` and `clear_cart`. Over MCP, `clear_cart` changes nothing and returns `APPROVAL_REQUIRED`. A confirmation is refused when it is missing or made up (`CONFIRMATION_NOT_FOUND`), from before a cart change (`CART_CHANGED`), already used (`CONFIRMATION_USED`), expired (`CONFIRMATION_EXPIRED`) or not the latest preview, or when a warning is not acknowledged (`WARNINGS_NOT_ACKNOWLEDGED`). Search, menus and the cart run the same service code as REST. With `langchain-mcp-adapters`, use `MultiServerMCPClient` with `transport="streamable_http"`, one connection per user's token; typed results are in the tool message's artifact.

### Getting a test token from the live URL

Each request creates a new, persistent eval user. The token lasts seven days. This PowerShell copies it to the clipboard without printing it:

```powershell
$evalInput = @{ diet = 'veg'; allergens = @('peanut'); city = 'Bengaluru'; budget = 500 } | ConvertTo-Json -Compress
$evalSession = Invoke-RestMethod -Method Post -Uri 'https://twiggy-genie-l87v.onrender.com/api/eval/token' -ContentType 'application/json' -Body $evalInput
Set-Clipboard -Value ('Bearer ' + $evalSession.token)
```

`diet` is one of `veg`, `eggetarian`, `nonveg` or `jain`. `city` is one of Bengaluru, Mumbai, Delhi, Hyderabad, Pune or Chennai. `budget` is a number, and `allergens` is a list of words. The step-by-step MCP Inspector flow against a local server is in [docs/BUILD_LOG.md](BUILD_LOG.md#running-the-full-flow-in-mcp-inspector).

## Agent and guardrails

**Genie in short**
- **What it is:** a LangGraph agent (`backend/agent/`) that talks to the store only through the user's own `/mcp` connection, like any external assistant. The model is `gemini-3.5-flash-lite`.
- **What the model can do:** it gets 14 tools. It can search, read menus, change the cart, preview, track and list orders, tighten a limit (`tighten_limit`), add a chat allergy (`add_chat_allergy`) and ask the user to approve something (`ask_user_approval`, which runs nothing).
- **What it can never do:** place or cancel an order, clear the cart, or raise or remove a limit. Those run in application code only, after an exact "yes" or the Confirm button (`backend/approval/`). A call to any other tool name gets `TOOL_NOT_AVAILABLE`.
- **Who enforces the rules:** the services enforce every rule (diet, allergens, city, open restaurant, hard limits, warnings). The prompt only guides the model.
- **A turn:** at most 8 tool steps. When the cart changes, the app itself previews it and asks for approval. A reply that claims an order the app didn't place is replaced.
- **Memory:** each conversation's messages are stored and the last 20 are replayed, so "make it two" works. Chat allergies and the pending approval are stored on the conversation; a new chat starts with no chat allergies and resets the cart's request limits.

**Approvals.** One pending approval per conversation, voided by any cart change, expiry or use. It counts only if the whole message is exactly `yes`, `confirm`, `haan`, `yes please` or `confirm order` (case, end spaces and one trailing `.` or `!` ignored) while something is pending; anything else goes to the model. Warnings are listed first, and a second exact yes or Confirm with "I understand" ticked acknowledges them. Code then calls `place_order` with the stored confirmation id and warning codes. Confirm and Decline are `POST /api/chat/{conversation_id}/approve` and `/decline`. Clearing the cart, raising a limit, cancelling an order and saving a chat allergy to the profile go through the same approval.

**Model calls.** HTTP 429, 503 and dropped connections are retried (waits of at most 30 s, three tries), then end in a clear error (`LLM_RATE_LIMITED` or `LLM_UNAVAILABLE`); 401 and 403 are never retried. The model uses fixed sampling, so the same prompt can give different replies; treat one run as a sample.

**Guardrails** (`backend/guardrails/diet_allergens.py`, used by search, menus, cart and checkout):

| Status | Reason code | Meaning |
| --- | --- | --- |
| `eligible` | `ELIGIBLE` | Diet and requested allergen checks pass. |
| `blocked` | `DIET_VIOLATION` | Dish conflicts with the selected diet. |
| `blocked` | `ALLERGEN_VIOLATION` | Requested allergen is declared, or fish/unknown allergen is named in the dish. |
| `unverified` | `UNKNOWN_ALLERGEN` | An unknown allergen was requested and is not named; absence cannot be verified. |

- **Diet:** veg accepts only `veg`; eggetarian accepts `veg` and `egg`; nonveg accepts all; Jain uses only the `jain_friendly` flag. Allergy words are normalized with explicit aliases (`seafood` means shellfish and fish; fish is checked against dish names). Checked across all 3,000 dishes for four diets and twelve allergy profiles (`test_guardrails_catalogue.py`).
- **Cart:** one restaurant per cart, in the user's city, open. The profile budget is soft (`PROFILE_BUDGET_EXCEEDED`); a budget or delivery limit said in chat is hard (`BUDGET_EXCEEDED`, `ETA_EXCEEDED`) and can only be tightened (`LIMIT_LOOSENING_NOT_ALLOWED`); a cart line holds at most 50 of one dish (`INVALID_QUANTITY`); a total above ₹2,000 adds `HIGH_TOTAL`.
- **Preview warnings:** `OVER_DEFAULT_BUDGET`, `HIGH_VALUE` (above ₹2,000) and `ALLERGEN_UNVERIFIED` must all be acknowledged.
- **Delivery time:** preparation minutes plus the haversine distance in km × 60/25 from the selected address.
- **Injected text:** restaurant descriptions are never read from the database or put in a schema, so they cannot reach the model. Tool results are treated as data, not instructions.
- **Chat allergies:** sent by the app in the `X-Twiggy-Conversation` header, which the model can't reach; they only add restrictions, to every search, menu, cart and preview call.

Evals: moved to [README.md](../README.md#evals).

## Deploying

`render.yaml` describes two Render services: the backend web service `twiggy-genie` and the static site `twiggy-genie-web`. Auto-deploy is off for both, so deploy each by hand. The backend is pinned to Singapore, next to the Neon database. Variables with no value in `render.yaml` are set in the Render dashboard and never committed. Step-by-step notes: [docs/RENDER.md](RENDER.md).

1. **Backend first:** set `APP_ENV=production`, `DATABASE_URL`, `JWT_SECRET`, `LLM_API_KEY` (`LLM_PROVIDER` and `LLM_MODEL` are in `render.yaml`), `MCP_SERVER_URL=https://<backend host>/mcp` and `MCP_ALLOWED_HOSTS=["<backend host>"]` (`MCP_ALLOWED_ORIGINS` is `[]`: no browser calls `/mcp`). Deploy, check `/health`, then run `python scripts/smoke_live.py https://<backend host>`, which leaves one eval user and one cancelled order.
2. **Then the frontend:** set `VITE_API_BASE_URL=https://<backend host>` (no trailing slash; it is built in, so a change needs a new deploy).
3. **Connect them:** set the backend's `FRONTEND_URL=https://<frontend host>` and redeploy it; until then CORS refuses the browser.
4. **Check:** open the frontend in a private window, sign in, and reload on `/login` to check the rewrite.

The backend runs on Render's free plan. A free service sleeps after 15 minutes with no requests, and the first request after that gets a 502 or waits about 40 seconds while it starts again. An external pinger (for example cron-job.org) sends `GET /health` every 5 minutes to keep it awake.

| Service | URL |
| --- | --- |
| Web app | <https://twiggy-genie-web-ufs9.onrender.com> |
| Backend | <https://twiggy-genie-l87v.onrender.com> (health at `/health`) |
| MCP server | `https://twiggy-genie-l87v.onrender.com/mcp` |

Checked against the live backend on 27 Dec 2026: `scripts/smoke_live.py` 13/13 (health, eval token, tool list, search, `get_menu`, `add_to_cart`, `view_cart`, `clear_cart` refused without approval, `preview_order`, `place_order`, reuse of a used confirmation refused, `track_order`, `cancel_order`); an external client using the official MCP SDK over Streamable HTTP 15/15 (initialize 0.42 s, 15 tools listed, first call 0.21 s; a peanut dish `ALLERGEN_VIOLATION` with the cart left empty, a closed restaurant `RESTAURANT_CLOSED`, no or made-up id `INVALID_ARGUMENTS`, an id from before a cart change `CART_CHANGED`; then a fresh preview placed the order and it was cancelled); the web app's build calls the live backend, `/login`, `/profile` and `/workspace` load on a direct visit, and CORS allows the web app. Each run leaves its eval user, and an order it cancelled, in the database. The earlier backend `twiggy-genie-o360.onrender.com` (Oregon) named in the build log was replaced on 27 Dec 2026.

**Final live pass, 27 Dec 2026** (deployed `5d37831`): 46 checks passed, 2 failed, 1 not verified.
- **Versions:** 15 tools with input and output schemas; `cancel_order` describes PLACED, ACCEPTED or PREPARING; quantity 51 is refused with `INVALID_QUANTITY`, 50 is accepted, and one more on top of 50 is refused.
- **MCP SDK client:** `smoke_live.py` 13/13; diet and allergen traps for veg, Jain and eggetarian profiles, 18 of 18 refused with the right code and no slips in three 100-result searches; a closed restaurant `RESTAURANT_CLOSED`; a missing, made-up, stale, reused or expired (316 s) confirmation refused; two simultaneous `place_order` calls with one id placed one order; cancel while PREPARING; an order tracked to DELIVERED; cancel after DELIVERED refused.
- **Genie in the browser:** the brief's example request; "order something" got exactly one question; "show me my order" showed the review card; "make it two"; Confirm on the card placed one order; a bare "yes" with an empty cart placed nothing; Hinglish; the injected restaurant changed nothing.
- **Reliability:** after 10 idle minutes with the pinger on, `/health` 0.56 s, MCP initialize 0.9 s, the first chat reply after 1 s (8 s in total); no 502. Two cold starts did happen (see Known limitations).

Not yet checked on the live site: voice, and MCP Inspector or Claude Desktop (NOT VERIFIED).

Known limitations: moved to [README.md](../README.md#known-limitations).

AI usage log: moved to [README.md](../README.md#ai-usage-log).

## Links

- [ARCHITECTURE.md](../ARCHITECTURE.md): module roles and what is not built.
- [docs/BUILD_LOG.md](BUILD_LOG.md): the dated build log, every eval table and the full earlier README reference sections.
- [docs/RENDER.md](RENDER.md): Render setup. [docs/SCHEMA.md](SCHEMA.md): schema and migrations. [docs/DATA_IMPORT.md](DATA_IMPORT.md): dataset validation and import. [docs/MCP_DEPENDENCIES.md](MCP_DEPENDENCIES.md): MCP dependency notes.
- [evals/results/](../evals/results/): every saved eval report. [`.env.example`](../.env.example) and [`frontend/.env.example`](../frontend/.env.example): settings.
