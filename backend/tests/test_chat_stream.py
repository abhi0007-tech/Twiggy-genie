"""POST /api/chat/stream and the optional address_id, with scripted fake models only.

Real HTTP against the app (chat_env): fresh eval users, the user's own /mcp connection,
everything rolled back. No real model call is made.
"""
import asyncio
import json
import time
from uuid import uuid4

import pytest

from backend.agent.graph import NO_ORDER_YET, text_of
from backend.tests.test_agent_graph import (  # noqa: F401
    RecordingModel, chat_env, eligible_dishes, reply, scripted, stored,
)
from backend.tests.test_agent_tools import say
from backend.tests.test_eval_mcp import bearer, eval_app  # noqa: F401


class SlowModel(RecordingModel):
    """Waits before each scripted reply, like a model that is still thinking."""

    delay: float = 0.4

    async def _agenerate(self, messages, *args, **kwargs):
        await asyncio.sleep(self.delay)
        return self._generate(messages, *args, **kwargs)


class FailingModel(RecordingModel):
    error: Exception

    async def _agenerate(self, messages, *args, **kwargs):
        raise self.error


class ProviderError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def read_stream(rest, token, body):
    """POST /api/chat/stream; returns (response, [(event, data)], raw text). Comments kept as ('comment', text)."""
    with rest.stream("POST", "/api/chat/stream", headers=bearer(token), json=body) as response:
        raw = "".join(response.iter_text())
    events = []
    for block in raw.split("\n\n"):
        if not block:
            continue
        if block.startswith(":"):
            events.append(("comment", block[1:].strip()))
            continue
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((lines["event"], json.loads(lines["data"])))
    return response, events, raw


def without_ids(events):
    """Drop values that differ between two identical turns (ids and times)."""
    def clean(event):
        return {key: value for key, value in event.items() if key not in {"conversation_id", "expires_at"}}
    return [clean(event) for event in events]


def search_turn():
    return scripted(say(("search_restaurants", {"filters": {"text": "Fruit Custard", "limit": 3}})),
                    reply("Here are three custards."))


@pytest.fixture
def stream_env(chat_env):
    app, settings, session_scope, rest, new_user, turn = chat_env
    models = []

    def use(*factories):
        """Each request takes the next model factory; the last one repeats."""
        queue = list(factories)

        def factory(callbacks=None):
            model = (queue.pop(0) if len(queue) > 1 else queue[0])()
            models.append(model)
            return model
        app.state.chat_model_factory = factory

    try:
        yield app, settings, session_scope, rest, new_user, use, models
    finally:
        if hasattr(app.state, "chat_model_factory"):
            del app.state.chat_model_factory


