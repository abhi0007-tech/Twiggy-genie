# Twiggy Genie architecture

Twiggy Genie is a food-ordering assistant. One FastAPI service holds the commerce
rules, a REST API for the web app, an MCP server at `/mcp` for any assistant, and
Genie, a LangGraph agent that orders through that same MCP server. A React web app
talks to the REST API. Every safety rule lives in backend code, so it holds the
same way for Genie, for the web app and for an external MCP client.

Statements marked **NOT VERIFIED** were not checked against running code or a
recorded run.

## System diagram

```mermaid
flowchart LR
    Web["Web app<br/>React, Vite, Tailwind<br/>frontend/"]
    Ext["External MCP client"]
    LLM[("Gemini model")]

    subgraph Backend["One FastAPI service (backend/)"]
        API["Commerce API<br/>REST + SSE<br/>backend/api/"]
        Agent["Genie agent<br/>LangGraph<br/>backend/agent/"]
        Approval["Approval flow<br/>backend/approval/"]
        MCP["MCP server /mcp<br/>backend/mcp_server/"]
        Services["Services and guardrails<br/>backend/services/<br/>backend/guardrails/"]
        Sim["Order simulator<br/>backend/simulator/"]
    end

    DB[("PostgreSQL on Neon")]

    Web -- "bearer token: REST, chat SSE, order SSE" --> API
    Ext -- "bearer token: Streamable HTTP" --> MCP
    API -- "chat turn" --> Agent
    API -- "Review, Confirm, Decline" --> Approval
    Agent -- "model calls" --> LLM
    Agent -- "11 MCP tools, the user's own token" --> MCP
    Agent -- "previews and requests become pending approvals" --> Approval
    Approval -- "place_order, cancel_order (after the user approves)" --> MCP
    Approval --> Services
    API -- "profile, addresses, search, cart, orders" --> Services
    MCP --> Services
    Services --> Sim
    Services --> DB
    Approval --> DB
```

## Components

| Component | Where | What it does |
| --- | --- | --- |
| Web app | `frontend/src/` | Sign-in, onboarding and profile, a workspace with chat, direct search, the live cart, the in-chat approval card and the order tracking panel. Holds only the bearer token (in `sessionStorage`) and the public API URL; no model or database keys. |
| Commerce API | `backend/api/` (`auth`, `profile`, `catalogue`, `cart`, `chat`, `orders`, `eval`) | REST routes for the web app. Chat comes as JSON (`POST /api/chat`) or SSE (`POST /api/chat/stream`). Order status is an SSE stream at `GET /api/orders/{id}/events`. Every route takes the user from the bearer token. |
| MCP server | `backend/mcp_server/server.py` | Stateless Streamable HTTP at `/mcp`, mounted as an exact route in `backend/main.py`. 15 tools: `get_user_profile`, `search_restaurants`, `get_menu`, seven cart tools, `preview_order`, `place_order`, `track_order`, `cancel_order`, `list_orders`. `JWTTokenVerifier` resolves the user from the bearer token. `CommerceMCP.call_tool` rejects extra top-level arguments, so a caller cannot slip in a user id or an approval flag. |
| Genie agent | `backend/agent/graph.py`, `tools.py`, `model.py`, `prompts.py` | A LangGraph loop of model, then tools, then model again, capped at 8 tool rounds (`MAX_TOOL_ROUNDS`). It connects to the same app's `/mcp` with the user's own token. It is given 11 MCP tools and three wrapper tools (`tighten_limit`, `ask_user_approval`, `add_chat_allergy`). |
| Approval flow | `backend/approval/` (`flow.py`, `store.py`, `rules.py`, `requests.py`) | Turns a ready cart or a model request into one pending approval per conversation. It runs the pending action only after the user presses Confirm or types an exact approval phrase. |
| Services and guardrails | `backend/services/` (`catalogue`, `cart`, `checkout`, `orders`, `conversations`, `delivery`), `backend/guardrails/diet_allergens.py` | All business rules: eligibility, cart limits, previews, placement, tracking, cancellation. REST and MCP both call these. |
| Order simulator | `backend/simulator/orders.py` | A fixed timeline from placement: PLACED 0 s, ACCEPTED 15 s, PREPARING 35 s, OUT_FOR_DELIVERY 90 s, DELIVERED 150 s. It has no timer or worker: missing steps are written, with their scheduled times, when the order is next read. |
| Database | `backend/models/`, `backend/migrations/versions/` (Alembic `0001`, `0002`) | PostgreSQL on Neon through SQLAlchemy 2. |
| Evals | `evals/` | A runner for the 40 sample intents and custom cases (multi-turn, attacks, Hinglish). It scores from the database, not from Genie's words. Results are in `evals/results/`. |

