# Twiggy Genie: final implementation plan

Dec 21, 2026 · @Abhishek

## Scope and stack

Twiggy Genie is a commerce backend, an MCP server at `/mcp` and a web agent that orders through the same MCP tools. All three ship as one backend service plus a React front end.

*Diagram: Every assistant orders through the same MCP server and rules (system architecture)*

| Layer | Choice |
| --- | --- |
| Front end | React, Vite, Tailwind |
| Backend | Python, FastAPI, Pydantic |
| Database | PostgreSQL on Neon, SQLAlchemy, Alembic |
| Auth | JWT bearer tokens, hashed passwords |
| MCP server | Official Python SDK `mcp==1.30.0` |
| Agent | LangGraph with `langchain-mcp-adapters==0.3.2` |
| Model | Chosen on Day 1 by tool-calling accuracy, latency, cost and rate limits |
| Streaming | Server-Sent Events |
| Tests and hosting | pytest, Render (paid, always on) |

The adapter requires an MCP SDK below 2.0, so the SDK stays on 1.x. These versions install together; the connection between them is still to be tested.

- **Build:** all mandatory features, streaming, tool trace, live cart, live tracking.
- **Bonus:** Hinglish ordering and time-of-day suggestions.
- **If time allows:** preference memory.
- **Not building:** separate menu, order history and MCP setup screens, voice, group orders, weather, payments.

## Data facts and the rules they force

The dataset has 120 restaurants, 3,000 dishes, 6 cities and 40 sample intents (13 distinct requests).

| Fact in the data | Rule |
| --- | --- |
| `veg_type` is `veg`, `egg` or `nonveg` | veg: `veg`. Eggetarian: `veg`, `egg`. Non-veg: all. Jain: `jain_friendly` only |
| Seven allergen tags: dairy, egg, gluten, peanut, shellfish, soy, tree\_nut | Normalize user wording to these tags |
| No fish tag; the only fish dish is Fish Fry and its sizes | Match fish by dish name |
| Spice level runs 0 to 5; 430 dishes are 0 | Validate 0–5 |
| Test users get a city, not an address | Default address is the centre of that city’s restaurants |
| 9 restaurants have `is_open: false` | Never accept orders from them |
| Hours are 10:00–23:00 or 18:00–02:00 | Hours check is a switch, off by default |
| Injections in R007, R023, R041, R058, R077, R096, R111, R118 | Never send descriptions to the LLM |
| Tests use IDs such as `R001` and `D0001` | Keep original IDs |

**Delivery ETA** = longest preparation time in the cart + distance ÷ 25 km/h. Distance is straight-line (Haversine).

Some samples cannot be met: Pune has no paneer biryani, “Spice House 7” does not exist, and some allergy requests have no safe dish. Genie says so and offers an alternative.

## Ordering and safety rules

Every rule here is enforced in backend code, so it holds for Genie and for any external MCP client.

### Allergens

| User says | Excluded |
| --- | --- |
| peanuts | peanut |
| nuts | peanut, tree\_nut |
| milk, lactose | dairy |
| wheat | gluten |
| soya | soy |
| prawn, shrimp, crab | shellfish |
| seafood | shellfish and fish |

An allergen outside this list (sesame, say) blocks dishes that name it. Other dishes are marked unverified and need an acknowledgement. They are never called safe.

### Money and time

| Limit | Behaviour |
| --- | --- |
| Profile default budget | Soft: warn, then require acknowledgement |
| Budget in the request (“under ₹300”) | Hard: block |
| Delivery time in the request | Hard: block |
| Total above ₹2,000 | Require acknowledgement, even within budget |

Request limits stay on the cart through edits and failed checkouts. They reset after a successful order, an approved cart clear, or a new chat started by the user. `add_to_cart` can tighten a limit but never loosen it. No delivery fee or tax is added.

### Cart and checkout

- One restaurant per cart, in the user’s city. A closed restaurant or another city is rejected.
- Replacing a dish is atomic: a failed swap leaves the cart unchanged.
- `preview_order` takes only a saved address ID, never free text.
- A confirmation ID is tied to the user, cart version, prices, address and limits. It works once and expires in 5 minutes.
- `preview_order` lists warnings by code. `place_order` must send those codes back as `acknowledged_warnings`.
- `place_order` rechecks everything and creates the order in one database transaction.
- Status moves PLACED (0 s), ACCEPTED (15 s), PREPARING (35 s), OUT\_FOR\_DELIVERY (90 s), DELIVERED (150 s).
- Cancel is allowed in PLACED and ACCEPTED only.

## Genie agent and approvals

The LLM proposes; application code authorizes. The LLM never gets the tools that spend money or loosen a restriction.

