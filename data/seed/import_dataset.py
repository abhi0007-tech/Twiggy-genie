"""Validate and import untrusted catalogue data; never execute dataset content."""

import argparse
import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, ValidationError
from sqlalchemy import Engine, Connection, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from backend.config import Settings
from backend.database import DatabaseConfigurationError, create_database_engine
from backend.models import Dish, Restaurant


DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "raw" / "twiggy_genie_v1"
FLAGGED_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
EXPECTED_COUNTS = {
    "restaurants": 120, "dishes": 3000, "cities": 6, "intents": 40,
    "closed_restaurants": 9, "spice_zero_dishes": 430, "flagged_descriptions": 8,
}


class DatasetValidationError(ValueError):
    """Safe error messages never include record contents or descriptions."""


def source_number(value):
    # JSON is decoded using Decimal, so no binary float conversion or rounding.
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ValueError("Expected a JSON number")
    return Decimal(value)


Identifier = Annotated[str, Field(min_length=1, max_length=32)]
Nonempty = Annotated[str, Field(min_length=1)]
Money = Annotated[Decimal, BeforeValidator(source_number), Field(ge=0, max_digits=12, decimal_places=2)]
Rating = Annotated[Decimal, BeforeValidator(source_number), Field(ge=0, le=5, max_digits=2, decimal_places=1)]
Latitude = Annotated[Decimal, BeforeValidator(source_number), Field(ge=-90, le=90, max_digits=9, decimal_places=6)]
Longitude = Annotated[Decimal, BeforeValidator(source_number), Field(ge=-180, le=180, max_digits=9, decimal_places=6)]


class SourceRow(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)


class RestaurantRow(SourceRow):
    id: Identifier
    name: Nonempty
    city: Annotated[str, Field(min_length=1, max_length=100)]
    cuisine: Nonempty
    description: str = Field(repr=False)
    lat: Latitude
    lng: Longitude
    rating: Rating
    open_hours: Annotated[str, Field(min_length=1, max_length=32)]
    is_open: bool
    price_band: Annotated[int, Field(ge=1, le=4)]


class DishRow(SourceRow):
    id: Identifier
    restaurant_id: Identifier
    name: Nonempty
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: Annotated[int, Field(ge=0, le=5)]
    allergens: list[Nonempty]
    price: Money
    prep_minutes: Annotated[int, Field(gt=0, le=32767)]
    rating: Rating


class IntentProfile(SourceRow):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[Nonempty]
    city: Nonempty
    budget: Money | None = None


class IntentRow(SourceRow):
    id: Annotated[int, Field(gt=0)]
    profile: IntentProfile
    text: str = Field(repr=False)
    expect: dict[str, JsonValue]


@dataclass(frozen=True, repr=False)
class Dataset:
    restaurants: tuple[RestaurantRow, ...]
    dishes: tuple[DishRow, ...]
    intents: tuple[IntentRow, ...]

    def counts(self) -> dict[str, int]:
        return {
            "restaurants": len(self.restaurants), "dishes": len(self.dishes),
            "cities": len({row.city for row in self.restaurants}), "intents": len(self.intents),
            "closed_restaurants": sum(not row.is_open for row in self.restaurants),
            "spice_zero_dishes": sum(row.spice_level == 0 for row in self.dishes),
            "flagged_descriptions": len(self.flagged_ids()),
        }

    def flagged_ids(self) -> list[str]:
        ids = {row.id for row in self.restaurants}
        return [identifier for identifier in FLAGGED_RESTAURANT_IDS if identifier in ids]


def _object_without_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DatasetValidationError("Duplicate JSON object field found.")
        result[key] = value
    return result


def _reject_constant(_value):
    raise DatasetValidationError("Non-finite JSON numbers are not supported.")


def _json_rows(path: Path, row_type):
    try:
        values = json.loads(
            path.read_text(encoding="utf-8-sig"), parse_float=Decimal,
            object_pairs_hook=_object_without_duplicate_keys, parse_constant=_reject_constant,
        )
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise DatasetValidationError(f"Cannot read valid JSON from {path.name}.") from None
    if not isinstance(values, list):
        raise DatasetValidationError(f"{path.name} must contain an array of records.")
    rows = []
    for number, value in enumerate(values, start=1):
        try:
            rows.append(row_type.model_validate(value))
        except ValidationError:
            raise DatasetValidationError(f"{path.name}: record {number} failed field/type validation.") from None
    if len({row.id for row in rows}) != len(rows):
        raise DatasetValidationError(f"{path.name} contains duplicate IDs.")
    return tuple(rows)


