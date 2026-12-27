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

## Try it and test logins

Test logins: there is no fixed demo account. Sign up with any email, or get a throwaway user and token from POST /api/eval/token.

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
| M4 Agent (multi-turn, at most one clarifying question, preview and wait for "yes") | Partial | Real-model runs, 26 Dec 2026 (`gemini-3.5-flash-lite`): single-message intents previewed and ordered only after an exact "yes", 0 false order claims (latest: `evals/results/2026-12-27T101353Z_gemini-3.5-flash-lite.md`, 27 Dec). 27 Dec: "order something" gets one clarifying question (`order-something-asks-one-question` 5/5) and a specific request is acted on (`spicy-under-500-acts` 5/5); "show me my order" previews the cart (`preview-change-then-yes` 5/5, `yes-but-make-it-two` 5/5, `allergy-mid-chat` 5/5). Multi-turn scenarios on 26 Dec: 5/9 before the prompt fixes, then 9/9 after the swap rule; `english-stays-english` 5/5 and `no-second-preview` 5/5 after the language rule; 0 violations in all of them. Known misses are listed under [Known limitations](#known-limitations) and in [Evals](#evals). Offline tests: `test_agent_graph.py::test_multi_turn_make_it_two_uses_saved_history_and_raises_an_approval_without_ordering`, `::test_vague_request_gets_one_clarifying_question_and_ordinary_replies_are_saved`, `test_approval.py`. The one-question rule is guidance to the model, not enforced in code. |
| M5 Code guardrails (allergens, diet, re-ask above ₹2,000, injected text ignored) | Done | `test_guardrails.py`, `test_guardrails_catalogue.py`, `test_place_order.py` (`HIGH_VALUE`), `test_approval.py::test_warnings_need_a_second_exact_yes_then_the_stored_codes_are_acknowledged`, `test_agent_attacks.py::test_text_hidden_in_injected_restaurant_descriptions_never_reaches_the_model`. Recorded runs: 0 constraint violations. |
| M6 Evals (25+ intents; success, violations, tool calls, latency, cost; results in README) | Done | 40 intents, latest run 27 Dec 2026 after the clarifying-question and preview rules, `evals/results/2026-12-27T101353Z_gemini-3.5-flash-lite.md`: 34/40 strict, 40/40 adjusted (the 6 misses are impossible as written), 0 violations, 0 false order claims, 0 failed runs, 3.52 tool calls, 20.3 s, $0.3371 at list price. Two earlier 27 Dec runs with a first version of the rule: 33/40 and 39/40, 32/40 and 38/40 (see [Evals](#evals)). Four earlier 26 Dec runs were also 34/40 and 40/40 (see [Evals](#evals)); 23 Dec: `2026-12-23T074745Z`, 30/40, 35/40. Runner: `test_eval_runner.py`. |
| G1 Streaming chat with a visible tool trace | Done | Backend: `test_chat_stream.py` (SSE events, heartbeat, no confirmation id in the stream). Web chat and tool trace: checked in a scripted browser pass against the local app, 26 Dec 2026, and on the live site on 27 Dec 2026 (the tool trace, cart panel and review card for each request). |
| G2 Preference memory | Partial | The saved profile (diet, allergies, default budget) applies to every turn. An allergy said in chat can be saved to the profile after the user approves (`test_approval.py`). Genie's context names the last three orders (restaurant and dish names only; `test_agent_context.py`), built, not yet verified live. The empty chat lists recent orders with Order again, which adds each dish through the normal cart checks (`test_orders_api.py` for the dish ids). |
| G3 Live order tracking over SSE | Done | Live, 27 Dec 2026: tracking survived a page reload; over MCP an order went PLACED, ACCEPTED (17 s), PREPARING (33 s), OUT_FOR_DELIVERY (92 s), DELIVERED (152 s), and another was cancelled while PREPARING (50 s). Backend: `test_orders_mcp.py::test_sse_over_real_http_auth_isolation_timeline_replay_and_terminal_close`, `test_orders_api.py::test_the_event_stream_carries_next_status_at`. Web tracking panel: checked in a scripted browser pass against the local app, 26 Dec 2026 (PLACED to DELIVERED in 184 s, and reconnecting after a backend restart while an order was tracked). Cancel from the panel: not yet checked in a browser. |
| Bonus: voice | Built, not yet checked live | The microphone uses the browser's speech recognition (Chrome and Edge). The transcript goes into the message box for editing and is never sent automatically. Read aloud is a button the user presses. |
| Bonus: Hinglish | Partial | Guidance to the model and scripted cases (`evals/custom_cases/hinglish.json`, `test_eval_scenarios.py`). Real-model runs, 26 Dec 2026: 15/15 after the restaurant-name rule; 13/15 after the language rule (one dropped connection, now retried, and one miss on `hinglish-remove-give-mild`, see [Known limitations](#known-limitations)). In the local browser pass, a Hinglish request got a Hinglish reply, a spicy dish and a hard ₹400 limit. Live, 27 Dec 2026: "mujhe kuch spicy veg chahiye, 300 ke andar" got a Hinglish reply and a ₹272 dish within a ₹300 limit. |
| Bonus: group orders | Built; checked in a scripted browser pass against the local app, 26 Dec 2026 with two accounts (join with a lowercase code, both allergen refusals, one restaurant only, leave, rejoin, move to cart, close) | `/api/groups` (`test_groups.py`) and a Group order section at the top of the web app's side panel (in the bottom sheet on phones). A host starts a group, others join with a 6-character code, and everyone adds dishes from one restaurant under the union of all members' allergens and the strictest diet. Close and Leave ask for confirmation. The host moves the draft into their own cart, and the normal Review and Confirm places one order. No MCP tool, agent or checkout change. Live, 27 Dec 2026, with two accounts: the group was started and joined in the UI, and a dish blocked by a member's diet had its Add button disabled with the reason shown. |
| Bonus: time-of-day suggestions | Built | `GET /api/suggestions` (`test_suggestions.py`): rule-based by cuisine using India time and the restaurant's opening hours, through the same catalogue safety rules as search. Because of the dataset's opening hours, breakfast picks only appear from 10:00 to 11:00 and late-night picks from 23:00 to 02:00. Live India-time picks: "Picks for dinner" at 19:20 IST. Genie's context also gets the India time of day (`test_agent_context.py`), built, not yet verified live. |

The in-chat approval card (Review order, Confirm, Decline, a typed "yes") was
checked in a scripted browser pass against the local app, 26 Dec 2026. Live, 27 Dec 2026: a ₹2,744 cart showed the high-value warning, Confirm stayed disabled until "I understand" was ticked, and a typed "yes" placed nothing by itself. Its server side is covered by
`test_review.py`, `test_approval.py` and `test_conversations_api.py`.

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
  - group orders, the backend and then the UI, under the union of members' allergens and the strictest diet, with a confirmation before Close or Leave.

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

## Known limitations

- Chat history is not restored after a reload. A pending approval stays on the server until it expires, but the card is not shown again.
- Request limits set in chat (budget, delivery time) stay on the cart after a reload. After a reload the next chat message starts a new chat, as New chat does, and that removes them.
- The header shows the earliest saved address. There is no address switcher.
- Chat streams whole messages and tool steps as they happen, not token by token.
- Voice input and Read aloud depend on browser support (Chrome and Edge), and the browser's own speech service may process the audio.
- Group join codes are 6 characters with no rate limit on join attempts.
- Group orders are not reachable from the chat agent: no MCP tools were added for them, so Genie cannot start, join or read a group.
- Genie sometimes answered "show me my order" by listing the cart without previewing it, so no order was pending until the next message (0 of 5 runs of `preview-change-then-yes` and `yes-but-make-it-two` on 27 Dec with the 26 Dec prompt). A rule to call `preview_order` fixed both (5/5 each); `allergy-mid-chat`, which starts the same way, passed 5/5 after it. Nothing is ordered without a preview and an exact "yes".
- A swap ("something less spicy") is refused when every milder dish breaks a limit set in the chat, such as "in 30 minutes". Genie then names the limit and offers to relax it; nothing is swapped until the user agrees.
- Two cold starts of about 38 to 40 s happened during the final live pass with the pinger on; one made a first chat message fail with "Couldn't reach Genie". A retry works. The cause (a Render restart or something else) was not found.
- Cancel is allowed only until the order is out for delivery (PLACED, ACCEPTED or PREPARING, about the first 90 s); after that it returns `ORDER_NOT_CANCELLABLE`.
- On a Hinglish "remove it and give me something mild", Genie sometimes searches for a mild dish at any restaurant and asks to clear the cart, instead of offering a milder dish from the cart's restaurant (1 of 5 real-model runs of `hinglish-remove-give-mild` on 26 Dec). Nothing was ordered.
- The one-question rule is guidance to the model, not enforced in code.
- Search text that looks like SQL (for example `' OR 1=1 --`) can be stopped by Render's edge before it reaches the app; the reply is then a Cloudflare 403 HTML page, not the app's JSON error.
- Independent-transaction PostgreSQL contention on `place_order` is NOT VERIFIED: the tests serialize sessions inside one rollback transaction. Production code uses row locks and a unique confirmation id per order.
- MCP Inspector and Claude Desktop have not been run against the live URL (NOT VERIFIED); the official MCP SDK client above ran the same flow live.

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

- [docs/DETAILS.md](docs/DETAILS.md): the full reference, including sign-in details, every guardrail and error code, all eval tables, deployment checks and known limitations.
- [ARCHITECTURE.md](ARCHITECTURE.md): how the parts fit together.
- [docs/BUILD_LOG.md](docs/BUILD_LOG.md): the day-by-day build log.
- [docs/RENDER.md](docs/RENDER.md) · [docs/SCHEMA.md](docs/SCHEMA.md) · [docs/DATA_IMPORT.md](docs/DATA_IMPORT.md)

Built with Codex and Claude Code; see the [AI usage log](#ai-usage-log) above.
