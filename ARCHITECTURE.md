# Twiggy Genie architecture

Twiggy Genie is a modular monolith: one Python backend owns the REST API and MCP
server and will host the LangGraph agent. A separate React frontend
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
- `backend/api/eval.py` and `backend/schemas/eval.py`: exact four-field eval input,
  atomic passwordless user/profile/default-address creation and seven-day tokens.
- `backend/api/catalogue.py`, `backend/schemas/catalogue.py` and
  `backend/services/catalogue.py`: authenticated, address-city-scoped search and
  full menus, using persisted profile guardrails and bounded validated filters.
  Restaurant descriptions are neither selected nor serialized. Earliest saved
  address is the deterministic default when no owned address ID is selected.
- `backend/services/delivery.py`: Haversine distance and dish preparation plus
  travel time at 25 km/h. Optional catalogue hours checks use Indian local time;
  a false `is_open` flag always closes the restaurant.
- `backend/services/cart.py` and `backend/schemas/cart.py`: token-scoped Python
  cart operations, owned conversation allergies, shared guardrails/availability,
  persistent limits, atomic replacements and per-user/cart locking. Services
  flush savepoints; callers commit. Failed operations preserve cart versions.
  Cart MCP tools call these services; cart REST and clear-approval integration
  remain future work. Empty carts may switch restaurants without resetting limits.
- `backend/services/checkout.py` and `backend/schemas/checkout.py`: typed saved-address
  previews, reusing the locked cart recheck and existing confirmation table.
  UUID4 confirmations snapshot items/prices/address/limits and warnings for five
  minutes without editing carts or creating orders. Shared confirmation validation
  checks ownership, expiry, used state, current cart version and latest preview.
  Superseded rows remain intact; monotonic creation timestamps order previews
  even with a coarse clock. Callers commit; failed previews roll back savepoints.
  Confirmed placement locks user/cart/confirmation and referenced inputs,
  rechecks shared cart rules and confirmed snapshots, and requires all stored
  warnings to be acknowledged. One transaction consumes the confirmation, creates
  the order/items/address snapshot/first PLACED history, and resets the cart.
  Failures roll back the operation; the MCP caller commits once. Existing owned
  confirmation foreign keys and a unique order-confirmation constraint also apply.
- `backend/simulator/orders.py`, `backend/services/orders.py` and
  `backend/schemas/orders.py`: deterministic placement-relative order progression,
  typed token-scoped tracking/listing/cancellation and injected-clock testing.
  Owned order row locks serialize catch-up/history and cancellation. Missing
  transitions are backfilled with scheduled times once; no worker or process-local
  state is required. CANCELLED is terminal; cancellation is idempotent and allowed
  only before PREPARING. Reads can write history, so wrappers commit successful
  calls. The simulator delivery timestamp is placement + 150 seconds; commerce
  preparation/travel ETA remains separate. No schema change is needed.
- `backend/api/orders.py`: bearer-authenticated SSE at
  `/api/orders/{order_id}/events`. Ownership is checked before headers and on
  subsequent polls. History UUIDs identify events. Existing history replays on
  reconnect; consumers can deduplicate by ID. Each polling session commits/closes
  before waiting, and streams stop on delivery, cancellation or lost authorization.
- `backend/mcp_server/server.py`: authenticated, stateless Streamable HTTP at
  `/mcp`, explicit Host/Origin allowlists and typed `get_user_profile`,
  `search_restaurants`, `get_menu`, seven cart tools, `preview_order`, `place_order`,
  `track_order`, `cancel_order` and `list_orders`.
  FastAPI owns its session-manager
  lifespan. Catalogue tools call the same services as REST; the user is always
  resolved from the token. `backend/mcp_server/schemas.py` defines typed result
  envelopes with service data or fixed rejection codes and MCP `isError` flags.
  A small SDK boundary translates Pydantic argument errors without echoing input.
  Cart mutations commit in the MCP wrapper after the shared service succeeds.
  MCP `clear_cart` always returns `APPROVAL_REQUIRED` and never dispatches to the
  real clear service. Only application code after a trusted Confirm click may
  invoke that service; the approval flow is reserved for Day 4.
  Successful checkout uses the same internal cart reset without exposing a clear
  argument. The future agent must keep place_order and cancel_order off its LLM
  tool list and call them through trusted approval code (a button for cancellation).
  External MCP clients can submit warning acknowledgements or cancellation calls
  themselves; the server cannot verify their human consent.
