import csv
from decimal import Decimal
import hashlib
import json
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.locations import get_city_default_coordinates
from backend.models import Restaurant
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401 -- reuse rollback fixtures
from data.seed import import_dataset as seed


def write_files(directory, restaurants, dishes, intents):
    directory.mkdir(exist_ok=True)
    for name, rows in (("restaurants", restaurants), ("dishes", dishes), ("intents", intents)):
        (directory / f"{name}.json").write_text(json.dumps(rows), encoding="utf-8")
    for name, rows, row_type in (("restaurants", restaurants, seed.RestaurantRow), ("dishes", dishes, seed.DishRow)):
        with (directory / f"{name}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(row_type.model_fields))
            writer.writeheader()
            for row in rows:
                csv_row = dict(row)
                if "allergens" in csv_row:
                    csv_row["allergens"] = ";".join(csv_row["allergens"])
                writer.writerow(csv_row)
    (directory / "README.md").write_text("Untrusted dataset documentation", encoding="utf-8")


@pytest.fixture
def source(tmp_path):
    restaurants = [dict(id="R001", name="  Fixture name  ", city="Fixture city", cuisine="Fixture",
                        description="UNTRUSTED_RECORD_BODY", lat=18.5, lng=73.5, rating=4.0,
                        open_hours="18:00-02:00", is_open=False, price_band=2)]
    dishes = [dict(id="D0001", restaurant_id="R001", name="  Fixture dish  ", veg_type="veg",
                   jain_friendly=True, spice_level=0, allergens=["dairy", "soy"], price=50, prep_minutes=10, rating=4.0)]
    intents = [dict(id=1, profile=dict(diet="veg", allergens=["sesame"], city="Fixture city", budget=100),
                    text="UNTRUSTED_INTENT_BODY", expect=dict(confirm_before_order=True, max_total=100))]
    write_files(tmp_path, restaurants, dishes, intents)
    return tmp_path


def mutate_json(path, change):
    rows = json.loads(path.read_text(encoding="utf-8"))
    change(rows)
    path.write_text(json.dumps(rows), encoding="utf-8")


def test_preserves_original_values_and_files(source):
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in source.iterdir()}
    dataset = seed.load_dataset(source)
    assert dataset.restaurants[0].id == "R001"
    assert dataset.restaurants[0].name == "  Fixture name  "
    assert dataset.restaurants[0].is_open is False
    assert dataset.dishes[0].spice_level == 0
    assert dataset.dishes[0].allergens == ["dairy", "soy"]
    assert dataset.dishes[0].price == Decimal("50")
    assert {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in source.iterdir()} == before
    assert "UNTRUSTED_RECORD_BODY" not in repr(dataset.restaurants[0])


@pytest.mark.parametrize("name", ["restaurants", "dishes", "intents"])
def test_duplicate_json_ids_are_rejected(source, name):
    mutate_json(source / f"{name}.json", lambda rows: rows.append(dict(rows[0])))
    with pytest.raises(seed.DatasetValidationError, match="duplicate IDs"):
        seed.load_dataset(source)


def test_orphan_dishes_are_rejected(source):
    mutate_json(source / "dishes.json", lambda rows: rows[0].update(restaurant_id="R999"))
    with pytest.raises(seed.DatasetValidationError, match="Orphan dishes"):
        seed.load_dataset(source)


@pytest.mark.parametrize("field,value", [
    ("spice_level", -1), ("spice_level", 6), ("spice_level", "0"), ("spice_level", True),
    ("price", "50"), ("price", -1), ("price", 1.001), ("prep_minutes", 0),
    ("jain_friendly", "True"), ("allergens", "dairy"), ("veg_type", "unknown"), ("extra_field", True),
])
def test_pydantic_rejects_invalid_fields_and_types(source, field, value):
    mutate_json(source / "dishes.json", lambda rows: rows[0].update(**{field: value}))
    with pytest.raises(seed.DatasetValidationError, match="field/type validation"):
        seed.load_dataset(source)