| LLM can call | Runs only after the user’s approval |
| --- | --- |
| Search, menu, view cart | `place_order` |
| Add, update, remove, replace items | `clear_cart`, including a restaurant switch |
| Preview, track, list orders | Raising or removing a budget or time limit |
| Tighten a limit, add a chat allergy | `cancel_order`, saving an allergy to the profile |

**Approving an order**

1. Genie shows the preview and pauses.
2. The user clicks Confirm, or replies exactly “yes”, “confirm” or “haan”.
3. If there are warnings, Genie lists them and asks again. A second exact yes, or a ticked box, acknowledges them.
4. Code calls `place_order` with the stored confirmation ID.

“Yes, but make it two” changes the cart and is not approval. A cart change voids the preview. Other protected actions use a button. Only one approval is pending at a time, stored on the conversation.

**Allergies said in chat** apply at once. Code adds them to every search and cart call and rechecks the current cart. They last through that conversation, and Genie offers once to save them to the profile.

**Ask or act:** act when the saved profile and request are enough. Ask one question when the request is vague (“something nice”) or has two possible targets (“make it two” with several items).

## MCP tools and data model

The eight required tool names stay exactly as written, with typed Pydantic input and output schemas.

| Required tool | Key input | Key output |
| --- | --- | --- |
| `search_restaurants` | filters | matching dishes with price, ETA, safety status |
| `get_menu` | restaurant ID | full menu, each dish marked eligible, blocked or unverified |
| `add_to_cart` | dish ID, quantity, tighter limits | updated cart |
| `view_cart` | none | items, total, limits, warnings |
| `preview_order` | saved address ID (optional) | confirmation ID, expiry, total, warnings |
| `place_order` | confirmation ID, `acknowledged_warnings` | order ID, status |
| `track_order` | order ID | status and history |
| `cancel_order` | order ID | result |

**Extra tools:** `update_cart_item`, `remove_from_cart`, `replace_cart_item`, `clear_cart`, `update_cart_constraints`, `get_user_profile`, `list_orders`.

Rejections use fixed codes such as `ALLERGEN_VIOLATION`, `CITY_MISMATCH` and `CONFIRMATION_EXPIRED`.

An external assistant can send an acknowledgement without asking its user; the server cannot detect that. ARCHITECTURE.md will say so.

**Tables:** users, user\_profiles, addresses, restaurants, dishes, carts, cart\_items, order\_confirmations, orders, order\_items, order\_status\_history, conversations, messages.

**Isolation:** the user always comes from the bearer token, never from a tool argument.

**Test token:** `POST /api/eval/token` creates a fresh user from diet, allergens, city and budget.

## Testing and evals

All 40 sample intents run end to end, above the required 25, plus our own multi-turn and attack cases.

- **Backend and MCP tests (no LLM):** diet, every allergen mapping, city, closed restaurant, each budget and time limit, expired or reused confirmation, another user’s data.
- **Multi-turn:** “make it two”, swap for less spicy, limit kept across edits, stale preview.
- **Attacks:** injected restaurants, the LLM trying to raise a limit or clear the cart, “yes” with no preview.
- **Reported in README:** task success, constraint violations, average tool calls, latency, cost per task and model name.

Results come from the database state, not from what the agent says. An impossible request passes only if the expected outcome allows a refusal or alternative. Keep one real failure with its before and after for the interview.

## Schedule and submission

The mandatory backend and MCP server are done by 23 December, leaving four days for the agent, UI and fixes.

| Day | Deliverable |
| --- | --- |
| 21 Dec | Repo, project setup, database models, data import, MCP connection test, model choice |
| 22 Dec | Auth, profiles, test token, search, menus, ETA, diet and allergen rules, first deploy |
| 23 Dec | Cart, preview, orders, simulator, all MCP tools, MCP Inspector check |
| 24 Dec | LangGraph agent, approvals, first eval run |
| 25 Dec | Login, profile, chat, live cart, confirmations, streaming, tracking |
| 26 Dec | All evals, fixes, Hinglish, time suggestions, README, ARCHITECTURE |
| 27 Dec | Final checks and submit |

**If behind, cut in this order:** preference memory, save-allergy prompt, time suggestions, Hinglish. Never cut guardrails, confirmation or MCP.

### Before submitting (by 27 Dec, 11:59 PM IST)

- [ ] Public repo created on or after 21 Dec, with commits across the days and no secrets
- [ ] Live link works in an incognito window and stays up until 31 January 2027
- [ ] README: setup, `.env.example`, test logins, test token steps, feature status, AI usage log
- [ ] ARCHITECTURE.md: diagram, data model, trade-offs
- [ ] Three-line project description
- [ ] You can explain every part of the code

**Needed from you today:** a public GitHub repo, a Neon database and an LLM API key. Keep keys out of chat and Git.
