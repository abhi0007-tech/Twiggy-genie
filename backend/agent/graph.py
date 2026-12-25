"""Genie's LangGraph agent: a model step and a tool step, looping until the model replies.

The model proposes; application code authorizes. The graph only has the model-safe
tools from GenieTools, so it can never place, cancel or clear anything. After a
ready cart change, application code (not the model) prepares a preview and raises
an approval request. An exact approval phrase never reaches the model: the
approval flow in backend/approval runs the stored action instead.
"""
from collections import Counter
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime
import json
import re
from typing import Annotated, Any, TypedDict
from uuid import UUID

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from starlette.concurrency import run_in_threadpool

from backend import database
from backend.agent.model import invoke_with_retry
from backend.agent.prompts import SYSTEM_PROMPT, context_message
from backend.agent.tools import GenieTools, call_mcp
from backend.approval import flow, store
from backend.approval.rules import is_exact_approval
from backend.config import Settings
from backend.guardrails import normalize_allergens
from backend.services import conversations
from backend.services.orders import OrderService
from backend.simulator.orders import utc_now


MAX_TOOL_ROUNDS = 8
HISTORY_MESSAGES = 20
RECENT_ORDERS = 3  # Orders named in the per-turn context (names only).
SUMMARY_CHARS = 200
CART_CHANGING_TOOLS = {"add_to_cart", "update_cart_item", "remove_from_cart", "replace_cart_item",
                       "tighten_limit", "add_chat_allergy"}


NO_ORDER_YET = "I haven't placed an order yet. Your cart is ready, and I'll only place it after you confirm."
ORDER_CLAIM = re.compile(
    r"\border (?:is |was |has been )?(?:placed|confirmed)\b|\bplaced (?:your|the|an|this) order\b",
    re.IGNORECASE)
ORDER_ID = re.compile(r"\border\s*(?:id|#|number|no\.?)\s*[:#]?\s*[a-z0-9][a-z0-9-]{2,}", re.IGNORECASE)
ORDER_READING_TOOLS = {"track_order", "list_orders"}


def guard_order_claim(text: str, *, order_placed: bool, read_orders: bool) -> str:
    """Replace a reply that claims an order was placed when none was placed this turn.

    Only an order_placed event is proof. An order ID only counts as a claim when this
    turn did not look up the user's orders (tracking replies quote real IDs).
    """
    if order_placed:
        return text
    if ORDER_CLAIM.search(text) or (not read_orders and ORDER_ID.search(text)):
        return NO_ORDER_YET
    return text


def allergies_to_offer(new_words: list[str], saved_words: list[str]) -> list[str]:
    """Chat allergies worth offering to save: those the saved profile does not already cover.

    Compared as normalised tags, so "peanuts" is covered by a saved "peanut" and
    "lactose" by "milk", while "nuts" (peanut and tree nut) is not covered by "peanut" alone.
    """
    saved = normalize_allergens(saved_words)
    return [word for word in new_words if not normalize_allergens([word]) <= saved]


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    rounds: int


@dataclass(frozen=True)
class ChatUser:
    """The authenticated user: the bearer token is the only identity Genie forwards."""
    user_id: UUID
    token: str


def text_of(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)


def summarize_result(message: ToolMessage) -> str:
    """A short, description-free summary of a tool result for events and storage."""
    try:
        body = json.loads(text_of(message))
    except ValueError:
        return text_of(message)[:SUMMARY_CHARS]
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return f"error {body['error'].get('code')}"
    data = body.get("data", body) if isinstance(body, dict) else body
    if isinstance(data, dict):
        if "items" in data and "total" in data:
            return f"{len(data['items'])} item(s), total {data['total']}"
        if "items" in data:
            return f"{len(data['items'])} result(s)"
        if "status" in data:
            return f"status {data['status']}"
        return ", ".join(sorted(data))[:SUMMARY_CHARS]
    return str(data)[:SUMMARY_CHARS]


def describe_search(args: dict) -> str:
    """A search's filters in plain words, e.g. 'Desserts under Rs 150'."""
    filters = args.get("filters") if isinstance(args.get("filters"), dict) else args
    parts = []
    if filters.get("text"):
        parts.append(f'"{filters["text"]}"')
    if filters.get("cuisine"):
        parts.append(f"{filters['cuisine']} cuisine")
    if filters.get("veg"):
        parts.append("veg")
    if filters.get("spice_min"):
        parts.append(f"spice {filters['spice_min']}+")
    if filters.get("spice_max") not in (None, 5):
        parts.append(f"spice up to {filters['spice_max']}")
    if filters.get("max_price") is not None:
        parts.append(f"under Rs {filters['max_price']}")
    if filters.get("max_delivery_minutes") is not None:
        parts.append(f"within {filters['max_delivery_minutes']} min")
    if filters.get("min_rating") is not None:
        parts.append(f"rated {filters['min_rating']}+")
    return ", ".join(parts) or "anything"