## Flow 1: a chat turn

1. The web app sends `POST /api/chat/stream` with the message, an optional
   `conversation_id` and an optional `address_id`. The address travels to the MCP
   server as the `x-twiggy-address` header, and the services check that the user
   owns it.
2. `backend/api/chat.py` starts the turn as an `asyncio` task that feeds a queue.
   The response streams each event as it is produced, with a `: heartbeat`
   comment every 15 seconds while nothing else is sent. If the browser
   disconnects, the turn still finishes and is saved.
3. `run_turn` in `backend/agent/graph.py` opens the turn. With no
   `conversation_id`, it starts a conversation and resets the cart's request
   limits (`conversations.reset_request_limits`). It loads the last 20 user and
   assistant messages and saves the new user message.
4. **Approval check in code, before the model.** If the message is an exact
   approval phrase (`approval/rules.py`, `is_exact_approval`) and something is
   pending, the model is not called. `flow.approve` runs the pending action.
5. Otherwise the graph runs. Each model tool call and each result is streamed
   as a `tool_call` or `tool_result` event, with a short summary
   (`summarize_result`) and never the raw result. Each model text becomes a
   `text` event after `guard_order_claim` has checked it.
6. After the graph, application code decides what to show:
   - If the model called `ask_user_approval`, the stored request becomes an
     `approval_request` event.
   - If a cart tool changed the cart, or the model ran `preview_order`, code
     runs a fresh preview and stores it as the pending order approval.
   - A cart change with no new approval clears the old pending approval.
7. The tool steps and the final reply are saved as messages. The stream ends
   with `event: done`.

## Flow 2: an order from preview to delivery

1. **Preview.** A preview comes from one of three places:
   - the Review order button (`POST /api/chat/{id}/review`, `flow.review`, no
     model call);
   - code after a chat turn changed the cart (`flow.ready_preview`);
   - the model's `preview_order` tool call.

   All three run `checkout.preview_order`. It rechecks the locked cart with
   every rule (diet, allergens, open restaurant, same city, hard budget,
   delivery limit) and writes an `order_confirmations` row. The row holds a
   UUID4 id and snapshots of the items, prices, address, limits and warning
   codes. It expires after five minutes (`expires_at` defaults to
   `CURRENT_TIMESTAMP + INTERVAL '5 minutes'`). A newer preview supersedes the
   older one, and nothing is placed.
2. **Pending approval.** `flow.request_order` stores the preview as the
   conversation's single pending action (`conversations.pending_*`, through
   `approval/store.py`, with `APPROVAL_SECONDS = 300`). The confirmation id goes
   into that stored payload. `flow.approval_event` builds the event the browser
   sees, and the event leaves the id out.
3. **The model's limit.** The model cannot place or cancel an order:
   - `place_order`, `cancel_order`, `clear_cart` and `update_cart_constraints`
     are in `NEVER_FOR_MODEL` (`backend/agent/tools.py`);
   - `GenieTools` asserts at construction that none of them is in the model's
     tool list;
   - `GenieTools.call` refuses any tool name outside that list with
     `TOOL_NOT_AVAILABLE`.

   The model can only ask, through `ask_user_approval`, and that call only
   stores a request.
4. **Confirm.** The user presses Confirm (`POST /api/chat/{id}/approve`) or types
   an exact approval phrase. `flow.approve` first checks the pending approval
   without claiming it (`store.check`):
   - **Warnings.** If the preview has warnings (`OVER_DEFAULT_BUDGET`,
     `HIGH_VALUE` over ₹2,000, `ALLERGEN_UNVERIFIED`) and they were not
     acknowledged, it shows them and asks again. A second exact "yes", or the
     ticked box with Confirm, accepts them.
   - **Claim.** It then claims the approval, which is single use
     (`pending_used_at`). `ProtectedActions.place_order` calls the MCP
     `place_order` tool with the stored confirmation id and the stored warning
     codes, never with values from the client.
5. **Placement.** `checkout.place_order` and `validate_confirmation` check, in
   one transaction:
   - ownership, expiry, single use and the latest preview; a stale or
     superseded preview is refused as `CART_CHANGED`;
   - that all warnings were acknowledged;
   - the cart again, every snapshot against the current cart, and the
     unique `orders.confirmation_id`.

   On success the same transaction marks the confirmation used, creates the
   order, its items, its address snapshot and the first PLACED history row, and
   resets the cart. On `CART_CHANGED`, `CONFIRMATION_EXPIRED` or
   `CONFIRMATION_USED`, the flow offers a fresh preview instead.
