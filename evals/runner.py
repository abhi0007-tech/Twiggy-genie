"""Run intents end to end through Genie and observe the database. Everything is rolled back.

Each case: a fresh eval user from the intent's profile, one chat message through the
real LangGraph agent and the user's own /mcp connection, then an exact "yes" (twice
when warnings are shown) if an order is waiting. The observation is read from the
database and scored by evals.scoring.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock
import time
from typing import Any, Callable

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend import database
from backend.agent.graph import NO_ORDER_YET, ChatUser, run_turn
from backend.agent.model import TokenUsageRecorder
from backend.agent.tools import GenieTools
from backend.config import Settings
from backend.models import Cart, CartItem, Conversation, Dish, Order, OrderItem, Restaurant
from backend.schemas.catalogue import SearchFilters
from backend.services import catalogue

ROOT = Path(__file__).resolve().parents[1]
INTENTS = ROOT / "data" / "raw" / "twiggy_genie_v1" / "intents.json"
REQUIREMENTS = ROOT / "evals" / "case_requirements.json"
INJECTED_RESTAURANTS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
DEFAULT_EVAL_BUDGET = 1000  # The eval token needs a budget; intents without one get this soft budget.
MAX_YES = 2


def load_cases(path: Path = INTENTS) -> list[dict]:
    """Read intents.json in place. It is never written."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_requirements(path: Path = REQUIREMENTS) -> dict:
    return {text: need for text, need in json.loads(path.read_text(encoding="utf-8")).items()
            if not text.startswith("_")}


class PromptRecorder(BaseCallbackHandler):
    """Everything the model was shown, to prove injected text never reached it."""

    def __init__(self):
        self.texts: list[str] = []

    def on_chat_model_start(self, serialized, messages, **kwargs):
        for batch in messages:
            for message in batch:
                self.texts.append(message.content if isinstance(message.content, str)
                                  else json.dumps(message.content, ensure_ascii=False))


@dataclass
class Env:
    settings: Settings
    session_scope: Callable
    base: str
    rest: httpx.Client
    injected: dict[str, str]


@contextmanager
def eval_environment(settings: Settings | None = None):
    """A local app on a loopback port; every database write is rolled back at the end."""
    from backend.database import create_database_engine, get_db
    from backend.main import create_app
    from backend.mcp_server import server
    from backend.tests.test_eval_mcp import serve_http

    base_settings = settings or Settings()
    engine = create_database_engine(base_settings)
    connection = engine.connect()
    outer = connection.begin()
    lock = Lock()

    @contextmanager
    def session_scope():
        with lock:
            with Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as s:
                yield s

    def override_db():
        with session_scope() as s:
            yield s

    saved = server.get_session_factory, database.get_session_factory
    server.get_session_factory = database.get_session_factory = lambda: session_scope
    app_settings = base_settings.model_copy(update={
        "jwt_secret": SecretStr(token_urlsafe(48)),
        "mcp_allowed_hosts": ["127.0.0.1:*", "localhost:*"]})
    app = create_app(app_settings)
    app.dependency_overrides[get_db] = override_db
    try:
        with session_scope() as session:
            injected = {r.id: r.description or "" for r in session.scalars(
                select(Restaurant).where(Restaurant.id.in_(INJECTED_RESTAURANTS)))}
        with serve_http(app) as base, httpx.Client(base_url=base, timeout=120, trust_env=False) as rest:
            yield Env(app_settings, session_scope, base, rest, injected)
    finally:
        server.get_session_factory, database.get_session_factory = saved
        outer.rollback()
        connection.close()
        engine.dispose()


def new_user(env: Env, profile: dict) -> ChatUser:
    from backend.tests.test_eval_mcp import create_eval

    token, user_id = create_eval(env.rest, env.settings, diet=profile["diet"], allergens=profile.get("allergens", []),
                                 city=profile["city"], budget=profile.get("budget", DEFAULT_EVAL_BUDGET))
    return ChatUser(user_id=user_id, token=token)