def search_items(message: ToolMessage) -> list[dict]:
    try:
        body = json.loads(text_of(message))
    except ValueError:
        return []
    data = body.get("data", body) if isinstance(body, dict) else None
    items = data.get("items") if isinstance(data, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def limit_reply(messages: list[BaseMessage], max_rounds: int) -> AIMessage:
    """Stop message: what was tried, what it found, and how the user can continue. Oldest message first."""
    args_by_id = {call["id"]: call.get("args") or {} for message in messages if isinstance(message, AIMessage)
                  for call in message.tool_calls or []}
    searches, found, other = [], [], Counter()
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        if message.name != "search_restaurants" or message.status == "error":
            other[message.name if message.status != "error" else f"{message.name} (failed)"] += 1
            continue
        items = search_items(message)
        label = describe_search(args_by_id.get(message.tool_call_id, {}))
        searches.append(f"{label} ({len(items) or 'no'} result{'' if len(items) == 1 else 's'})")
        if items:
            found = items
    lines = [f"I stopped after {max_rounds} tool steps without finishing your request."]
    if searches:
        lines.append("I searched for: " + "; ".join(dict.fromkeys(searches)) + ".")
    if other:
        lines.append("Other steps: " + ", ".join(f"{name} x{count}" for name, count in other.items()) + ".")
    if found:
        options = []
        for item in found[:2]:
            restaurant = (item.get("restaurant") or {}).get("name")
            options.append(f"{item.get('name')}" + (f" from {restaurant}" if restaurant else "")
                           + (f" (Rs {item['price']})" if item.get("price") is not None else ""))
        lines.append("The closest options I found: " + " or ".join(options) + ". Should I add one, or would you "
                     "like to change the request?")
    elif searches:
        lines.append("None of these searches found a matching dish. Which condition should I relax, for example "
                     "the dish, the cuisine or the price?")
    else:
        lines.append("Tell me how you'd like to continue.")
    return AIMessage(content=" ".join(lines))


def build_graph(model: BaseChatModel, genie: GenieTools, system_prompt: str, *,
                max_rounds: int = MAX_TOOL_ROUNDS):
    bound = model.bind_tools(genie.model_tools)

    async def call_model(state: AgentState):
        prompt = [SystemMessage(content=system_prompt), *state["messages"]]
        return {"messages": [await invoke_with_retry(lambda: bound.ainvoke(prompt))]}

    async def run_tools(state: AgentState):
        calls = state["messages"][-1].tool_calls
        return {"messages": [await genie.call(call) for call in calls], "rounds": state["rounds"] + 1}

    async def stop(state: AgentState):
        turn = []
        for message in reversed(state["messages"]):
            if isinstance(message, HumanMessage):
                break
            turn.append(message)
        return {"messages": [limit_reply(turn[::-1], max_rounds)]}

    def after_model(state: AgentState):
        return "tools" if getattr(state["messages"][-1], "tool_calls", None) else END

    def after_tools(state: AgentState):
        return "limit" if state["rounds"] >= max_rounds else "model"

    graph = StateGraph(AgentState)
    graph.add_node("model", call_model)
    graph.add_node("tools", run_tools)
    graph.add_node("limit", stop)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", after_model, {"tools": "tools", END: END})
    graph.add_conditional_edges("tools", after_tools, {"limit": "limit", "model": "model"})
    graph.add_edge("limit", END)
    return graph.compile()


def _history(rows) -> list[BaseMessage]:
    messages = []
    for row in rows:
        if row.role == "user":
            messages.append(HumanMessage(content=row.content))
        elif row.role == "assistant":
            messages.append(AIMessage(content=row.content))
    return messages


async def run_turn(user: ChatUser, conversation_id: UUID | None, message: str, *, settings: Settings,
                   model: BaseChatModel, connect: Callable[[str, UUID], Any],
                   max_rounds: int = MAX_TOOL_ROUNDS,
                   clock: Callable[[], datetime] = utc_now) -> AsyncIterator[dict]:
    """Run one user message and yield events.

    Events: {"type": "conversation"}, {"type": "tool_call", name, args},
    {"type": "tool_result", name, status, summary}, {"type": "text", content},
    {"type": "approval_request", ...} and finally {"type": "final", content}.
    `connect(token, conversation_id)` returns the user's GenieTools.
    A missing conversation_id starts a new chat: a new conversation with no chat
    allergies, and the cart's request limits reset.
    """
    def open_turn():
        with database.get_session_factory()() as session:
            if conversation_id is None:
                current = conversations.start_conversation(session, user.token, settings)
                conversations.reset_request_limits(session, user.token, settings)
            else:
                current = conversations.owned_conversation(session, user.token, settings, conversation_id).id
            history = _history(conversations.recent_messages(session, user.token, settings, current,
                                                             HISTORY_MESSAGES))
            allergies = list(conversations.owned_conversation(session, user.token, settings, current).chat_allergies)
            # Checked in code before the model sees the message: only an exact phrase, and
            # only while something is pending, is approval. Anything else goes to the model.
            approving = is_exact_approval(message) and store.read_pending(
                session, user.token, settings, current) is not None
            # Read only, for the model's context: names of this user's last 3 orders.
            recent = OrderService(session, user.token, settings).recent_order_names(RECENT_ORDERS)
            conversations.save_message(session, user.token, settings, current, "user", message)
            session.commit()
            return current, history, allergies, approving, recent

    current, history, allergies, approving, recent = await run_in_threadpool(open_turn)
    yield {"type": "conversation", "conversation_id": str(current)}

    if approving:
        reply, events = await flow.approve(user, current, settings=settings, connect=connect)
        for event in events:
            yield event
        await flow.save_exchange(user, current, settings, None, reply)
        yield {"type": "text", "content": reply}
        yield {"type": "final", "content": reply, "conversation_id": str(current)}
        return

    genie: GenieTools = await connect(user.token, current)
    ok, profile, _ = await call_mcp(genie._mcp["get_user_profile"], {})
    system_prompt = SYSTEM_PROMPT + "\n\n" + context_message(profile if ok else {}, allergies, now=clock(),
                                                               recent_orders=recent)
    graph = build_graph(model, genie, system_prompt, max_rounds=max_rounds)

    stored: list[tuple[str, str, str | None]] = []
    final = ""
    cart_changed = False
    preview = None
    asked = False  # The model asked for a protected action with ask_user_approval.
    read_orders = False
    new_allergies: list[str] = []
    async for update in graph.astream({"messages": [*history, HumanMessage(content=message)], "rounds": 0},
                                      stream_mode="updates"):
        for node, change in update.items():
            for item in (change or {}).get("messages", []):
                if isinstance(item, AIMessage) and item.tool_calls:
                    for call in item.tool_calls:
                        yield {"type": "tool_call", "name": call["name"], "args": call["args"]}
                        stored.append(("tool", json.dumps({"call": call["name"], "args": call["args"]},
                                                          default=str), call.get("id")))
                elif isinstance(item, ToolMessage):
                    summary = summarize_result(item)
                    yield {"type": "tool_result", "name": item.name, "status": item.status, "summary": summary}
                    stored.append(("tool", json.dumps({"result": item.name, "status": item.status,
                                                       "summary": summary}), item.tool_call_id))
                    if item.status != "error" and item.name in CART_CHANGING_TOOLS:
                        cart_changed, preview = True, None
                    if item.status != "error" and item.name == "preview_order":
                        preview = json.loads(text_of(item)).get("data")
                    if item.status != "error" and item.name in ORDER_READING_TOOLS:
                        read_orders = True
                    if item.status != "error" and item.name == "ask_user_approval":
                        asked = True
                    if item.status != "error" and item.name == "add_chat_allergy":
                        added = json.loads(text_of(item))["data"]["chat_allergies"]
                        new_allergies = [word for word in added if word not in allergies]
                elif isinstance(item, AIMessage):
                    # The model never places orders, so no order_placed event exists in this path.
                    final = guard_order_claim(text_of(item), order_placed=False, read_orders=read_orders)
                    yield {"type": "text", "content": final}

    # Application code, not the model: a ready cart gets a preview and an approval request.
    approval = None
    if asked:
        # The model's request is already stored (it replaced any older one); show it.
        pending = await flow.in_session(lambda session: store.read_pending(session, user.token, settings, current))
        approval = flow.approval_event(pending) if pending else None
    elif cart_changed or preview:
        preview = preview or await flow.ready_preview(genie)
        if preview:
            approval = await flow.request_order(user, current, settings, preview)
    if cart_changed and approval is None:
        # Any cart change voids the old pending approval.
        await flow.in_session(lambda session: store.clear_pending(session, user.token, settings, current))

    # Offer once, when an allergy is first said in this chat, to save it to the profile.
    offer = allergies_to_offer(new_allergies, profile.get("allergens") or [] if ok else [])
    if offer:
        final = (final + "\n\n" if final else "") + (
            f"Would you like me to save {', '.join(offer)} to your profile too, so future chats know? "
            "Just ask, and you'll confirm it.")

    def close_turn():
        with database.get_session_factory()() as session:
            for role, content, call_id in stored:
                conversations.save_message(session, user.token, settings, current, role, content, call_id)
            conversations.save_message(session, user.token, settings, current, "assistant", final or "")
            session.commit()

    await run_in_threadpool(close_turn)
    if offer:
        yield {"type": "offer", "action": "save_allergy_to_profile", "allergens": offer}
    if approval:
        yield approval
    yield {"type": "final", "content": final, "conversation_id": str(current)}