@pytest.mark.neon
def test_stream_sends_events_in_order_then_done_with_sse_headers(stream_env):
    _, _, session_scope, rest, new_user, use, _ = stream_env
    token, _ = new_user()
    use(search_turn)
    response, events, raw = read_stream(rest, token, {"message": "show me custards"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache" and response.headers["x-accel-buffering"] == "no"
    kinds = [kind for kind, _ in events if kind != "comment"]
    assert kinds == ["conversation", "tool_call", "tool_result", "text", "final", "done"]
    data = dict((kind, value) for kind, value in events)
    assert all(value["type"] == kind for kind, value in events if kind not in {"comment", "done"})
    assert data["tool_result"]["summary"] == "3 result(s)"
    assert data["done"]["conversation_id"] == data["conversation"]["conversation_id"]
    # The same usage fields as /api/chat (the fake model records no tokens).
    assert set(data["done"]["usage"]) == {"input_tokens", "output_tokens", "model_calls"}
    assert "description" not in raw.casefold()
    assert len(stored(session_scope, data["done"]["conversation_id"])) == 4  # user, tool call, tool result, assistant


@pytest.mark.neon
def test_stream_events_match_the_json_route_for_the_same_turn_and_carry_no_confirmation_id(stream_env):
    _, _, session_scope, rest, new_user, use, _ = stream_env
    dish = eligible_dishes(session_scope)[0]
    add = lambda: scripted(say(("add_to_cart", {"request": {"dish_id": dish, "quantity": 1}})),  # noqa: E731
                           reply("Added. Shall I place the order?"))
    json_user, _ = new_user()
    stream_user, _ = new_user()
    use(add, add)
    plain = rest.post("/api/chat", headers=bearer(json_user), json={"message": "add one"})
    assert plain.status_code == 200, plain.text
    _, events, raw = read_stream(rest, stream_user, {"message": "add one"})
    streamed = [value for kind, value in events if kind not in {"comment", "done"}]
    assert without_ids(streamed) == without_ids(plain.json()["events"])
    approval = next(value for kind, value in events if kind == "approval_request")
    assert approval["action"] == "place_order" and approval["items"]
    assert "confirmation_id" not in raw and "confirmation_id" not in plain.text


@pytest.mark.neon
def test_a_false_order_claim_is_replaced_before_it_is_sent(stream_env):
    _, _, _, rest, new_user, use, _ = stream_env
    token, _ = new_user()
    use(lambda: scripted(reply("Great news, your order is placed!")))
    _, events, raw = read_stream(rest, token, {"message": "order it"})
    texts = [value["content"] for kind, value in events if kind == "text"]
    assert texts == [NO_ORDER_YET]
    assert "order_placed" not in [kind for kind, _ in events]
    assert "your order is placed" not in raw.casefold()


@pytest.mark.neon
@pytest.mark.parametrize(("error", "code"), [
    (ProviderError(401, "401 UNAUTHENTICATED. API key not valid: AIzaFAKE-not-a-real-key"), "LLM_AUTH_FAILED"),
    (RuntimeError("boom: internal detail"), "INTERNAL_ERROR"),
])
def test_an_error_mid_turn_is_one_error_event_and_then_the_stream_ends(stream_env, error, code):
    _, _, session_scope, rest, new_user, use, _ = stream_env
    token, _ = new_user()
    use(lambda: FailingModel(messages=iter([]), error=error))
    response, events, raw = read_stream(rest, token, {"message": "hi"})
    assert response.status_code == 200
    assert [kind for kind, _ in events if kind != "comment"] == ["conversation", "error"]
    assert events[-1][1]["code"] == code and set(events[-1][1]) == {"code", "message"}
    assert "AIza" not in raw and "internal detail" not in raw and "Traceback" not in raw
    # As on /api/chat, a failed turn keeps only the user's message.
    assert stored(session_scope, events[0][1]["conversation_id"]) == [("user", "hi")]


@pytest.mark.neon
def test_heartbeat_comments_are_sent_while_the_model_works(stream_env, monkeypatch):
    _, settings, _, rest, new_user, use, _ = stream_env
    monkeypatch.setattr(settings, "chat_stream_heartbeat_seconds", 0.05)
    token, _ = new_user()
    use(lambda: SlowModel(messages=iter([reply("Hello!")]), delay=0.5))
    _, events, _ = read_stream(rest, token, {"message": "hi"})
    kinds = [kind for kind, _ in events]
    assert kinds[0] == "conversation" and kinds[-2:] == ["final", "done"]
    first_text = kinds.index("text")
    assert kinds[1:first_text].count("comment") >= 3 and all(k == "comment" for k in kinds[1:first_text])
    assert {value for kind, value in events if kind == "comment"} == {"heartbeat"}


@pytest.mark.neon
def test_pre_stream_errors_are_plain_http_errors(stream_env):
    _, _, _, rest, new_user, use, _ = stream_env
    token, _ = new_user()
    other, _ = new_user()
    use(search_turn)
    first = rest.post("/api/chat", headers=bearer(token), json={"message": "hi"}).json()["conversation_id"]
    assert rest.post("/api/chat/stream", json={"message": "hi"}).status_code == 401
    for body in ({"message": ""}, {"message": "hi", "user_id": str(uuid4())}, {"message": "x" * 2001}):
        response = rest.post("/api/chat/stream", headers=bearer(token), json=body)
        assert response.status_code == 422 and response.headers["content-type"].startswith("application/json")
    for conversation in (first, str(uuid4())):
        response = rest.post("/api/chat/stream", headers=bearer(other),
                             json={"message": "hi", "conversation_id": conversation})
        assert response.status_code == 404 and response.headers["content-type"].startswith("application/json")
        assert response.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"


@pytest.mark.neon
@pytest.mark.parametrize("route", ["/api/chat", "/api/chat/stream"])
def test_another_users_or_an_unknown_address_is_404_on_both_routes(stream_env, route):
    _, _, _, rest, new_user, use, models = stream_env
    token, _ = new_user()
    other, _ = new_user()
    foreign = rest.get("/api/addresses", headers=bearer(other)).json()[0]["id"]
    use(search_turn, search_turn)
    for address in (foreign, str(uuid4())):
        response = rest.post(route, headers=bearer(token), json={"message": "hi", "address_id": address})
        assert response.status_code == 404 and response.json()["detail"]["code"] == "ADDRESS_NOT_FOUND"
    assert models == []  # rejected before any model was built


@pytest.mark.neon
@pytest.mark.parametrize("route", ["/api/chat", "/api/chat/stream"])
def test_address_id_is_the_delivery_address_for_the_turn(stream_env, route):
    _, _, _, rest, new_user, use, models = stream_env
    token, _ = new_user()  # Saved address: Bengaluru.
    mumbai = rest.post("/api/addresses", headers=bearer(token), json={"label": "Work", "city": "Mumbai"})
    assert mumbai.status_code in (200, 201), mumbai.text
    use(lambda: scripted(say(("search_restaurants", {"filters": {"limit": 1}})), reply("Here.")),
        lambda: scripted(say(("search_restaurants", {"filters": {"limit": 1}})), reply("Here.")))
    # Both addresses are passed explicitly: inside the test's one transaction they share a
    # created_at, so "earliest" would be decided by UUID order.
    home = next(a["id"] for a in rest.get("/api/addresses", headers=bearer(token)).json() if a["city"] == "Bengaluru")
    for address, city in ((mumbai.json()["id"], "Mumbai"), (home, "Bengaluru")):
        body = {"message": "hi", "address_id": address}
        if route == "/api/chat":
            assert rest.post(route, headers=bearer(token), json=body).status_code == 200
        else:
            read_stream(rest, token, body)
        tool_message = models[-1].prompts[1][-1]
        assert json.loads(text_of(tool_message))["data"]["city"] == city


@pytest.mark.neon
def test_address_id_reaches_the_cart_and_the_order_preview(stream_env):
    from sqlalchemy import select

    from backend.models import Conversation, Dish, OrderConfirmation, Restaurant
    _, _, session_scope, rest, new_user, use, _ = stream_env
    token, _ = new_user()  # Saved address: Bengaluru.
    mumbai = rest.post("/api/addresses", headers=bearer(token), json={"label": "Work", "city": "Mumbai"}).json()["id"]
    home = next(a["id"] for a in rest.get("/api/addresses", headers=bearer(token)).json() if a["city"] == "Bengaluru")
    with session_scope() as session:
        dish = session.scalar(select(Dish.id).join(Restaurant, Restaurant.id == Dish.restaurant_id).where(
            Restaurant.city == "Mumbai", Restaurant.is_open, Dish.veg_type == "veg", Dish.allergens == [],
            Dish.price < 400).order_by(Dish.id).limit(1))
    add = lambda: scripted(say(("add_to_cart", {"request": {"dish_id": dish, "quantity": 1}})),  # noqa: E731
                           reply("Added."))
    use(add, add)
    # The Bengaluru address: a Mumbai dish is refused by the cart service's city check.
    _, events, _ = read_stream(rest, token, {"message": "add it", "address_id": home})
    result = next(value for kind, value in events if kind == "tool_result")
    assert result["status"] == "error" and "approval_request" not in [kind for kind, _ in events]
    # The Mumbai address: the same dish is added and previewed for delivery to Mumbai.
    _, events, _ = read_stream(rest, token, {"message": "add it", "address_id": mumbai})
    result = next(value for kind, value in events if kind == "tool_result")
    assert result["status"] == "success" and "approval_request" in [kind for kind, _ in events]
    conversation = events[0][1]["conversation_id"]
    with session_scope() as session:
        payload = session.get(Conversation, conversation, populate_existing=True).pending_payload
        confirmation = session.get(OrderConfirmation, payload["confirmation_id"])
        assert str(confirmation.address_id) == mumbai


@pytest.mark.neon
def test_a_client_disconnect_mid_turn_still_finishes_and_saves_the_whole_turn(stream_env):
    _, _, session_scope, rest, new_user, use, _ = stream_env
    token, _ = new_user()
    use(lambda: SlowModel(messages=iter([say(("search_restaurants", {"filters": {"text": "Fruit Custard",
                                                                                   "limit": 3}})),
                                         reply("Here are three custards.")]), delay=0.5))
    with rest.stream("POST", "/api/chat/stream", headers=bearer(token), json={"message": "show me custards"}) as response:
        first = next(response.iter_text())
    # The client is gone before the model has answered.
    conversation = json.loads(first.split("data: ", 1)[1].split("\n", 1)[0])["conversation_id"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and len(stored(session_scope, conversation)) < 4:
        time.sleep(0.2)
    rows = stored(session_scope, conversation)
    assert [role for role, _ in rows] == ["user", "tool", "tool", "assistant"]
    assert rows[-1] == ("assistant", "Here are three custards.")


@pytest.mark.neon
def test_the_mcp_path_rejects_another_users_or_a_malformed_address_header(stream_env):
    """An external MCP client can send any header: the services check ownership, not the chat route."""
    import httpx
    from langchain_mcp_adapters.client import MultiServerMCPClient

    from backend.agent.tools import call_mcp, load_user_tools
    from backend.mcp_server.server import ADDRESS_HEADER
    _, _, session_scope, rest, new_user, _, _ = stream_env
    token, user_id = new_user()
    other, _ = new_user()
    foreign = rest.get("/api/addresses", headers=bearer(other)).json()[0]["id"]
    dish = eligible_dishes(session_scope)[0]
    # One item, added with the user's own address, so preview_order gets past EMPTY_CART to the address check.
    assert rest.post("/api/cart/items", headers=bearer(token), json={"dish_id": dish, "quantity": 1}).status_code == 200
    base = str(rest.base_url).rstrip("/")

    def http_client(headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth, trust_env=False)

    calls = (("search_restaurants", {"filters": {"limit": 1}}), ("get_menu", {"request": {"restaurant_id": "R007"}}),
             ("view_cart", {}), ("add_to_cart", {"request": {"dish_id": dish, "quantity": 1}}),
             ("preview_order", {"request": {}}))

    async def scenario():
        owned = await load_user_tools(base, token, None, address_id=foreign, httpx_client_factory=http_client)
        malformed = {tool.name: tool for tool in await MultiServerMCPClient({"twiggy": {
            "url": base + "/mcp", "transport": "streamable_http", "timeout": 30, "httpx_client_factory": http_client,
            "headers": {"Authorization": f"Bearer {token}", ADDRESS_HEADER: "not-a-uuid"}}}).get_tools()}
        for tools in (owned, malformed):
            for name, arguments in calls:
                ok, result, _ = await call_mcp(tools[name], arguments)
                assert not ok and result["error"]["code"] == "ADDRESS_NOT_FOUND", (name, result)

    asyncio.run(scenario())
    from sqlalchemy import select

    from backend.models import Cart, CartItem
    with session_scope() as session:  # The rejected add changed nothing: still the one item, quantity 1.
        assert session.scalars(select(CartItem.quantity).join(Cart, Cart.id == CartItem.cart_id)
                               .where(Cart.user_id == user_id)).all() == [1]
