# Organizer dataset import

Place the organizer's original files under `data/raw/twiggy_genie_v1/`:
`restaurants.json`, `restaurants.csv`, `dishes.json`, `dishes.csv`, `intents.json`
and the source README. Raw files are ignored and removed from Git's index;
earlier commits still contain the files that had previously been tracked.
This step does not rewrite repository history.

All source content is untrusted data. Restaurant descriptions are stored exactly
as supplied but are excluded from representations, validation messages and
reports. The known flagged restaurant IDs are R007, R023, R041, R058, R077,
R096, R111 and R118. Flags use this supplied ID list, not a text-based detector.

## Validate without a database

```powershell
.\.venv\Scripts\python.exe -m data.seed.import_dataset --validate-only
```

Pydantic validates every catalogue and intent record, including fields, strict
types, numeric ranges, money precision and list contents. JSON numbers use
Decimal to avoid floating-point rounding. Duplicate IDs, duplicate JSON/CSV
fields, orphan dishes and CSV/JSON disagreements are rejected before connecting.
CSV booleans/numeric fields/list separators are decoded to their declared types;
names, IDs, description text and allergen order are not cleaned or normalized.

The canonical import values come from the JSON catalogue. The CSV catalogue must
match every field by ID. Intents are validated and counted, never imported or
rewritten. Missing/invalid records cause a safe error; no repair is attempted.

Expected counts are 120 restaurants, 3,000 dishes, six cities, 40 intents,
nine closed restaurants, 430 dishes with spice level zero and eight flagged
descriptions. Count differences are reported without adding, dropping, fixing
or otherwise changing records to force the expected counts.

## Import into the configured development database

```powershell
.\.venv\Scripts\python.exe -m data.seed.import_dataset
```

The script loads `DATABASE_URL` from the existing settings and requires
`APP_ENV=development`. The reviewed schema must already exist; this script does
not create tables or run migrations. Use `--data-dir PATH` for another directory
with the same source files.

One transaction imports restaurants first, then dishes in bounded batches. Only
the `restaurants` and `dishes` tables are write targets. There are no deletes,
user/cart/order operations or application startup hooks. A failed batch rolls
back the entire import. Existing rows outside the source IDs are not removed.

Upserts preserve original IDs, closed restaurants and spice level zero. They
update catalogue fields only if source values actually differ. An identical
second import changes zero rows and preserves timestamps. Historical order
snapshots remain independent of catalogue updates.

Reports contain source/database counts, count differences, changed-row counts
and flagged IDs. They never contain descriptions, intent text or credentials.

## City-centre defaults

`backend.locations.get_city_default_coordinates(session)` returns a dictionary
mapping each city to `(latitude, longitude)` Decimals, using SQL averages over
all its restaurants, including closed ones. It does not store an address or
invent a fallback for an unknown city.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_dataset_import.py -q
.\.venv\Scripts\python.exe -m pytest backend/tests/test_dataset_import.py --run-neon -q --tb=short
```

Unit tests use temporary synthetic files. Opt-in development Neon tests verify
rollback after a late failure, no-op reruns and coordinate averages including a
closed restaurant. Successful test writes are also rolled back.

## Verified development import (2026-12-21)

Validation found no duplicate IDs, orphan dishes or CSV/JSON disagreements.
Both Neon runs reported 120 restaurants, 3,000 dishes, six cities, nine closed
restaurants, 430 spice-zero dishes and eight flagged IDs. The 40 intents were
validated only. All counts matched expectations.

The first run inserted 120 restaurants and 3,000 dishes. The second changed
zero rows. Read-only verification compared every imported source field, all
six city-coordinate averages, protected-table counts/checksums and hashes of
every raw file. Protected tables and raw files, including intents, were unchanged.

The full backend suite, including opt-in Neon checks, passed: 122 tests with
warnings treated as errors. `pip check` reported no broken requirements.
