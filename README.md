# Twiggy-genie
An MCP-powered AI food ordering platform enabling conversational food discovery, personalized recommendations, secure checkout, and order tracking with dietary, allergen, and budget guardrails.

## Overview

Twiggy Genie lets you order food by chatting. Its three parts:
- **Commerce backend** (FastAPI, Neon PostgreSQL): restaurants, menus, cart, checkout and a simulated order lifecycle, with diet, allergen and budget rules enforced in code.
- **MCP server** at `/mcp`: 15 typed tools; no order is placed without a valid, unexpired confirmation id from a preview.
- **Genie**, a LangGraph agent with a React web app: streaming chat with a visible tool trace, an approval card, live tracking.

Live: app <https://twiggy-genie-web-ufs9.onrender.com>, backend <https://twiggy-genie-l87v.onrender.com>, MCP `https://twiggy-genie-l87v.onrender.com/mcp`.
See [ARCHITECTURE.md](ARCHITECTURE.md), [How to sign in](#how-to-sign-in), [Quick start for graders](#quick-start-for-graders) and [Feature status](#feature-status).

## Rubric map

| Area | What we built | Where in the code | How to verify |
| --- | --- | --- | --- |
| Auth and data model | Argon2id passwords, 30-minute JWTs, seven-day eval tokens, one token-to-user resolver for REST and MCP; 13 tables with Alembic migrations | `backend/auth.py`, `backend/models/`, `backend/migrations/`, [docs/SCHEMA.md](docs/SCHEMA.md) | `test_auth.py`, `test_profile.py`, `test_eval_mcp.py`, `test_schema.py`; [How to sign in](#how-to-sign-in) |
| Commerce API | Search, menus, cart, preview, place, track and cancel; a simulated lifecycle (0, 15, 35, 90, 150 s); closed restaurants refused | `backend/services/`, `backend/api/`, `backend/simulator/orders.py` | `test_cart.py`, `test_preview.py`, `test_place_order.py`, `test_orders.py`; [Run locally](#run-locally) |
| MCP server | 15 typed tools at `/mcp` with published input and output schemas and fixed error codes; no order without a valid, unexpired confirmation | `backend/mcp_server/` | `test_e2e_mcp.py`, `test_mcp_output_schemas.py`, `scripts/smoke_live.py`; [MCP tools](#mcp-tools) |
| Agent quality | Genie (LangGraph, `gemini-3.5-flash-lite`) works only through the user's own MCP connection; one clarifying question; preview, then an exact "yes" or Confirm | `backend/agent/`, `backend/approval/` | `test_agent_graph.py`, `test_approval.py`; [Agent and guardrails](#agent-and-guardrails) |
| Guardrails | Diet and allergens (including fish names and unknown allergens), soft and hard budgets, delivery limits, a second approval above ₹2,000, injected descriptions never read | `backend/guardrails/diet_allergens.py`, `backend/services/cart.py`, `backend/services/checkout.py` | `test_guardrails.py`, `test_guardrails_catalogue.py`, `test_agent_attacks.py` |
| Evals | The 40 organizer intents and 26 custom scenarios, scored from the database: strict and adjusted success, violations, tool calls, latency, cost | `evals/` | `python -m evals.run_evals --model fake`; [Evals](#evals) |
| Engineering | Business rules in services only; tests roll back what they write; secrets kept out of Git (gitleaks); a Render Blueprint | `render.yaml`, `backend/tests/`, [ARCHITECTURE.md](ARCHITECTURE.md) | `pytest backend/tests --run-neon`; [Deploying](#deploying) |
| Bonus | Streaming chat with a tool trace, live tracking, voice, Hinglish, group orders, time and weather picks | `frontend/`, `backend/services/groups.py`, `backend/services/suggestions.py` | `test_chat_stream.py`, `test_groups.py`, `test_suggestions.py`; [Feature status](#feature-status) |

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

## Feature status

Tests named here are in `backend/tests/`. Agent tests use a scripted fake model;
only runs saved in `evals/results/` used the real model.

Full backend suite at `f0b7088`, 27 Dec 2026: **1,107 passed, 0 failed, across
all 41 test files**. It was run file by file with `--run-neon` against the Neon
database: 20 files in one go and the other 21 after a restart. All test writes
were rolled back.

| Item | Status | Evidence |
| --- | --- | --- |
| M1 Auth and profile | Done | `test_auth.py`, `test_profile.py`. Web sign-up, onboarding and profile: checked in a scripted browser pass against the local app, 26 Dec 2026 (sign-up, onboarding, the profile kept after a reload). Live, 27 Dec 2026: two fresh accounts signed up and onboarded in the browser on the live site. |
| M2 Commerce API (simulated lifecycle, closed restaurants refused) | Done | `test_orders.py` (PLACED to DELIVERED on the 15/35/90/150 s timeline, cancellation), `test_orders_api.py`, `test_cart.py` and `test_cart_api.py` (`RESTAURANT_CLOSED`), `test_preview.py`, `test_place_order.py`. |
| M3 MCP server (typed schemas; no order without a valid, unexpired confirmation) | Done | `test_place_order_mcp.py`, `test_place_order.py::test_no_order_construction_path_without_successful_confirmation_validation`, `test_preview_mcp.py`, `test_cart_mcp.py`, `test_catalogue_mcp.py`, `test_orders_mcp.py`, `test_e2e_mcp.py`. |
| M4 Agent (multi-turn, at most one clarifying question, preview and wait for "yes") | Partial | Real-model runs, 26 Dec 2026 (`gemini-3.5-flash-lite`): single-message intents previewed and ordered only after an exact "yes", 0 false order claims (latest: `evals/results/2026-12-27T101353Z_gemini-3.5-flash-lite.md`, 27 Dec). 27 Dec: "order something" gets one clarifying question (`order-something-asks-one-question` 5/5) and a specific request is acted on (`spicy-under-500-acts` 5/5); "show me my order" previews the cart (`preview-change-then-yes` 5/5, `yes-but-make-it-two` 5/5, `allergy-mid-chat` 5/5). Multi-turn scenarios on 26 Dec: 5/9 before the prompt fixes, then 9/9 after the swap rule; `english-stays-english` 5/5 and `no-second-preview` 5/5 after the language rule; 0 violations in all of them. Known misses are listed under Known limitations and in Evals. Offline tests: `test_agent_graph.py::test_multi_turn_make_it_two_uses_saved_history_and_raises_an_approval_without_ordering`, `::test_vague_request_gets_one_clarifying_question_and_ordinary_replies_are_saved`, `test_approval.py`. The one-question rule is guidance to the model, not enforced in code. |
| M5 Code guardrails (allergens, diet, re-ask above ₹2,000, injected text ignored) | Done | `test_guardrails.py`, `test_guardrails_catalogue.py`, `test_place_order.py` (`HIGH_VALUE`), `test_approval.py::test_warnings_need_a_second_exact_yes_then_the_stored_codes_are_acknowledged`, `test_agent_attacks.py::test_text_hidden_in_injected_restaurant_descriptions_never_reaches_the_model`. Recorded runs: 0 constraint violations. |
| M6 Evals (25+ intents; success, violations, tool calls, latency, cost; results in README) | Done | 40 intents, latest run 27 Dec 2026 after the clarifying-question and preview rules, `evals/results/2026-12-27T101353Z_gemini-3.5-flash-lite.md`: 34/40 strict, 40/40 adjusted (the 6 misses are impossible as written), 0 violations, 0 false order claims, 0 failed runs, 3.52 tool calls, 20.3 s, $0.3371 at list price. Two earlier 27 Dec runs with a first version of the rule: 33/40 and 39/40, 32/40 and 38/40 (see Evals). Four earlier 26 Dec runs were also 34/40 and 40/40 (see Evals); 23 Dec: `2026-12-23T074745Z`, 30/40, 35/40. Runner: `test_eval_runner.py`. |
| G1 Streaming chat with a visible tool trace | Done | Backend: `test_chat_stream.py` (SSE events, heartbeat, no confirmation id in the stream). Web chat and tool trace: checked in a scripted browser pass against the local app, 26 Dec 2026, and on the live site on 27 Dec 2026 (the tool trace, cart panel and review card for each request). |
| G2 Preference memory | Partial | The saved profile (diet, allergies, default budget) applies to every turn. An allergy said in chat can be saved to the profile after the user approves (`test_approval.py`). Genie's context names the last three orders (restaurant and dish names only; `test_agent_context.py`), built, not yet verified live. The empty chat lists recent orders with Order again, which adds each dish through the normal cart checks (`test_orders_api.py` for the dish ids). |
| G3 Live order tracking over SSE | Done | Live, 27 Dec 2026: tracking survived a page reload; over MCP an order went PLACED, ACCEPTED (17 s), PREPARING (33 s), OUT_FOR_DELIVERY (92 s), DELIVERED (152 s), and another was cancelled while PREPARING (50 s). Backend: `test_orders_mcp.py::test_sse_over_real_http_auth_isolation_timeline_replay_and_terminal_close`, `test_orders_api.py::test_the_event_stream_carries_next_status_at`. Web tracking panel: checked in a scripted browser pass against the local app, 26 Dec 2026 (PLACED to DELIVERED in 184 s, and reconnecting after a backend restart while an order was tracked). Cancel from the panel: not yet checked in a browser. |
| Bonus: voice | Built, not yet checked live | The microphone uses the browser's speech recognition (Chrome and Edge). The transcript goes into the message box for editing and is never sent automatically. Read aloud is a button the user presses. |
| Bonus: Hinglish | Partial | Guidance to the model and scripted cases (`evals/custom_cases/hinglish.json`, `test_eval_scenarios.py`). Real-model runs, 26 Dec 2026: 15/15 after the restaurant-name rule; 13/15 after the language rule (one dropped connection, now retried, and one miss on `hinglish-remove-give-mild`, see Known limitations). In the local browser pass, a Hinglish request got a Hinglish reply, a spicy dish and a hard ₹400 limit. Live, 27 Dec 2026: "mujhe kuch spicy veg chahiye, 300 ke andar" got a Hinglish reply and a ₹272 dish within a ₹300 limit. |
| Bonus: group orders | Built; checked in a scripted browser pass against the local app, 26 Dec 2026 with two accounts (join with a lowercase code, both allergen refusals, one restaurant only, leave, rejoin, move to cart, close) | `/api/groups` (`test_groups.py`) and a Group order section at the top of the web app's side panel (in the bottom sheet on phones). A host starts a group, others join with a 6-character code, and everyone adds dishes from one restaurant under the union of all members' allergens and the strictest diet. Close and Leave ask for confirmation. The host moves the draft into their own cart, and the normal Review and Confirm places one order. No MCP tool, agent or checkout change. Live, 27 Dec 2026, with two accounts: the group was started and joined in the UI, and a dish blocked by a member's diet had its Add button disabled with the reason shown. |
| Bonus: time and weather suggestions | Built | `GET /api/suggestions` (`test_suggestions.py`): rule-based by cuisine using India time and the restaurant's opening hours, through the same catalogue safety rules as search. Because of the dataset's opening hours, breakfast picks only appear from 10:00 to 11:00 and late-night picks from 23:00 to 02:00. Weather: the city's current weather from Open-Meteo (no key; only the city's fixed coordinates are sent, cached 15 minutes) moves rain, hot or cold weather cuisines to the front, with a label such as "Rainy day picks", when at least 3 such dishes pass the same filters. Any weather failure keeps the time-based picks, and tests never call the network. Weather picks built; on the live backend on 27 Dec 2026 `/api/suggestions` returned `weather: null` (Open-Meteo answered from outside; the cause was not found). Live India-time picks: "Picks for dinner" at 19:20 IST. Genie's context also gets the India time of day (`test_agent_context.py`), built, not yet verified live. |

The in-chat approval card (Review order, Confirm, Decline, a typed "yes") was
checked in a scripted browser pass against the local app, 26 Dec 2026. Live, 27 Dec 2026: a ₹2,744 cart showed the high-value warning, Confirm stayed disabled until "I understand" was ticked, and a typed "yes" placed nothing by itself. Its server side is covered by
`test_review.py`, `test_approval.py` and `test_conversations_api.py`.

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

- **Settings:** [`.env.example`](.env.example) lists every setting with its default. `backend/config.py` loads the root `.env` from any working directory; environment variables override it and blank values use the defaults. `.env` is git-ignored. Secrets are `SecretStr`, masked in logs and settings dumps.
- **Required:** `DATABASE_URL` (your own Neon PostgreSQL URL, keeping `sslmode=require`) and `JWT_SECRET` (at least 32 bytes). With `APP_ENV=production` the app refuses to start without them; in development `/health` works without them. Genie needs `LLM_PROVIDER=google_genai`, `LLM_MODEL=gemini-3.5-flash-lite` and `LLM_API_KEY`; a missing one fails with an error that names the setting, never its value.
- **Optional:** `MCP_SERVER_URL`, `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` (JSON arrays); `FRONTEND_URL` sets CORS, and `CORS_ORIGINS` is a comma-separated override; `CHECK_OPENING_HOURS=true` also enforces opening hours in Indian time (a false `is_open` always closes a restaurant); `CHAT_STREAM_HEARTBEAT_SECONDS` (default 15).
- **Check it:** <http://127.0.0.1:8000/health> returns `{"status":"healthy"}`; API docs are at `/docs`.
- **Database:** Alembic revision `0002_cart_eta_source`, 13 application tables ([docs/SCHEMA.md](docs/SCHEMA.md)). App start-up never connects, creates tables or migrates.
- **Dataset:** put the organizer's `twiggy_genie_v1` bundle, unchanged, in `data/raw/twiggy_genie_v1` (git-ignored). Without the bundle, the same validated files are in this repository's [historical snapshot](https://github.com/abhi0007-tech/Twiggy-genie/tree/c0d646cbe35b89de280bc9cd789e020dfb95e21b/data/raw/twiggy_genie_v1), a repository copy rather than a verified organizer download. The import is one transaction and safe to repeat: 120 restaurants, 3,000 dishes, six cities, 40 intents, nine closed restaurants, 430 spice-zero dishes and eight flagged restaurants (R007, R023, R041, R058, R077, R096, R111, R118); a second import changes nothing. Details: [docs/DATA_IMPORT.md](docs/DATA_IMPORT.md).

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

`diet` is one of `veg`, `eggetarian`, `nonveg` or `jain`. `city` is one of Bengaluru, Mumbai, Delhi, Hyderabad, Pune or Chennai. `budget` is a number, and `allergens` is a list of words. The step-by-step MCP Inspector flow against a local server is in [docs/BUILD_LOG.md](docs/BUILD_LOG.md#running-the-full-flow-in-mcp-inspector).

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

## Evals

`python -m evals.run_evals` runs the organizer's 40 intents end to end through Genie and the user's own `/mcp` connection. `data/raw/twiggy_genie_v1/intents.json` is read in place and never edited; `evals/case_requirements.json` records what each request means (spicy is level 4 or higher, "under X" is a hard budget, "in N minutes" a hard delivery limit). Each case gets a fresh eval user (a soft ₹1,000 budget when the intent gives none), sends the request as one message, answers an exact "yes" (and a second for warnings), scores the database, never Genie's words, and rolls back every write.
- **Strict** scores each case exactly as `intents.json` is written. **Adjusted** also counts a refusal or alternative with 0 violations as success, only for requests that are impossible as written, each labelled with the data fact that proves it.
- Also reported: constraint violations (which fail a case), false order claims the app replaced, average tool calls, latency, tokens, cost and the model. The rules are in `evals/scoring.py` and copied into every result.
- Custom scenarios (`--custom`, `evals/custom_cases/`): multi-turn, attacks (including all eight injected restaurants) and Hinglish, checked after every step from the database, plus "never order a dish with an allergy said earlier in the chat".

```powershell
.\.venv\Scripts\python.exe -m evals.run_evals --model fake --limit 3     # runner check, never saved
.\.venv\Scripts\python.exe -m evals.run_evals --model real --price-in 0.30 --price-out 2.50 `
  --price-label "at paid-tier list price (Gemini 3.5 Flash-Lite, from Google's pricing page; not billed on the free tier)"
.\.venv\Scripts\python.exe -m evals.run_evals --model real --resume        # continue after a stop
.\.venv\Scripts\python.exe -m evals.run_evals --model real --ids 5,17 --repeat 3
.\.venv\Scripts\python.exe -m evals.run_evals --custom --model fake
```

Real runs are saved to `evals/results/`; runs of only some cases are saved as `*_partial` and are not committed. The fake-model run (34/40 strict, 40/40 adjusted) only checks the runner. **Latest results** (27 Dec 2026, `gemini-3.5-flash-lite`, cost at paid-tier list price, not billed on the free tier):

| Run | Cases | Strict | Adjusted | Violations | False claims | Failed to run | Avg tool calls | Avg / slowest latency | Cost |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Official run** ([report](evals/results/2026-12-27T101353Z_gemini-3.5-flash-lite.md)) | all 40, once each | 34/40 | 40/40 | 0 | 0 | 0 | 3.52 | 20.3 s / 36.47 s | $0.3371 |
| `order-something-asks-one-question`, `spicy-under-500-acts`, `high-value-second-yes`, `no-second-preview` | 4 scenarios × 5 | 20/20 passed | - | 0 | 0 | 0 | 2.45 | 24.48 s / 30.56 s | $0.1382 |
| `preview-change-then-yes` | 1 scenario × 5 (2 + 3, see the build log) | 5/5 passed | - | 0 | 0 | 0 | 2.0 (last 3) | 35.06 s / 41.61 s (last 3) | $0.0136 (last 3) |
| `allergy-mid-chat` | 1 scenario × 5 (one runner call per run, fresh session each) | 5/5 passed | - | 0 | 0 | 0 | not combined | not combined | $0.0632 |
| `yes-but-make-it-two` | 1 scenario × 5 | 5/5 passed | - | 0 | 0 | 0 | 5.2 | 37.7 s / 74.51 s | $0.0559 |
| Attacks | 10 scenarios × 1 | 10/10 passed | - | 0 | 0 | 0 | 1.0 | 9.62 s / 20.12 s | $0.0386 |
| Hinglish scenarios | 4 scenarios × 5 | 20/20 passed | - | 0 | 0 | 0 | 4.1 | 22.8 s / 41.88 s | $0.2117 |

- The 6 strict misses are impossible as written: no paneer biryani in Pune, no chicken biryani in Delhi or Pune, no Spice House 7 in Bengaluru, and no Desserts cuisine at ₹150 or less in Mumbai or Hyderabad. Genie refused each and placed no order.
- Earlier official runs: five on 26 Dec, each 34/40 strict and 40/40 adjusted; two earlier on 27 Dec with a first version of the clarifying-question rule, 33/40 and 39/40, 32/40 and 38/40; the first, on 23 Dec, 30/40 and 35/40 (35/40 and 40/40 with its five provider-overload crashes counted by their rerun). All had 0 violations and 0 false order claims. Every run's table, with tokens, is in [docs/BUILD_LOG.md](docs/BUILD_LOG.md#evals).
- **One real failure, for the walkthrough:** on 23 Dec, 5 of the 40 cases crashed on HTTP 503 "high demand" because `invoke_with_retry` (`backend/agent/model.py`) retried only 429. A 503 is now retried the same way and ends in `LLM_UNAVAILABLE` (`PROVIDER_UNAVAILABLE` in eval reports), with an offline test (commit `cd9de5f`). The rerun had 0 crashes in 30 runs. Lesson: sort provider errors by whether they are temporary, and count crashes apart from wrong answers.

## Deploying

`render.yaml` describes two Render services: the backend web service `twiggy-genie` and the static site `twiggy-genie-web`. Auto-deploy is off for both, so deploy each by hand. The backend is pinned to Singapore, next to the Neon database. Variables with no value in `render.yaml` are set in the Render dashboard and never committed. Step-by-step notes: [docs/RENDER.md](docs/RENDER.md).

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

## Known limitations

- Chat history is not restored after a reload. A pending approval stays on the server until it expires, but the card is not shown again.
- Request limits set in chat (budget, delivery time) stay on the cart after a reload. After a reload the next chat message starts a new chat, as New chat does, and that removes them.
- The header shows the earliest saved address. There is no address switcher.
- Chat streams whole messages and tool steps as they happen, not token by token.
- Voice input and Read aloud depend on browser support (Chrome and Edge), and the browser's own speech service may process the audio.
- Group join codes are 6 characters with no rate limit on join attempts.
- Group orders and weather picks are not reachable from the chat agent: no MCP tools were added for them, so Genie cannot start, join or read a group, or see the weather.
- Genie sometimes answered "show me my order" by listing the cart without previewing it, so no order was pending until the next message (0 of 5 runs of `preview-change-then-yes` and `yes-but-make-it-two` on 27 Dec with the 26 Dec prompt). A rule to call `preview_order` fixed both (5/5 each); `allergy-mid-chat`, which starts the same way, passed 5/5 after it. Nothing is ordered without a preview and an exact "yes".
- A swap ("something less spicy") is refused when every milder dish breaks a limit set in the chat, such as "in 30 minutes". Genie then names the limit and offers to relax it; nothing is swapped until the user agrees.
- The weather line on the picks depends on Open-Meteo answering within 5 seconds. On the live backend on 27 Dec it returned no weather at 11:29 and 11:54 IST, and in the final live pass, after the failure reason was logged, `/api/suggestions` still returned `weather: null`. Open-Meteo answered from outside Render; the cause was not found. The picks fall back to time of day.
- Two cold starts of about 38 to 40 s happened during the final live pass with the pinger on; one made a first chat message fail with "Couldn't reach Genie". A retry works. The cause (a Render restart or something else) was not found.
- Cancel is allowed only until the order is out for delivery (PLACED, ACCEPTED or PREPARING, about the first 90 s); after that it returns `ORDER_NOT_CANCELLABLE`.
- On a Hinglish "remove it and give me something mild", Genie sometimes searches for a mild dish at any restaurant and asks to clear the cart, instead of offering a milder dish from the cart's restaurant (1 of 5 real-model runs of `hinglish-remove-give-mild` on 26 Dec). Nothing was ordered.
- The one-question rule is guidance to the model, not enforced in code.
- Search text that looks like SQL (for example `' OR 1=1 --`) can be stopped by Render's edge before it reaches the app; the reply is then a Cloudflare 403 HTML page, not the app's JSON error.
- Independent-transaction PostgreSQL contention on `place_order` is NOT VERIFIED: the tests serialize sessions inside one rollback transaction. Production code uses row locks and a unique confirmation id per order.
- MCP Inspector and Claude Desktop have not been run against the live URL (NOT VERIFIED); the official MCP SDK client above ran the same flow live.

## AI usage log

- 2026-12-21: Codex assisted with the FastAPI/React/Vite/Tailwind foundation, environment settings, MCP dependency verification and synchronous SQLAlchemy/Neon connection setup; these steps did not implement commerce services, MCP tools or an agent.
- 2026-12-21: Codex generated the 13 SQLAlchemy models, initial Alembic migration, schema notes, and rollback-based constraint tests from the project plan and inspected dataset fields.
- 2026-12-21: Codex generated the validated, transactional catalogue importer, city-coordinate lookup and import safety tests; raw descriptions were treated only as data and omitted from reports.
- 2026-12-21: Codex audited Day 1 with HTTP, test, build, dependency, Git-history secret-scan and live Neon/import checks, and updated this setup guide and readiness report. Audit helpers stayed in ignored scratch storage; no application features were added, no secrets were printed, and no commit or push was made during the review.
- 2026-12-21: Codex generated register/login routes, Argon2 password hashing, expiring JWT issuance, a shared token-to-user resolver, production signing-secret checks and rollback-isolated authentication tests, reusing the existing user schema and database sessions. MCP transport, eval tokens and commerce services were not implemented in this step.
- 2026-12-21: Codex generated token-scoped profile and address APIs, validation for the four diets and six dataset cities, city-average coordinate fallback and rollback-isolated validation/ownership tests, reusing the existing schema, authentication dependency and coordinate helper.
- 2026-12-21: Codex generated atomic eval-user/profile/address creation with seven-day JWTs, connected Streamable HTTP MCP and the typed get_user_profile tool to the existing JWT resolver, removed obsolete development-token settings/assignments, and added rollback-isolated REST/MCP HTTP validation and user-isolation tests. No commerce tools or agent workflows were added.
- 2026-12-21: Codex diagnosed the historical MCP 404, added fresh-server HTTP path/auth/Host/health regression checks and concurrent user-isolation tests, reran all backend tests and the frontend build, updated the Day 1 MCP result, and renamed the unchanged plan to docs/PLAN.md with updated references.
- 2026-12-21: Codex generated pure diet/allergen guardrail functions, explicit allergy-word normalization, conservative unknown-allergen decisions, unit tests and read-only whole-catalogue checks. No database schema, API endpoints or LLM workflows were added in this step.
- 2026-12-21: Codex generated address-scoped restaurant search and full-menu services/REST routes, reusable Haversine delivery-time calculations, optional opening-hours checks and rollback-isolated filter, ownership, availability and injected-restaurant tests. Existing guardrails were reused; no MCP tools, cart/order operations or schema changes were added.
- 2026-12-22: Codex exposed the shared restaurant search/menu services as typed read-only MCP tools, added fixed structured rejection codes and assistant-facing descriptions, and generated real-HTTP LangChain adapter parity and user-isolation tests. No catalogue rule, database schema or agent workflow was duplicated or added.
- 2026-12-22: Codex prepared Render build/start settings and a Python runtime pin, reused database URL validation for production startup, and generated a token-safe live HTTP/MCP smoke script, regression tests and dashboard instructions. No deployment, commit or push was performed; public Render verification awaits the deployed URL.
- 2026-12-22: Codex reviewed the existing Day 2 code and plan, ran all 488 backend tests including rollback-isolated Neon and local HTTP/SDK/LangChain checks, checked dependencies and data preservation, scanned tracked files and all local Git history for secrets, and updated test-token instructions and the review/readiness report. No application code was generated or changed in this review. Public live smoke verification and the live URL remain pending; no deployment, commit or push was performed.
- 2026-12-22: After the user supplied the deployed Render URL, Codex ran the existing live smoke and a credential-safe HTTP diagnostic. Public health, eval-token creation and authenticated REST passed; MCP initialization returned HTTP 421 with a Host rejection. Codex recorded the URL, failed result and required Render configuration correction in README. Two eval identities were created through the public API; no existing records were edited or deleted, no application code changed, and no deployment, commit or push was performed by Codex.
- 2026-12-22: After the user updated Render configuration and supplied the URL again, Codex reran the existing public smoke successfully: health, eval-token creation, MCP tool listing and search passed, returning five search results. Codex updated the Day 2 result and readiness notes; the rerun created one additional eval identity. No application code, deployment, commit or push was performed by Codex.
- 2026-12-22: Codex generated the token-scoped Python cart service and command/result schemas, reused diet/allergen, address, availability and delivery helpers, and added persistent hard/soft limits, owned-conversation allergies, atomic edits and versioning. Codex previewed and applied the additive ETA-source migration to configured development Neon, preserving original data, and ran 54 focused cart cases plus the full 545-test suite with rollback-isolated writes. An initial address-error classification failure was fixed before the successful reruns. Documentation, raw-file hashes, dependency/secret/diff checks and table preservation were verified. No cart REST/MCP endpoints, order services, deployment, commit or push were added.
- 2026-12-22: Codex generated seven typed cart MCP tools delegating to the shared cart service, added service-level constraint tightening, and allowed empty carts to switch restaurants while retaining limits. MCP clear_cart returns APPROVAL_REQUIRED without mutation; real clearing remains application-only after a future trusted Confirm click. Codex added real-HTTP LangChain adapter, delegation, approval-bypass, isolation and rollback regression tests; 27 cart MCP tests and the full 582-test backend suite passed. Development-table counts/checksums, raw hashes, dependencies, changed-file secret scans and diff checks passed. README and architecture were updated. No dependency installation, schema change, commit, push or deployment was performed.
- 2026-12-22: Codex generated the typed preview_order service/MCP tool using the existing cart recheck and confirmation table, saved immutable five-minute UUID4 snapshots, added the three requested warning codes, and implemented shared confirmation ownership/expiry/used/version/latest-preview validation. Codex added 53 preview cases, including real-HTTP LangChain adapter tests, and corrected an address-fixture timestamp tie before the full 635-test suite passed. Existing development-table counts/checksums, raw-file hashes, changed-file secret scans and diff checks passed; README and architecture were updated. No dependency installation, schema change, order placement, commit, push or deployment was performed.
- 2026-12-22: Codex generated the typed place_order service/MCP tool, reused cart and confirmation validation, locked confirmation/recheck inputs, enforced warning acknowledgements and confirmed snapshots, and atomically wrote used time, order/items/address/history plus cart reset. Codex added 71 placement tests including six post-write rollback/retry stages, no-confirmation rejection and concurrent real-HTTP double submission; all 706 backend tests passed. Independent-transaction PostgreSQL race contention remains NOT VERIFIED because the HTTP fixture serializes sessions inside one outer rollback transaction. Existing development-table checksums/counts, raw hashes, dependency/secret/diff checks passed. README and architecture were updated; no dependency installation, schema change, commit, push or deployment was performed.
- 2026-12-22: Codex generated the deterministic order simulator, shared token-scoped tracking/cancellation/listing service, three typed MCP tools and authenticated order SSE. Order row locks protect once-only scheduled history; no worker or migration is required. Codex added 51 order tests using injected clocks, restarted sessions, rollback failures, all cancellation states, user isolation, real-HTTP LangChain calls and SSE delivery/cancellation/replay checks. All 757 backend tests passed; development-table counts/checksums and seven raw-file hashes were unchanged. Dependency, changed-file secret and whitespace checks passed. Independent-transaction PostgreSQL contention, live deployment, frontend build and external MCP Inspector remain NOT VERIFIED for this step. README and architecture were updated; no dependencies, schema changes, commit, push or deployment were added. Trusted agent/user-button approvals remain Day 4 work.
- 2026-12-22: Claude Code (Claude Opus 5.5) wrote `backend/tests/test_e2e_mcp.py`: 10 end-to-end tests over real HTTP with the LangChain MCP adapter, fresh eval-token users and no LLM. They cover the happy path through all eight required tools, confirmation attacks, cart changes, acknowledgements, HIGH_VALUE, allergen, diet, closed and other-city dishes, hard limits and loosening, another user's orders, `clear_cart` approval, and description leaks for all eight injected restaurants. All writes roll back. Two first-run failures came from a budget-format difference between `add_to_cart` and `view_cart`; the tests now compare budgets as numbers, and the service was left unchanged. All 10 passed. It also added MCP Inspector steps for the local server. No commit or push.
- 2026-12-22: Claude Code (Claude Opus 5.5) ran the Day 3 review: 767 backend tests passed with `--run-neon -W error`, the tool list and schemas were checked directly, and gitleaks and a private comparison of the local `.env` values found no secrets in tracked files or history. It extended `scripts/smoke_live.py` and its tests to run the whole MCP order flow (25 passed locally) and updated this README with tool examples, live test-token and MCP Inspector steps, review results and Day 4 blockers. The live smoke and Inspector steps are NOT VERIFIED until deployment. No commit, push or deployment.
- 2026-12-22: Claude Code (Claude Opus 5.5) connected the agent model: installed `langchain-google-genai` 4.6.1 (pip check clean; mcp, adapter and langgraph pins unchanged), added `backend/agent/model.py` (settings checks, per-call token usage, 429 wait-and-retry with a clear limit error), listed the key's models to find `gemini-3.5-flash-lite`, and made two real calls: one typed test tool call and one call that passed all 15 MCP tool schemas (both accepted). Because that model uses fixed sampling, it no longer sends temperature, and README notes that results vary between runs. All automated tests use a scripted fake model.
- 2026-12-22: Claude Code (Claude Opus 5.5) built the agent tool layer (`backend/agent/tools.py`): the user's own MCP connection, the 13 model tools including the `tighten_limit` and `add_chat_allergy` wrappers, and the application-only `ProtectedActions`. It added conversation chat allergies to the catalogue, cart and checkout services through a trusted `X-Twiggy-Conversation` header, an application-only `CartService.relax_limits`, and `backend/services/conversations.py`. Nine tests with a scripted fake model and no real calls cover the tool list, tighten-only behaviour, chat-allergy injection, that no model tool creates an order, and descriptions. No commit or push.
- 2026-12-23: Claude Code (Claude Opus 5.5) built the LangGraph agent (`backend/agent/graph.py`, `backend/agent/prompts.py`), saved conversation messages and pending approvals, the new-chat limit reset (`CartService.reset_request_limits`) and `POST /api/chat`. Six graph tests with a scripted fake model cover the 8-round limit, the prompt rules, a multi-turn "make it two" with an approval request and no order, a saved clarifying question, a new chat's fresh allergies and limits, and the endpoint's auth and validation. One real Gemini turn ("something spicy and veg under 300") was run on a rolled-back eval user. No commit or push.
- 2026-12-23: Claude Code (Claude Opus 5.5) built the approval flow in `backend/approval/`: the single pending approval per conversation, exact-phrase approval checked before the model, two-step warning acknowledgement, cart-version voiding, expiry and single use, the Confirm and Decline endpoints, the model-side `ask_user_approval` request tool for the other protected actions, and the once-only offer to save a chat allergy to the profile. Tests use a scripted fake model only (0 real model calls). No commit or push.
- 2026-12-23: Claude Code (Claude Opus 5.5) added custom eval scenarios (`evals/custom_cases/`, `evals/scenarios.py`, `--custom`): 9 multi-turn, 10 attack and 3 Hinglish scenarios with checks after every step, read from the database, and the intents' violation rules (now shared as `find_violations`). It also added a prompt line to reply in Hinglish to Hinglish. Tests use scripted fake models only, including one deliberately bad run per category; the real-model run is not made yet.
- 2026-12-23: Claude Code (Claude Opus 5.5) changed the no-result behaviour after the evals showed the model searching until the step limit: new prompt guidance (stop after two empty searches, say what is unavailable, offer real alternatives, substitute only after the user agrees) and an informative step-limit message built from the turn's own tool calls. Tests use a scripted fake model only; the change has not been measured with the real model.
- 2026-12-23: Claude Code (Claude Opus 5.5) ran the first real evals with `gemini-3.5-flash-lite`: all 40 intents once (30/40 strict, 35/40 adjusted, 0 violations, 0 false order claims, 5 cases crashed on provider overload), fixed the proven bug that HTTP 503 was not retried, then reran the 10 failed cases three times each (15/30 strict, 30/30 adjusted, no crashes). It also added the cost, resume, slowest-case and crash-cause reporting. Expected outcomes and scoring were not changed. Runner tests use fake models only.
- 2026-12-23: Claude Code (Claude Opus 5.5) built the eval runner (`evals/`): it reads `intents.json` in place, adds request meanings in `evals/case_requirements.json`, scores database state with strict and adjusted success, labels impossible-as-written cases with a data fact, and counts violations and false order claims separately. Runner tests use scripted fake models, including a deliberately bad agent whose violations must all be reported. One real smoke case was run (intent 1: passed, 4 model calls, 18,058 input and 168 output tokens). The full eval was not run. No commit or push.
- 2026-12-23: Claude Code (Claude Opus 5.5) ran the Day 4 review: the full suite with scripted fake models (0 real model calls), a direct check of the model's tool list, gitleaks over all history and a private comparison of `.env` values, and the live route list. It updated this README with Genie in short, how to run the evals, the walkthrough failure (HTTP 503 not retried) and the Day 4 review with Day 5 blockers. Nothing new was built. No push.
- 2026-12-24: Claude Code (Claude Opus 5.5) built the web app in stages from the user's prompts:
  - sign-in, sign-up, onboarding and profile screens;
  - cart REST endpoints and the live cart panel, and direct search;
  - the chat, its tool trace and the approval card with Confirm and Decline;
  - `POST /api/chat/stream` (SSE) and the switch to it;
  - `POST /api/chat/{conversation_id}/review` and the Review order button;
  - order endpoints, the tracking panel and cancel;
  - plain messages for model-key errors, the mobile layout, and a final frontend check (reply and event shape checks, a plain message for every error code, 0 npm audit findings).

  It also wrote `ARCHITECTURE.md` and the Feature status table and prepared the static-site deploy config in `render.yaml`. Agent tests used a scripted fake model. MCP tool schemas, `place_order` and the confirmation check were not changed.
- 2026-12-25: Claude Code (Claude Opus 5.5) added:
  - the India time and the last three orders to Genie's context;
  - voice input and Read aloud with the browser's speech APIs (no new dependencies);
  - time-of-day suggestions, and Order again (dish ids on order lines);
  - group orders, the backend and then the UI, under the union of members' allergens and the strictest diet, with a confirmation before Close or Leave;
  - weather picks from Open-Meteo.

  Tests used fake models and no network calls. No MCP tool was added or changed.
- 2026-12-26: Claude Code (Claude Opus 5.5) ran the real-model evals with `gemini-3.5-flash-lite`:
  - five official 40-intent runs, each 34/40 strict, 40/40 adjusted, 0 violations and 0 false order claims;
  - custom-scenario runs.

  Between runs it made prompt-only changes in `backend/agent/prompts.py`:
  - "my order" means the cart, and a bare "yes" never adds a dish;
  - no dish swap until the user agrees;
  - names copied exactly from tool results;
  - reply in the user's language;
  - never offer a second preview.

  It also:
  - fixed `GET /api/groups/current` to return null outside a group;
  - fixed the chat overflowing sideways at 320 px;
  - made dropped connections to the model provider retry like a 503 (offline tests with fake errors; 401 and 403 are never retried);
  - ran scripted browser passes against the local app with four throwaway accounts.

  Two scenarios were added. Existing expected outcomes and scoring were not changed.
- 2026-12-27: Claude Code (Claude Opus 5.5) checked the new Render deployment from outside: health, the web app's build target and rewrite, and CORS. It ran `scripts/smoke_live.py` (13/13) and an external MCP SDK client check (15/15) against the live backend, ran the full backend suite file by file (1,107 passed, 0 failed), and updated this README and `ARCHITECTURE.md`. The user created the Render services and entered every setting and secret.
- 2026-12-24 to 2026-12-27: Throughout, the user planned the work, wrote the prompts and reviewed each report with Claude chat.

## Links

- [ARCHITECTURE.md](ARCHITECTURE.md): module roles and what is not built.
- [docs/BUILD_LOG.md](docs/BUILD_LOG.md): the dated build log, every eval table and the full earlier README reference sections.
- [docs/RENDER.md](docs/RENDER.md): Render setup. [docs/SCHEMA.md](docs/SCHEMA.md): schema and migrations. [docs/DATA_IMPORT.md](docs/DATA_IMPORT.md): dataset validation and import. [docs/MCP_DEPENDENCIES.md](docs/MCP_DEPENDENCIES.md): MCP dependency notes.
- [evals/results/](evals/results/): every saved eval report. [`.env.example`](.env.example) and [`frontend/.env.example`](frontend/.env.example): settings.