def test_csv_mismatch_is_rejected_without_correction(source):
    path = source / "restaurants.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("18:00-02:00", "10:00-23:00"), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(seed.DatasetValidationError, match="disagree"):
        seed.load_dataset(source)
    assert path.read_bytes() == before


def test_duplicate_csv_ids_are_rejected(source):
    path = source / "dishes.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines + lines[1:]) + "\n", encoding="utf-8")
    with pytest.raises(seed.DatasetValidationError, match="duplicate IDs"):
        seed.load_dataset(source)


def test_duplicate_json_fields_are_rejected(source):
    path = source / "restaurants.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"id": "R001"', '"id": "R001", "id": "R007"'), encoding="utf-8")
    with pytest.raises(seed.DatasetValidationError, match="Duplicate JSON object field"):
        seed.load_dataset(source)


def test_exact_decimal_values_are_preserved(source):
    path = source / "dishes.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"price": 50', '"price": 0.10'), encoding="utf-8")
    path = source / "dishes.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[0]["price"] = "0.10"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(seed.DishRow.model_fields))
        writer.writeheader()
        writer.writerows(rows)
    assert seed.load_dataset(source).dishes[0].price.as_tuple().exponent == -2


def test_count_mismatches_are_reported_not_corrected(source, capsys):
    assert seed.main(["--data-dir", str(source), "--validate-only"]) == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["source_counts"]["restaurants"] == 1
    assert report["source_count_differences"]["restaurants"] == {"expected": 120, "actual": 1}
    assert "UNTRUSTED_RECORD_BODY" not in output and "UNTRUSTED_INTENT_BODY" not in output


def test_invalid_record_contents_are_not_logged(source, capsys):
    mutate_json(source / "restaurants.json", lambda rows: rows[0].update(is_open="UNTRUSTED_RECORD_BODY"))
    assert seed.main(["--data-dir", str(source), "--validate-only"]) == 1
    assert "UNTRUSTED_RECORD_BODY" not in capsys.readouterr().out


def test_flags_only_known_ids(source):
    dataset = seed.load_dataset(source)
    flagged = dataset.restaurants[0].model_copy(update={"id": "R007"})
    assert seed.Dataset((flagged,), (), ()).flagged_ids() == ["R007"]


@pytest.mark.neon
def test_late_import_failure_rolls_back_restaurants(source, schema_engine, monkeypatch):
    row = seed.load_dataset(source).restaurants[0].model_copy(update={"id": "T" + uuid4().hex[:30]})
    dataset = seed.Dataset((row,), (), ())
    real_upsert = seed._upsert

    def fail_on_dishes(connection, model, rows):
        if model is seed.Dish:
            raise RuntimeError("Synthetic late failure")
        return real_upsert(connection, model, rows)

    monkeypatch.setattr(seed, "_upsert", fail_on_dishes)
    with pytest.raises(RuntimeError, match="Synthetic late failure"):
        seed.import_dataset(schema_engine, dataset)
    with schema_engine.connect() as connection:
        assert connection.scalar(select(Restaurant.id).where(Restaurant.id == row.id)) is None


@pytest.mark.neon
def test_rerun_is_noop_and_coordinates_include_closed_restaurants(source, db):
    original = seed.load_dataset(source).restaurants[0]
    city = "T" + uuid4().hex
    rows = tuple(original.model_copy(update={"id": "T" + uuid4().hex[:30], "city": city,
                                           "lat": Decimal(lat), "is_open": is_open})
                 for lat, is_open in (("18.5", False), ("19.5", True)))
    assert seed._upsert(db, Restaurant, rows) == 2
    before = list(db.execute(select(Restaurant.updated_at).where(Restaurant.city == city)))
    assert seed._upsert(db, Restaurant, rows) == 0
    assert list(db.execute(select(Restaurant.updated_at).where(Restaurant.city == city))) == before
    with Session(bind=db, join_transaction_mode="create_savepoint") as session:
        coordinates = get_city_default_coordinates(session)
    assert coordinates[city] == (Decimal("19"), Decimal("73.5"))
    assert "unknown city" not in coordinates
