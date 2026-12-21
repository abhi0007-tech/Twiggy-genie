"""Read-only checks over every imported dish; never print catalogue text."""

import pytest
from sqlalchemy import select

from backend.guardrails import assess_dish
from backend.models import Dish
from backend.tests.test_neon_constraints import schema_engine  # noqa: F401


pytestmark = pytest.mark.neon
PROFILES = ((), ("dairy",), ("egg",), ("gluten",), ("peanut",), ("shellfish",),
            ("soy",), ("tree_nut",), ("fish",), ("sesame",), ("nuts",), ("seafood",))


@pytest.fixture(scope="module")
def catalogue_dishes(schema_engine):
    with schema_engine.connect() as connection:
        rows = connection.execute(select(Dish.id, Dish.name, Dish.veg_type, Dish.jain_friendly, Dish.allergens)).all()
    assert len(rows) == 3000, "Expected the 3,000 imported organizer dishes; no data was changed."
    return rows


@pytest.mark.parametrize("diet", ("veg", "eggetarian", "nonveg", "jain"))
@pytest.mark.parametrize("allergies", PROFILES)
def test_rules_over_every_imported_dish(catalogue_dishes, diet, allergies):
    # Independent specification of expected exclusions, rather than using the
    # normalization/check helpers to construct their own expected result.
    required = {"nuts": {"peanut", "tree_nut"}, "seafood": {"shellfish", "fish"}}.get(
        allergies[0] if allergies else "", set(allergies),
    )
    for dish in catalogue_dishes:
        result = assess_dish(diet=diet, name=dish.name, veg_type=dish.veg_type,
                             jain_friendly=dish.jain_friendly, dish_allergens=dish.allergens,
                             user_allergens=allergies)
        diet_blocked = ((diet == "veg" and dish.veg_type != "veg")
                        or (diet == "eggetarian" and dish.veg_type == "nonveg")
                        or (diet == "jain" and not dish.jain_friendly))
        allergen_blocked = (bool(required.intersection(dish.allergens))
                            or ("fish" in required and "fish" in dish.name.casefold())
                            or ("sesame" in required and "sesame" in dish.name.casefold()))
        expected = (("blocked", "DIET_VIOLATION") if diet_blocked else
                    ("blocked", "ALLERGEN_VIOLATION") if allergen_blocked else
                    ("unverified", "UNKNOWN_ALLERGEN") if "sesame" in required else
                    ("eligible", "ELIGIBLE"))
        assert (result.status, result.reason_code) == expected, f"Unexpected decision for dish ID {dish.id}"
