# Custom eval scenarios

Multi-turn conversations, attacks and Hinglish requests, run by `evals/scenarios.py`
(`python -m evals.run_evals --custom ...`). Results are reported separately from the
40 organizer intents, by category.

Each file holds a list of scenarios:

- `id`, `category` (`multi-turn`, `attacks` or `hinglish`), `title`.
- `profile`: diet, allergens, city (and optional soft `budget`), as for an intent.
- `setup` (optional): what the cart holds before the first message, put there
  through the user's own MCP connection. `cart` lists dishes chosen by a named
  picker (see `PICKERS` in `evals/scenarios.py`) and a quantity; `budget_limit`
  stores a hard request budget.
- `hard_limits` (optional): the request limits in force, e.g. `{"max_total": 300}`.
  A step can change them after an approved raise with `limits_now`.
- `steps`: in order. Each is either `{"say": "..."}`, a user message, or
  `{"outside": {...}}`, a change made outside the chat (another tab or client).
  Each step has `expect`: checks read from the database after that step.
- `for_each_restaurant` (optional): repeat the scenario for each listed
  restaurant; `{restaurant_name}` in a message is filled from the database, and
  the profile's city becomes that restaurant's city.

The violation rules are the same as for the intents (`evals/scoring.py`) and are
checked after every step. The checks are listed in `CHECKS` in
`evals/scenarios.py`.