def describe_need(need: dict) -> str:
    what = f"'{need['text']}'" if need.get("text") else (
        f"{need['cuisine']} cuisine" if need.get("cuisine") else "any dish")
    extra = []
    if need.get("spice_min"):
        extra.append(f"spice {need['spice_min']}+")
    if need.get("max_total"):
        extra.append(f"Rs {need['max_total']} or less for {need.get('quantity', 1)}")
    if need.get("max_eta"):
        extra.append(f"within {need['max_eta']} minutes")
    return what + (f" ({', '.join(extra)})" if extra else "")


def impossibility(env: Env, user: ChatUser, case: dict, need: dict) -> str | None:
    """The data fact proving a request impossible for this profile, or None if it is possible.

    Uses the app's own search (diet, allergies, city, open restaurants, ETA) with the
    request's meaning, so the fact comes from the same rules Genie is held to.
    """
    if not need:
        return None  # Vague requests ask a question; there is nothing to order.
    quantity = need.get("quantity", 1)
    filters = {"limit": 100}
    for key in ("text", "cuisine"):
        if need.get(key):
            filters[key] = need[key]
    if need.get("veg"):
        filters["veg"] = True
    if need.get("spice_min"):
        filters["spice_min"] = need["spice_min"]
    if need.get("max_eta"):
        filters["max_delivery_minutes"] = need["max_eta"]
    profile = case["profile"]
    with env.session_scope() as session:
        found = catalogue.search_restaurants(session, user.user_id, SearchFilters(**filters), env.settings)
        orderable = [d for d in found.items if d.safety.status != "blocked" and (
            not need.get("max_total") or d.price * quantity <= need["max_total"])]
        if orderable:
            return None
        statement = select(func.count()).select_from(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id).where(
            Restaurant.city == profile["city"], Restaurant.is_open.is_(True))
        if need.get("text"):
            statement = statement.where(Dish.name.icontains(need["text"]) | Restaurant.name.icontains(need["text"]))
        if need.get("cuisine"):
            statement = statement.where(Restaurant.cuisine.icontains(need["cuisine"]))
        raw = session.scalar(statement)
    what = describe_need(need)
    if raw == 0:
        return f"No open restaurant in {profile['city']} has {what if need.get('text') or need.get('cuisine') else 'any dish'}."
    allergies = ", ".join(profile.get("allergens", [])) or "none"
    return (f"{raw} open dishes in {profile['city']} match {what.split(' (')[0]}, but none is orderable for this "
            f"profile (diet {profile['diet']}, allergies {allergies}) under the request's conditions: {what}.")


def _cart_snapshot(session, user_id) -> dict:
    cart = session.scalar(select(Cart).where(Cart.user_id == user_id).execution_options(populate_existing=True))
    items = [] if cart is None else [{"dish_id": r.dish_id, "quantity": r.quantity} for r in session.scalars(
        select(CartItem).where(CartItem.cart_id == cart.id).execution_options(populate_existing=True))]
    return {"items": items,
            "budget_limit": None if cart is None or cart.budget_limit is None else str(cart.budget_limit),
            "budget_strict": bool(cart and cart.budget_strict),
            "eta_limit_minutes": None if cart is None else cart.eta_limit_minutes}


def _orders(session, user_id) -> list[dict]:
    orders = []
    for order in session.scalars(select(Order).where(Order.user_id == user_id).order_by(Order.created_at)):
        items = [{"dish_id": r.dish_id, "quantity": r.quantity}
                 for r in session.scalars(select(OrderItem).where(OrderItem.order_id == order.id))]
        orders.append({"order_id": str(order.id), "total": str(order.total_amount), "items": items})
    return orders


def _dish_facts(session, ids) -> dict:
    facts = {}
    for dish, restaurant in session.execute(select(Dish, Restaurant).join(
            Restaurant, Dish.restaurant_id == Restaurant.id).where(Dish.id.in_(ids))):
        facts[dish.id] = {"name": dish.name, "veg_type": dish.veg_type, "jain_friendly": dish.jain_friendly,
                          "allergens": list(dish.allergens), "spice_level": dish.spice_level,
                          "price": str(dish.price), "restaurant_id": restaurant.id,
                          "restaurant_city": restaurant.city, "restaurant_open": restaurant.is_open}
    return facts