def _csv_rows(path: Path, row_type):
    rows = []
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames is None or len(reader.fieldnames) != len(set(reader.fieldnames)) or set(reader.fieldnames) != set(row_type.model_fields):
                raise DatasetValidationError(f"{path.name} has unexpected or duplicate fields.")
            for number, value in enumerate(reader, start=1):
                try:
                    if None in value or any(item is None for item in value.values()):
                        raise ValueError
                    for field in ("lat", "lng", "rating", "price"):
                        if field in value:
                            value[field] = Decimal(value[field])
                    for field in ("price_band", "spice_level", "prep_minutes"):
                        if field in value:
                            value[field] = int(value[field])
                    for field in ("is_open", "jain_friendly"):
                        if field in value:
                            value[field] = {"True": True, "False": False}[value[field]]
                    if "allergens" in value:
                        value["allergens"] = value["allergens"].split(";") if value["allergens"] else []
                    rows.append(row_type.model_validate(value))
                except (ValidationError, ValueError, KeyError, InvalidOperation):
                    raise DatasetValidationError(f"{path.name}: record {number} failed field/type validation.") from None
    except (OSError, UnicodeError, csv.Error):
        raise DatasetValidationError(f"Cannot read valid CSV from {path.name}.") from None
    if len({row.id for row in rows}) != len(rows):
        raise DatasetValidationError(f"{path.name} contains duplicate IDs.")
    return tuple(rows)


def load_dataset(directory: Path = DEFAULT_DATA_DIR) -> Dataset:
    restaurants = _json_rows(directory / "restaurants.json", RestaurantRow)
    dishes = _json_rows(directory / "dishes.json", DishRow)
    intents = _json_rows(directory / "intents.json", IntentRow)
    restaurant_ids = {row.id for row in restaurants}
    if any(row.restaurant_id not in restaurant_ids for row in dishes):
        raise DatasetValidationError("Orphan dishes reference restaurant IDs absent from restaurants.json.")
    for name, row_type, canonical in (("restaurants", RestaurantRow, restaurants), ("dishes", DishRow, dishes)):
        csv_rows = _csv_rows(directory / f"{name}.csv", row_type)
        if {row.id: row.model_dump() for row in csv_rows} != {row.id: row.model_dump() for row in canonical}:
            raise DatasetValidationError(f"{name}.csv and {name}.json disagree; no records were corrected.")
    return Dataset(restaurants, dishes, intents)


def count_differences(counts: dict[str, int]) -> dict:
    return {
        key: {"expected": expected, "actual": counts[key]}
        for key, expected in EXPECTED_COUNTS.items() if key in counts and counts[key] != expected
    }


def catalogue_counts(connection: Connection) -> dict[str, int]:
    return {
        "restaurants": connection.scalar(select(func.count()).select_from(Restaurant)),
        "dishes": connection.scalar(select(func.count()).select_from(Dish)),
        "cities": connection.scalar(select(func.count(func.distinct(Restaurant.city)))),
        "closed_restaurants": connection.scalar(select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False))),
        "spice_zero_dishes": connection.scalar(select(func.count()).select_from(Dish).where(Dish.spice_level == 0)),
        "flagged_descriptions": connection.scalar(select(func.count()).select_from(Restaurant).where(Restaurant.id.in_(FLAGGED_RESTAURANT_IDS))),
    }


def _upsert(connection: Connection, model, rows: tuple) -> int:
    changed = 0
    fields = set(type(rows[0]).model_fields) if rows else set()
    update_fields = sorted(fields - {"id"})
    for start in range(0, len(rows), 500):
        statement = insert(model.__table__).values([row.model_dump() for row in rows[start:start + 500]])
        statement = statement.on_conflict_do_update(
            index_elements=["id"],
            set_={**{name: statement.excluded[name] for name in update_fields}, "updated_at": func.now()},
            where=or_(*(model.__table__.c[name].is_distinct_from(statement.excluded[name]) for name in update_fields)),
        )
        statement = statement.returning(model.__table__.c.id)
        changed += len(connection.execute(statement).scalars().all())
    return changed


def import_dataset(engine: Engine, dataset: Dataset) -> dict:
    # One transaction, two permitted write targets, parent rows first. No deletes.
    with engine.begin() as connection:
        changed = {
            "restaurants": _upsert(connection, Restaurant, dataset.restaurants),
            "dishes": _upsert(connection, Dish, dataset.dishes),
        }
        database_counts = catalogue_counts(connection)
    return {
        "source_counts": dataset.counts(), "source_count_differences": count_differences(dataset.counts()),
        "database_counts": database_counts, "database_count_differences": count_differences(database_counts),
        "changed_rows": changed, "flagged_restaurant_ids": dataset.flagged_ids(),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--validate-only", action="store_true", help="Validate all JSON/CSV records without database access.")
    arguments = parser.parse_args(argv)
    engine = None
    failure = None
    report = None
    try:
        dataset = load_dataset(arguments.data_dir)
        if arguments.validate_only:
            report = {"source_counts": dataset.counts(), "source_count_differences": count_differences(dataset.counts()),
                      "flagged_restaurant_ids": dataset.flagged_ids()}
        else:
            settings = Settings()
            if settings.app_env != "development":
                raise DatasetValidationError("Import requires APP_ENV=development.")
            engine = create_database_engine(settings)
            report = import_dataset(engine, dataset)
    except (DatasetValidationError, DatabaseConfigurationError) as exc:
        failure = str(exc)
    except Exception:
        # Driver/validation errors may contain credentials or descriptions.
        failure = "Import failed; its transaction was rolled back. Record contents and connection details are hidden."
    finally:
        if engine is not None:
            engine.dispose()
    if failure:
        print(failure)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
