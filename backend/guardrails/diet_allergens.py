"""Pure dietary checks over catalogue values; no database or LLM calls."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from backend.schemas.profile import Diet


KNOWN_ALLERGENS = frozenset({"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"})
_ALIASES = {
    "peanuts": ("peanut",),
    "nuts": ("peanut", "tree_nut"),
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "wheat": ("gluten",),
    "soya": ("soy",),
    "prawn": ("shellfish",),
    "shrimp": ("shellfish",),
    "crab": ("shellfish",),
    "seafood": ("shellfish", "fish"),
}


@dataclass(frozen=True)
class Eligibility:
    status: Literal["eligible", "blocked", "unverified"]
    reason_code: Literal["ELIGIBLE", "DIET_VIOLATION", "ALLERGEN_VIOLATION", "UNKNOWN_ALLERGEN"]


def normalize_allergens(words: Iterable[str]) -> frozenset[str]:
    """Expand explicit aliases, retaining unknown allergens for cautious checks."""
    tags = set()
    for word in words:
        if not isinstance(word, str) or not word.strip():
            raise ValueError("Allergens must be nonblank strings.")
        normalized = " ".join(word.casefold().split())
        tags.update(_ALIASES.get(normalized, (normalized,)))
    return frozenset(tags)


def diet_allows(diet: Diet, veg_type: str, jain_friendly: bool) -> bool:
    if veg_type not in {"veg", "egg", "nonveg"}:
        raise ValueError("Unknown dish veg_type.")
    if diet == "jain":
        return jain_friendly is True
    if diet == "veg":
        return veg_type == "veg"
    if diet == "eggetarian":
        return veg_type in {"veg", "egg"}
    if diet == "nonveg":
        return True
    raise ValueError("Unknown diet.")


def check_allergens(
    name: str, dish_allergens: Iterable[str], user_allergens: Iterable[str],
) -> Eligibility:
    requested = normalize_allergens(user_allergens)
    declared = set(dish_allergens)
    normalized_name = " ".join(name.casefold().split())
    # A definite violation always wins over an unverified unknown allergen.
    if requested & declared or ("fish" in requested and "fish" in normalized_name):
        return Eligibility("blocked", "ALLERGEN_VIOLATION")
    unknown = requested - KNOWN_ALLERGENS - {"fish"}
    if any(allergen in normalized_name for allergen in unknown):
        return Eligibility("blocked", "ALLERGEN_VIOLATION")
    if unknown:
        return Eligibility("unverified", "UNKNOWN_ALLERGEN")
    return Eligibility("eligible", "ELIGIBLE")


def assess_dish(
    *, diet: Diet, name: str, veg_type: str, jain_friendly: bool,
    dish_allergens: Iterable[str], user_allergens: Iterable[str] = (),
) -> Eligibility:
    """Combine diet/allergy decisions; definite blocks take precedence."""
    if not diet_allows(diet, veg_type, jain_friendly):
        return Eligibility("blocked", "DIET_VIOLATION")
    return check_allergens(name, dish_allergens, user_allergens)
