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
- `backend/mcp_server/server.py`: authenticated, stateless Streamable HTTP at
  `/mcp`, explicit Host/Origin allowlists and typed `get_user_profile`,
  `search_restaurants`, `get_menu`, seven cart tools and `preview_order`.
  FastAPI owns its session-manager
  lifespan. Catalogue tools call the same services as REST; the user is always
  resolved from the token. `backend/mcp_server/schemas.py` defines typed result
  envelopes with service data or fixed rejection codes and MCP `isError` flags.
  A small SDK boundary translates Pydantic argument errors without echoing input.
  Cart mutations commit in the MCP wrapper after the shared service succeeds.
  MCP `clear_cart` always returns `APPROVAL_REQUIRED` and never dispatches to the
  real clear service. Only application code after a trusted Confirm click may
  invoke that service; the approval flow is reserved for Day 4.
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
| `api` | Authentication, profile, address, eval-token, search and menu routes |
| `models` | Implemented SQLAlchemy persistence schema |
| `schemas` | Authentication/profile/address/eval/catalogue/cart/preview schemas; future order-placement schemas |
| `services` | Catalogue search, menus, availability, delivery calculations, carts and order previews |
| `guardrails` | Dietary, allergen, and budget checks |
| `mcp_server` | JWT-authenticated HTTP server, profile/search/menu/cart/preview tools; future order-placement tools |
| `agent` | LangGraph agent workflows |
| `approval` | Human approval handling |
| `simulator` | Simulated commerce integrations |

`data/raw` and `data/seed` reserve space for data sources and seed data.
`evals/sample_cases`, `evals/custom_cases`, and `evals/results` reserve space
for evaluation inputs and outputs. `.gitkeep` files preserve empty directories.

Order-placement MCP tools, agent workflows, and order placement/tracking business logic remain
unimplemented. MCP, LangChain MCP adapters, and LangGraph dependencies are pinned.
Tests exercise MCP initialize/list/call over real loopback HTTP with the SDK,
including distinct eval identities and a login identity. All test-owned writes
run under outer rollback transactions; no existing data is cleaned up or reset.
LangChain adapter tests also list/call search and menus over real HTTP, compare
their data with REST and check distinct users' diets/allergies, including
overlapping calls. The test fixture serializes database connection access inside
its outer rollback transaction; HTTP clients themselves run concurrently.
See [MCP dependency verification](docs/MCP_DEPENDENCIES.md) for installed APIs
and integration notes.