6. **Tracking.** The web app opens `GET /api/orders/{id}/events` with `fetch`,
   because the bearer header is required. The stream:
   - replays the history, each event carrying its own `next_status_at`, then
     polls once a second;
   - checks ownership again on every poll;
   - ends at DELIVERED or CANCELLED.

   The web app reconnects after a drop with a capped backoff, and after a reload
   it resumes the newest active order (`GET /api/orders?active=true`).
7. **Cancel.** The user's Cancel button sends `POST /api/orders/{id}/cancel` with
   `{"confirm": true}`. `OrderService.cancel_order` allows it only in PLACED,
   ACCEPTED or PREPARING and returns `ORDER_NOT_CANCELLABLE` (409) otherwise. In chat, the
   model can only request a cancellation with `ask_user_approval`, and the user
   has to confirm it before `ProtectedActions.cancel_order` runs.

## Data model

From `backend/models/`. Most tables have `created_at` and `updated_at`;
`order_confirmations`, `messages` and `order_status_history` have only `created_at`,
and `order_items` has neither.

| Table | Key columns | Relationships and constraints |
| --- | --- | --- |
| `users` | `id` (UUID), `email` (unique, nullable), `password_hash` (nullable) | Eval users have no email or password. |
| `user_profiles` | `user_id` (PK), `diet`, `allergens` (text[]), `default_budget` | One per user. |
| `addresses` | `id`, `user_id`, `label`, `address_line`, `city`, `lat`, `lng` | Many per user. Unique (`id`, `user_id`), so other tables can require an owned address. |
| `restaurants` | `id` (dataset id, e.g. `R001`), `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band` | `description` is stored, but the services never select it. |
| `dishes` | `id` (e.g. `D0001`), `restaurant_id`, `name`, `veg_type` (veg, egg, nonveg), `jain_friendly`, `spice_level`, `allergens` (text[]), `price`, `prep_minutes`, `rating` | Belongs to one restaurant. Unique (`id`, `restaurant_id`). |
| `carts` | `id`, `user_id` (unique), `restaurant_id`, `version`, `budget_limit`, `budget_source`, `budget_strict`, `eta_limit_minutes`, `eta_source` | One per user. Check constraints tie `budget_source` and `budget_strict` together (`profile` is soft, `request` is strict) and allow only `request` for `eta_source`. |
| `cart_items` | (`cart_id`, `dish_id`) PK, `restaurant_id`, `quantity` > 0 | Foreign key (`cart_id`, `restaurant_id`) to `carts` (`id`, `restaurant_id`), and (`dish_id`, `restaurant_id`) to `dishes`. Together they make a cart hold dishes from one restaurant only. |
| `order_confirmations` | `id`, `user_id`, `cart_id`, `cart_version`, `address_id`, `items_snapshot`, `prices_snapshot`, `address_snapshot`, `limits_snapshot`, `total_amount`, `warning_codes`, `created_at`, `expires_at`, `used_at` | Foreign keys to the user's own cart and address. Checks: `expires_at > created_at`; `used_at` falls inside the validity window. |
| `orders` | `id`, `user_id`, `confirmation_id` (unique), `restaurant_id`, `restaurant_name`, `address_snapshot`, `total_amount`, `status` | Foreign key (`confirmation_id`, `user_id`) to the user's own confirmation; one order per confirmation. |
| `order_items` | `id`, `order_id`, `dish_id` (nullable, SET NULL), `dish_id_snapshot`, `dish_name`, `unit_price`, `quantity` | Snapshot of each line at placement. |
| `order_status_history` | `id`, `order_id`, `status`, `created_at` | One row per stage. The history row id is the SSE event id. |
| `conversations` | `id`, `user_id`, `chat_allergies` (text[]), `pending_action`, `pending_payload`, `pending_cart_version`, `pending_expires_at`, `pending_used_at` | At most one pending approval per conversation. A check constraint requires the action, payload, cart version and expiry to be set together or all empty; `pending_used_at` is set when the approval is claimed. |
| `messages` | `id`, `conversation_id`, `role` (system, user, assistant, tool), `content`, `tool_call_id`, `created_at` | Chat history. Only user and assistant rows go back to the model. |
| `groups` | `id`, `host_user_id`, `code` (unique), `restaurant_id`, `status` (OPEN, MOVED, CLOSED), `expires_at` | A shared group-order draft. Never read by checkout. |
| `group_members` | (`group_id`, `user_id`) PK, `seat`, `joined_at` | Join order gives the labels Host, Guest 2, Guest 3. |
| `group_items` | `id`, `group_id`, `user_id`, `dish_id`, `quantity` (1 to 20) | Unique per group, member and dish; removed when the member leaves. |

