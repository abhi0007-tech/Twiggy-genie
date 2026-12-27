# Twiggy Genie

Order food by chatting. Twiggy Genie is a food-ordering backend, a remote MCP server and an AI agent ("Genie") that finds dishes, builds a cart and places an order only after you approve it, with diet, allergen and budget rules enforced in code.

**Live:** web app <https://twiggy-genie-web-ufs9.onrender.com> · backend <https://twiggy-genie-l87v.onrender.com> · MCP `https://twiggy-genie-l87v.onrender.com/mcp`

The backend runs on Render's free plan, so the first request after a quiet spell can take about 40 s. If it fails, retry.

## What's in it

- **Commerce backend** (FastAPI, Neon PostgreSQL): 120 restaurants and 3,000 dishes across six cities, plus search, menus, cart, preview, checkout and a simulated order lifecycle (PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED).
- **MCP server** at `/mcp`: 15 typed tools over Streamable HTTP. The user always comes from the bearer token, and no order is placed without a valid, unexpired confirmation id from a preview.
- **Genie** (LangGraph, `gemini-3.5-flash-lite`): uses the store only through the user's own MCP connection. It can never place or cancel an order by itself; that happens in app code after an exact "yes" or the Confirm button.
- **Guardrails in code:** diet (veg, eggetarian, nonveg, Jain), allergens, soft profile budget, hard chat limits on budget and delivery time, a second approval above ₹2,000, and injected restaurant text never shown to the model.
- **Web app** (React, Vite, Tailwind): streaming chat with a visible tool trace, an approval card, a cart panel and live order tracking.
- **Extras:** Hinglish, voice input, group orders, and picks by time of day.
- **Evals:** the 40 organizer intents scored from the database. Latest run (27 Dec 2026): 34/40 strict, 40/40 adjusted (the 6 misses are impossible as written), 0 violations, 3.52 tool calls on average, 20.3 s, $0.3371 at list price ([report](evals/results/2026-12-27T101353Z_gemini-3.5-flash-lite.md)).

## MCP tools

Every call needs `Authorization: Bearer <token>`. A rejection returns `isError: true` with a fixed `error.code` (for example `ALLERGEN_VIOLATION`, `CART_CHANGED`, `CONFIRMATION_EXPIRED`).

| Tool | What it does |
| --- | --- |
| `get_user_profile` | Your diet, allergens, budget and addresses. |
| `search_restaurants` | Safe dishes from open restaurants in your city, by cuisine, price, spice and more. |
| `get_menu` | A restaurant's menu, with each dish marked eligible, blocked or unverified. |
| `add_to_cart` | Adds a dish (at most 50 of one dish), optionally setting a hard budget or delivery limit. |
| `view_cart` | Items, total, delivery minutes, limits and version. |
| `update_cart_item` | Changes a line's quantity. |
| `remove_from_cart` | Removes a line. |
| `replace_cart_item` | Swaps one dish for another. |
| `update_cart_constraints` | Tightens the cart's limits; they can never be loosened here. |
| `clear_cart` | Returns `APPROVAL_REQUIRED` and changes nothing; only the app can clear a cart. |
| `preview_order` | Returns a five-minute `confirmation_id`, the total and any `warning_codes`. |
| `place_order` | Places the order once, given the confirmation id and the acknowledged warnings. |
| `track_order` | The status and its history. |
| `cancel_order` | Cancels while the order is PLACED, ACCEPTED or PREPARING. |
| `list_orders` | Your past orders. |

**Order flow:** `search_restaurants` → `get_menu` → `add_to_cart` → `view_cart` → `preview_order` → `place_order` → `track_order` → `cancel_order`.

## Try it

**Web app:** open the live link, choose **Create account** (any email, a password of 8 to 128 characters), finish onboarding, then chat with Genie.

**MCP client:** get a test token. Each call creates a new user, and the token lasts seven days.

```bash
curl -X POST https://twiggy-genie-l87v.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

`diet` is `veg`, `eggetarian`, `nonveg` or `jain`. `city` is Bengaluru, Mumbai, Delhi, Hyderabad, Pune or Chennai. Then connect, for example with Claude Code:

```bash
claude mcp add --transport http twiggy https://twiggy-genie-l87v.onrender.com/mcp \
  --header "Authorization: Bearer <token>"
```

## Run locally

Python 3.12, Node.js 22 and your own Neon database. Copy [`.env.example`](.env.example) to `.env` and fill it in (`DATABASE_URL`, `JWT_SECRET`, `LLM_API_KEY`).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m data.seed.import_dataset
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --port 8000
cd frontend; npm ci; npm run dev        # http://localhost:5173
```

Tests: `python -m pytest backend/tests -q` (add `--run-neon` for the database tests, which roll back what they write). Evals: `python -m evals.run_evals --model real`.

## More

- [docs/DETAILS.md](docs/DETAILS.md): the full reference, including feature status with evidence, every guardrail and error code, all eval tables, deployment checks, known limitations and the AI usage log.
- [ARCHITECTURE.md](ARCHITECTURE.md): how the parts fit together.
- [docs/BUILD_LOG.md](docs/BUILD_LOG.md): the day-by-day build log.
- [docs/RENDER.md](docs/RENDER.md) · [docs/SCHEMA.md](docs/SCHEMA.md) · [docs/DATA_IMPORT.md](docs/DATA_IMPORT.md)

Built with Codex and Claude Code; the full AI usage log is in [docs/DETAILS.md](docs/DETAILS.md#ai-usage-log).