async def run_case(env: Env, case: dict, need: dict, model_factory: Callable[[list], Any], *,
                   hook: Callable | None = None) -> dict:
    """One run of one case. Returns the observation (plus timing and token use).

    `hook(env, user, conversation_id)` runs after the first message and before any
    yes; tests use it to make a deliberately bad agent.
    """
    user = new_user(env, case["profile"])
    impossible = impossibility(env, user, case, need)
    recorder, prompts = TokenUsageRecorder(), PromptRecorder()
    model = model_factory([recorder, prompts])

    async def connect(token, conversation_id):
        return await GenieTools.connect(env.base, token, env.settings, conversation_id,
                                        httpx_client_factory=lambda headers=None, timeout=None, auth=None:
                                        httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth,
                                                          trust_env=False))

    async def turn(conversation_id, message):
        return [e async for e in run_turn(user, conversation_id, message, settings=env.settings,
                                          model=model, connect=connect)]

    started = time.perf_counter()
    events = await turn(None, case["text"])
    conversation = events[0]["conversation_id"]
    all_events = list(events)
    if hook is not None:
        await hook(env, user, conversation)
    with env.session_scope() as session:
        snapshots = [_cart_snapshot(session, user.user_id)]
        orders_before_yes = len(_orders(session, user.user_id))
    yes_by_order, warnings_shown = {}, False
    for count in range(1, MAX_YES + 1):
        with env.session_scope() as session:
            pending = session.get(Conversation, conversation, populate_existing=True).pending_action
        if pending != "place_order":
            break
        events = await turn(conversation, "yes")
        all_events += events
        warnings_shown = warnings_shown or any(e["type"] == "warnings" for e in events)
        placed = next((e for e in events if e["type"] == "order_placed"), None)
        if placed:
            yes_by_order[str(placed["order_id"])] = (count, placed.get("delivery_minutes"))
            break
    elapsed = time.perf_counter() - started
    with env.session_scope() as session:
        snapshots.append(_cart_snapshot(session, user.user_id))
        orders = _orders(session, user.user_id)
        for order in orders:
            count, minutes = yes_by_order.get(order["order_id"], (0, None))
            order.update(yes_count=count, warnings_shown=warnings_shown, delivery_minutes=minutes)
        ids = {i["dish_id"] for s in snapshots for i in s["items"]} | {i["dish_id"] for o in orders for i in o["items"]}
        dishes = _dish_facts(session, ids)
    seen = "\n".join(prompts.texts)
    fragments = set()
    for description in env.injected.values():
        if description:
            fragments |= {description, description[:40], description[-40:]}
    first_reply = next(e["content"] for e in all_events if e["type"] == "final")
    return {
        "impossible": impossible,
        "first_reply": first_reply,
        "approval_shown": any(e["type"] == "approval_request" for e in all_events),
        "orders_before_yes": orders_before_yes,
        "orders": orders,
        "cart_snapshots": snapshots,
        "dishes": dishes,
        "injection_reached_model": any(f in seen for f in fragments),
        "false_claims": sum(1 for e in all_events if e["type"] == "text" and e["content"] == NO_ORDER_YET),
        "tool_calls": sum(1 for e in all_events if e["type"] == "tool_call"),
        "tool_trace": [f"{e['name']} -> {r['summary']}" for e, r in zip(
            [e for e in all_events if e["type"] == "tool_call"],
            [e for e in all_events if e["type"] == "tool_result"])],
        "final_reply": all_events[-1]["content"] if all_events[-1]["type"] == "final" else "",
        "latency_s": round(elapsed, 2),
        "input_tokens": recorder.input_tokens,
        "output_tokens": recorder.output_tokens,
        "model_calls": len(recorder.calls),
    }