- `backend/guardrails/diet_allergens.py`: pure diet and allergen decisions,
  explicit user-word aliases and conservative unknown-allergen handling. Inputs
  are catalogue fields rather than ORM objects; no database or LLM calls occur.
  Search/menu/cart integration is implemented. Cart budget and ETA rules live in
  the cart service, independently of MCP or the LLM.
- `backend/auth.py`: Argon2id password hashing, 30-minute HS256 JWTs, a shared
  token-to-user resolver for REST/MCP and a REST bearer dependency. Eval issuance
  reuses the signer with a seven-day lifetime. No temporary token fallback exists.
- `backend/config.py`: typed configuration from environment variables and the
  root `.env`, with optional secrets and local non-secret defaults.
- `backend/database.py`: lazy synchronous SQLAlchemy/psycopg engine, session
  factory, shared declarative base, and closing FastAPI session dependency.
- `backend/models/`: the 13-table commerce and conversation schema with snapshots
  and database constraints; see [schema notes](docs/SCHEMA.md).
- `backend/migrations/` and `alembic.ini`: initial schema, cart ETA-source revision and a
  development-only online migration guard.
- `backend/tests/`: isolated settings, database, health, CORS, and dependency
  tests, plus opt-in Neon connection and rollback-based constraint tests.
- `frontend/`: React with JavaScript, Vite, and Tailwind CSS through its Vite plugin.

The frontend development server uses port 5173 and the backend uses port 8000.
Only `http://localhost:5173` and `http://127.0.0.1:5173` are allowed by default
for cross-origin GET, POST, PUT and DELETE requests. `FRONTEND_URL` changes the frontend origin;
the existing `CORS_ORIGINS` override remains supported. Environment variables
take precedence over the root `.env`. Loading configuration does not connect
to databases or call an LLM. The MCP route verifies bearer tokens through
the same user resolver as REST, then rechecks identity when reading a profile.
Database connections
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
| `api` | Authentication, profile, address, eval-token, search/menu routes and order SSE |
| `models` | Implemented SQLAlchemy persistence schema |
| `schemas` | Authentication/profile/address/eval/catalogue/cart/checkout/tracking schemas |
| `services` | Catalogue search, menus, availability, delivery calculations, carts, checkout and order lifecycle |
| `guardrails` | Dietary, allergen, and budget checks |
| `mcp_server` | JWT-authenticated profile/search/menu/cart/checkout/track/cancel/list tools |
| `agent` | LangGraph agent workflows |
| `approval` | Human approval handling |
| `simulator` | Deterministic order status timeline |

`data/raw` and `data/seed` reserve space for data sources and seed data.
`evals/sample_cases`, `evals/custom_cases`, and `evals/results` reserve space
for evaluation inputs and outputs. `.gitkeep` files preserve empty directories.

User approval UI and agent workflows remain unimplemented. MCP, LangChain MCP
adapters, and LangGraph dependencies are pinned.
Tests exercise MCP initialize/list/call over real loopback HTTP with the SDK,
including distinct eval identities and a login identity. All test-owned writes
run under outer rollback transactions; no existing data is cleaned up or reset.
LangChain adapter tests also list/call search and menus over real HTTP, compare
their data with REST and check distinct users' diets/allergies, including
overlapping calls. The test fixture serializes database connection access inside
its outer rollback transaction; HTTP clients themselves run concurrently.
The placement double-submit test checks exactly one order and one
CONFIRMATION_USED response across concurrent HTTP calls. It does not verify
contention between independently committed PostgreSQL transactions; that remains
NOT VERIFIED under the rollback-only test rule. Placement uses consistent
user/cart/confirmation lock order and the existing unique order-confirmation key.

Order lifecycle tests inject UTC clocks instead of waiting for the simulator.
Reopened sessions reconstruct elapsed steps from persisted placement time and
history. Real HTTP LangChain tests exercise tracking, listing, cancellation,
isolation and overlapping reads; SSE tests advance the clock without real waits
and verify delivery, cancellation during streaming and replayed history IDs.
These tests retain the same outer rollback and serialized-session limitation;
independent PostgreSQL transaction contention is NOT VERIFIED.
See [MCP dependency verification](docs/MCP_DEPENDENCIES.md) for installed APIs
and integration notes.
