# Initial commerce schema

Revision `0001_initial_schema` creates exactly 13 application tables. Alembic
also maintains its own `alembic_version` bookkeeping table. No services, tools,
authentication implementation, catalogue importer, or startup DDL are added.

The inspected raw dataset remains unchanged and is not included in this schema
commit. Dataset descriptions and intents were treated as untrusted data.

## Dataset mapping

The JSON and CSV files contain the same ordered IDs: 120 restaurants and 3,000
dishes. Catalogue primary keys are strings so `R001` and `D0001` remain intact.
All source fields are represented:

- Restaurants: `id`, `name`, `city`, `cuisine`, `description`, `lat`, `lng`,
  `rating`, `open_hours`, `is_open`, `price_band`.
- Dishes: `id`, `restaurant_id`, `name`, `veg_type`, `jain_friendly`,
  `spice_level`, `allergens`, `price`, `prep_minutes`, `rating`.

Observed spice levels include 0, so the constraint is 0–5 despite the dataset
README saying 1–5. The observed price bands are 1–3; 1–4 is supported as documented
by the source schema. Descriptions are stored but must not be used as agent
instructions. No dataset rows are imported by this migration.

## Tables and invariants

| Table | Stored state and constraints |
| --- | --- |
| `users` | UUID identity; nullable unique email and nullable password hash for eval-token users. There is no plaintext password column. Future auth code must hash before persistence. |
| `user_profiles` | One row per user; diet is veg/jain/eggetarian/nonveg; allergens and optional nonnegative default budget. Unknown allergens remain representable. |
| `addresses` | User, optional address line, city, bounded latitude/longitude. Supports city-centre eval addresses without inventing street text. |
| `restaurants` | Original catalogue fields, coordinate/rating/price-band checks. |
| `dishes` | Original catalogue fields; veg/egg/nonveg; spice 0–5; nonnegative price, positive preparation time. |
| `carts` | One per user; optional single restaurant; nonnegative version; persistent budget/source/strictness and positive optional ETA limit. Profile budgets are soft; request budgets are strict. |
| `cart_items` | Unique cart/dish pair, positive quantity. Composite foreign keys require the dish and cart to have the same restaurant. |
| `order_confirmations` | Owned cart and address, snapshot cart version, items/prices/address/limits, numeric total, warning codes, five-minute default expiry, optional used timestamp within validity. |
| `orders` | Owned one-use confirmation, user, restaurant and restaurant-name snapshot, address snapshot, numeric total, one of the six required statuses. |
| `order_items` | Ordered dish ID/name, numeric unit price, positive quantity. Snapshot ID survives loss of the optional current-catalogue FK. |
| `order_status_history` | Order, one of the same six statuses, timezone-aware occurrence timestamp. |
| `conversations` | User, chat allergies and one pending approval slot: action/payload/cart version/expiry/used. Partial approvals and invalid used times are rejected. |
| `messages` | Conversation, system/user/assistant/tool role, content, optional tool-call ID, timestamp. |

Money uses `Numeric(12, 2)` and all timestamps use timezone-aware SQL types.
JSONB snapshots store historical structured data; snapshot money values should
be decimal strings (for example `"50.25"`), never floating-point recomputations
from the current catalogue. FK targets needed for ownership and same-restaurant
checks have explicit composite unique constraints.

Deleting test-owned cart items does not modify their cart's limits. Catalogue
edits cannot rewrite the independent ordered names, prices or address snapshots.
No trigger automatically advances cart versions or order statuses: those
transactional business rules belong to future services.

Indexes are limited to primary/unique enforcement and anticipated access paths:
addresses by user, restaurants by city, dishes by restaurant, orders and
conversations by user/time, items by order, status history by order/time, and
messages by conversation/time. JSON snapshots/descriptions have no search indexes.

## Migration and tests

Alembic reads settings, preserving the existing URL conversion/TLS handling.
Online migrations refuse any `APP_ENV` other than `development`. Importing models
or starting FastAPI never connects or calls `create_all`. The migration contains
explicit operations, independent of future model changes.

Review `backend/migrations/versions/0001_initial_schema.py` before applying.
The upgrade only creates the listed tables, constraints, indexes and Alembic's
tracking row. It does not reset a schema, alter existing tables, seed data or
run a downgrade.

```powershell
# Offline/local tests (real database tests skipped).
.\.venv\Scripts\python.exe -m pytest -q
# Development Neon constraints, metadata comparison, and rollback verification.
.\.venv\Scripts\python.exe -m pytest backend/tests/test_neon_constraints.py --run-neon -q --tb=short
```

Live constraint tests generate their own UUIDs/catalogue IDs and use outer
transactions with savepoints. Both valid and invalid test writes are rolled back;
they never reset tables or remove existing rows. Connection setup errors are
reported without credentials.

Verified on 21 December 2026: revision `0001_initial_schema` was applied to the
configured development Neon database. All 13 application tables and Alembic's
tracking table were confirmed; metadata comparison found no drift. The full
backend suite passed (`96 passed`, warnings treated as errors), and `pip check`
passed. After testing, every application table still had its pre-test row count
of zero. The diff/secret checks passed, and all six raw input file hashes remained
unchanged.

## Day 3 ETA source: 0002_cart_eta_source

The second revision adds nullable `carts.eta_source`. It is null exactly when
`eta_limit_minutes` is null, and otherwise must be `request`. The plan defines
no profile ETA default, so ETA limits are always hard request limits. Existing
non-null ETA limits are backfilled as requests without changing their amounts.
The table count remains 13; no data reset, startup migration or new table is added.

This additive migration was previewed before applying to development Neon.
Counts and checksums of all original columns matched before/after migration.
Cart versions are now advanced by `backend.services.cart`, which also implements
persistent limits and rollback-atomic item changes. The service does not commit;
its caller owns the outer transaction. Review both revisions before running
`alembic upgrade head` in a fresh development database.

## Group orders: 0003_group_orders

The third revision adds three tables and changes no existing table. The
application table count becomes 16.

| Table | Stored state and constraints |
| --- | --- |
| `groups` | Host user, unique 6-character uppercase code (`^[A-Z0-9]{6}$`), optional single restaurant, status OPEN/MOVED/CLOSED, `expires_at` after `created_at` (the service sets two hours). |
| `group_members` | (`group_id`, `user_id`) primary key, so a user joins a group once; `seat` (join order, 1 is the host, unique per group) and `joined_at`. Indexed by user. Labels such as "Guest 2" come from the seat; no name or email is stored or sent. |
| `group_items` | Member, dish and quantity 1–20, unique per group, member and dish. A composite foreign key to `group_members` removes a member's lines when they leave. |

"One open group per user", one restaurant per group, the effective diet and
allergen rules, and expiry are enforced in `backend.services.groups`, not by
constraints. Group rows never feed checkout: the host's move adds dishes through
`CartService`, and orders are still placed only from a cart preview. The
revision was applied to development Neon with `alembic upgrade head` (from
`0002_cart_eta_source`); no downgrade was run there.
