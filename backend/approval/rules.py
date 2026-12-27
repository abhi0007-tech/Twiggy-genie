"""Pure approval rules: what counts as an exact approval, and plain words for codes."""
from decimal import Decimal


APPROVAL_PHRASES = frozenset({"yes", "confirm", "haan", "yes please", "confirm order"})
PROTECTED_ACTIONS = ("place_order", "clear_cart", "relax_limits", "cancel_order", "save_allergy_to_profile")


def is_exact_approval(message: str) -> bool:
    """True only for the whole message being one approval phrase.

    Spaces at the ends, letter case and one trailing "." or "!" are ignored;
    anything else ("yes but make it two", "yes, add a drink") is not approval.
    """
    text = " ".join(message.split()).casefold()
    if text[-1:] in {".", "!"}:
        text = text[:-1].rstrip()
    return text in APPROVAL_PHRASES


def warning_lines(payload: dict) -> list[str]:
    lines = []
    for code in payload.get("warning_codes", []):
        if code == "OVER_DEFAULT_BUDGET":
            budget = payload.get("default_budget")
            lines.append(f"The total, Rs {payload.get('total')}, is over your saved default budget"
                         + (f" of Rs {budget}." if budget is not None else "."))
        elif code == "HIGH_VALUE":
            lines.append(f"This is a high-value order: Rs {payload.get('total')}, above Rs 2,000.")
        elif code == "ALLERGEN_UNVERIFIED":
            names = ", ".join(payload.get("unverified_dishes", [])) or "some dishes"
            lines.append(f"Allergens could not be verified for: {names}. They are not confirmed safe for you.")
        else:
            lines.append(f"Warning {code}.")
    return lines


ERROR_WORDS = {
    "CART_CHANGED": "your cart changed after the preview",
    "CONFIRMATION_EXPIRED": "the preview expired (previews last 5 minutes)",
    "CONFIRMATION_USED": "that preview was already used",
    "CONFIRMATION_NOT_FOUND": "the preview could not be found",
    "WARNINGS_NOT_ACKNOWLEDGED": "the warnings were not acknowledged",
    "BUDGET_EXCEEDED": "the total is over your budget limit",
    "ETA_EXCEEDED": "delivery would take longer than your time limit",
    "RESTAURANT_CLOSED": "the restaurant is closed now",
    "CITY_MISMATCH": "the restaurant is not in your city",
    "ALLERGEN_VIOLATION": "a dish contains one of your allergens",
    "DIET_VIOLATION": "a dish does not fit your diet",
    "DISH_NOT_FOUND": "a dish is no longer available",
    "RESTAURANT_MISMATCH": "the dishes are from different restaurants",
    "EMPTY_CART": "your cart is empty",
    "ORDER_NOT_FOUND": "that order could not be found",
    "ORDER_NOT_CANCELLABLE": "the order can no longer be cancelled (only until it is out for delivery)",
    "PROFILE_REQUIRED": "your profile is not set up",
    "INVALID_LIMIT_CHANGE": "the new limit would not raise or remove the current one",
}


def error_words(code: str | None) -> str:
    return ERROR_WORDS.get(code or "", "it was refused") + (f" ({code})" if code else "")


def describe(action: str, payload: dict) -> str:
    """What will happen, shown to the user before they approve."""
    if action == "place_order":
        items = ", ".join(f"{i['name']} x{i['quantity']}" for i in payload.get("items", []))
        return f"Place the order: {items}, total Rs {payload.get('total')}."
    if action == "clear_cart":
        return "Empty your cart and remove its request limits."
    if action == "relax_limits":
        parts = []
        for field, label in (("budget_limit", "budget limit"), ("eta_limit_minutes", "delivery-time limit")):
            if field in payload["changes"]:
                value = payload["changes"][field]
                unit = "Rs " if field == "budget_limit" else ""
                tail = " minutes" if field == "eta_limit_minutes" and value is not None else ""
                parts.append(f"remove the {label}" if value is None else f"raise the {label} to {unit}{value}{tail}")
        text = " and ".join(parts) or "change limits"
        return text[0].upper() + text[1:] + "."
    if action == "cancel_order":
        return f"Cancel order {payload['order_id']}."
    if action == "save_allergy_to_profile":
        return f"Save '{payload['allergen']}' to your profile allergies, for every future chat."
    return action


def money(value) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.01")))