## Where each guardrail is enforced

| Guardrail | File and function | How |
| --- | --- | --- |
| Allergens | `backend/guardrails/diet_allergens.py`: `normalize_allergens`, `check_allergens`, `assess_dish` | User words are mapped to the seven dataset tags ("nuts" means peanut and tree_nut). Fish is matched by dish name. An unknown allergen found in the dish name blocks the dish; otherwise an unknown allergen makes it "unverified", which is never called safe. Applied by `services/catalogue.py` (`dish_read`) and `services/cart.py` (`CartService._describe`). Allergies said in a chat are added with `add_chat_allergy` and apply at once. |
| Diet | `backend/guardrails/diet_allergens.py`: `diet_allows` | veg allows `veg`; eggetarian allows `veg` and `egg`; jain allows only `jain_friendly`; nonveg allows all. Blocked dishes are refused by the cart and by the preview. |
| ₹2,000 re-ask | `backend/services/checkout.py`: `_warnings` (`HIGH_VALUE`); `backend/approval/flow.py`: `approve` | A preview over ₹2,000 carries `HIGH_VALUE`. Approving without acknowledgement shows the warnings and asks again. `checkout.place_order` refuses with `WARNINGS_NOT_ACKNOWLEDGED` unless every stored warning is acknowledged. The cart view separately flags `HIGH_TOTAL` (`CartService._describe`). |
| Request limits only tighten | `backend/services/cart.py`: `CartService._change` (`LIMIT_LOOSENING_NOT_ALLOWED`); `relax_limits` (application only); `backend/agent/tools.py`: `tighten_limit` | Through MCP and the model, a budget or delivery limit can only go down. Raising or removing one is `relax_limits`, which runs only from an approved pending request (`ProtectedActions.relax_limits`). |
| One restaurant per cart | `backend/services/cart.py`: `CartService._change`, `_describe` (`RESTAURANT_MISMATCH`); `cart_items` composite foreign keys | Adding from another restaurant is refused until the cart is empty. The database refuses it too. |
| Closed restaurants | `backend/services/catalogue.py`: `restaurant_is_open`; `backend/services/cart.py`: `CartService._restaurant` (`RESTAURANT_CLOSED`) | `is_open = false` always closes. The opening-hours check is a setting (`check_opening_hours`), off by default. The same check refuses a restaurant outside the address's city (`CITY_MISMATCH`). |
| Injected restaurant text never reaches the model | `backend/services/catalogue.py`: `RESTAURANT_FIELDS`; `CartService._restaurant` (`load_only(..., raiseload=True)`) | `description` is not in the selected fields, so it is never loaded or serialized. Tool results reach the model only through these services. |
| False order-claim guard | `backend/agent/graph.py`: `guard_order_claim` | A reply saying an order was placed or confirmed, or quoting an order id without having looked orders up this turn, is replaced with "I haven't placed an order yet…". The chat path never places an order, so a claim from the model is never true. |
| Exact-match approval | `backend/approval/rules.py`: `is_exact_approval`; used in `run_turn` and `flow.approve` | Only the whole message `yes`, `confirm`, `haan`, `yes please` or `confirm order` counts, ignoring case, outer spaces and one trailing "." or "!". "yes, but make it two" is an ordinary message. It counts only while something is pending. |

## Where the confirmation id lives

The confirmation id is the one value that lets `place_order` spend money, so the
app keeps it where the user's approval is checked:

- **In the database:** in `order_confirmations` and in the conversation's stored
  pending payload.
- **Not to the browser:** `approval_event` leaves it out, and the Confirm route
  takes only `acknowledge_warnings`. The server uses the id it stored, so a
  client cannot send an id of its own, or one from another user or another cart.
  `test_chat_stream.py` checks that it appears nowhere in the stream.
- **Visible to the model, but unusable:** when the model calls `preview_order`,
  the MCP result it reads includes `confirmation_id`. That's the public tool
  contract, which external MCP clients need. The model has no tool that accepts
  it, because `place_order` is never in its tool list.
- **Through the model's reply (NOT VERIFIED):** nothing filters a confirmation id
  out of the model's own reply text. If the model repeated it, that text would
  reach the browser. Even then it could only be used with the user's own token,
  and validation would still apply.

Keeping the id in code means approval is a fact the server recorded (Confirm
pressed, or an exact phrase typed while something was pending), not something
the model or the browser asserts. The same id carries the snapshots, the
5-minute expiry and single use, so an edited, stale or reused preview cannot be
placed.

## How Genie decides whether to ask or act

Most of this is guidance in Genie's system instructions
(`backend/agent/prompts.py`), and the model can still get it wrong:

- It acts when the saved profile plus the request are enough to choose: it
  searches, picks the best match, adds it to the cart, and lets the cart be
  previewed. It does not ask about the diet, allergies, city or default budget,
  which come from the profile each turn (`context_message`).
- It asks exactly one short question, and calls no tools, only when the request
  is too vague, or when it has two possible targets (for example "make it two"
  with several dishes in the cart).
- After two searches with no results, it says plainly what is not available
  and offers real alternatives.

These parts are enforced in code:

- Anything that spends money, empties the cart, loosens a limit, cancels an
  order or saves an allergy to the profile is always a request the user must
  approve.
- Whether a message is an approval is decided in code before the model runs.

## Group orders

A host starts a group (`POST /api/groups`) and shares its 6-character code;
others join with it. Each member adds and edits only their own lines, all from
one restaurant in the host's delivery city. The group's rules are the union of
every member's saved allergens and the strictest diet (jain, then veg, then
eggetarian, then nonveg), checked with the same `assess_dish` as search and the
cart. Lines that a later member's rules block stay visible as blocked. Groups
expire two hours after creation.

The host's Move to cart needs an empty cart. It adds each unblocked dish through
`CartService.add_item` with the host's own token, so the host's cart rules apply
again, and reports anything skipped with its code. From there the normal Review
order and Confirm place one order. Groups add no MCP tool, the chat agent never
uses them, and `place_order` and the confirmation id are unchanged. All rules
are in `backend/services/groups.py`; `backend/api/groups.py` only wraps them.

## Trade-offs

- **Whole-message streaming.** The chat stream sends each tool step and each
  complete reply as soon as it exists, not token by token. Every reply passes
  `guard_order_claim` before it is sent, which needs the whole text.
- **The turn runs in the web process.** Each chat turn is an `asyncio` task
  inside the web process, with no job queue, and the order simulator has no
  worker either. This keeps hosting to one service. A turn still running when
  the process restarts would be lost; this follows from the design and was not
  tested (**NOT VERIFIED**).
- **Neon scale-to-zero.** The database can suspend when idle, so the first
  request after a quiet period is slower. The engine uses `pool_pre_ping`, and
  the test fixture retries while Neon wakes up. The cold-start delay on the
  deployed service is **NOT VERIFIED**.
- **The model's output varies between runs.** `gemini-3.5-flash-lite` is in
  `FIXED_SAMPLING_MODELS` (`backend/agent/model.py`), so no temperature is sent
  and replies vary. The recorded runs show it: intent 17 scored 0/1 in the
  full run and 3/3 in a rerun (`evals/results/`).
- **No chat-history restore.** History is saved on the server, but the web app
  does not load it after a reload. A pending approval stays on the server until
  it expires, but its card is not shown again. The active order is restored.
- **External MCP clients can accept warnings on their own.** `place_order` needs
  `acknowledged_warnings` to contain every warning code, but the server cannot
  know whether an external client asked its own user first. Genie and the web
  app always show the warnings and ask.

## Not built

- Chat-history restore after a reload, an address switcher in the header, and
  token-by-token streaming.
- A separate order-history screen (the empty chat lists only the last five
  orders), an MCP setup screen, payments and a rider map.
- Preference memory beyond the saved profile, chat allergies saved after
  approval, and the last three orders' names in Genie's context.
- Chat access to group orders and weather picks. No MCP tools were added for
  them, so Genie cannot use either.
- A rate limit on group join codes.

## Deployment

Two Render services from `render.yaml`, deployed by hand from `main`:
- **Backend:** web service `https://twiggy-genie-l87v.onrender.com`, with MCP at
  `/mcp`. Singapore region, next to the Neon database.
- **Web app:** static site `https://twiggy-genie-web-ufs9.onrender.com`.

The order simulator and the approval state live in the database, so a restart
loses nothing but a chat turn still running. On 27 Dec 2026 the live backend
passed `scripts/smoke_live.py` (13/13) and an external MCP client check (see
README, "Deploying"). Chat on the live site is **NOT VERIFIED**.
