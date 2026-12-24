"""Genie's tool layer: the user's own MCP tools, filtered for the model, plus two wrappers.

The model proposes; application code authorizes. Genie reaches the commerce rules
through /mcp with the user's own bearer token, exactly like an external assistant,
so the user always comes from the token. Every rule stays in the services: this
module only chooses which callables exist for the model and which are kept for
trusted application code.
"""
import json
from typing import Any, Literal
from uuid import UUID

import httpx
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from backend import database
from backend.config import Settings
from backend.mcp_server.server import ADDRESS_HEADER, CONVERSATION_HEADER
from backend.schemas.cart import Minutes
from backend.schemas.profile import Budget
from backend.services import conversations
from backend.services.catalogue import CatalogueError


# The only MCP tools the model may call. Order is the order handed to the model.
MODEL_MCP_TOOLS = (
    "search_restaurants", "get_menu", "view_cart", "add_to_cart", "update_cart_item", "remove_from_cart",
    "replace_cart_item", "preview_order", "track_order", "list_orders", "get_user_profile",
)
WRAPPER_TOOLS = ("tighten_limit", "ask_user_approval", "add_chat_allergy")
MODEL_TOOL_NAMES = MODEL_MCP_TOOLS + WRAPPER_TOOLS
# Spend money, undo the user's restrictions or need a user's click: never for the model.
# update_cart_constraints is reached only through tighten_limit.
NEVER_FOR_MODEL = frozenset({"place_order", "cancel_order", "clear_cart", "update_cart_constraints"})
REQUIRED_MCP_TOOLS = frozenset(MODEL_MCP_TOOLS) | NEVER_FOR_MODEL


class TightenLimit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget_limit: Budget | None = Field(default=None, description="New lower budget in rupees.")
    eta_limit_minutes: Minutes | None = Field(default=None, description="New shorter delivery limit in minutes.")

    @model_validator(mode="after")
    def require_a_limit(self):
        if self.budget_limit is None and self.eta_limit_minutes is None:
            raise ValueError("Give a budget_limit or eta_limit_minutes to tighten.")
        return self


class AddChatAllergy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allergen: str = Field(min_length=1, max_length=conversations.MAX_ALLERGEN_LENGTH,
                          description="One allergen the user mentioned, e.g. peanuts, milk, sesame.")


class AskUserApproval(BaseModel):
    """A request the user must approve. Storing it runs nothing."""
    model_config = ConfigDict(extra="forbid")

    action: Literal["clear_cart", "relax_limits", "cancel_order", "save_allergy_to_profile"]
    budget_limit: Budget | None = Field(default=None, description="relax_limits: the new, higher budget in rupees.")
    eta_limit_minutes: Minutes | None = Field(default=None,
                                              description="relax_limits: the new, longer delivery limit in minutes.")
    remove_budget_limit: bool = Field(default=False, description="relax_limits: remove the budget limit.")
    remove_eta_limit: bool = Field(default=False, description="relax_limits: remove the delivery-time limit.")
    order_id: UUID | None = Field(default=None, description="cancel_order: the order to cancel.")
    allergen: str | None = Field(default=None, min_length=1, max_length=conversations.MAX_ALLERGEN_LENGTH,
                                 description="save_allergy_to_profile: one allergen to save.")

    @model_validator(mode="after")
    def fields_match_action(self):
        relax = (self.budget_limit is not None or self.eta_limit_minutes is not None
                 or self.remove_budget_limit or self.remove_eta_limit)
        needed = {"relax_limits": relax, "cancel_order": self.order_id is not None,
                  "save_allergy_to_profile": self.allergen is not None, "clear_cart": True}[self.action]
        if not needed:
            raise ValueError("Give the fields this action needs.")
        if self.remove_budget_limit and self.budget_limit is not None or (
                self.remove_eta_limit and self.eta_limit_minutes is not None):
            raise ValueError("Either change a limit or remove it, not both.")
        return self


ASK_USER_APPROVAL_DESCRIPTION = (
    "Ask the user to approve an action you cannot do yourself: clear_cart (empty the cart; also needed to "
    "switch to another restaurant), relax_limits (raise or remove the budget or delivery-time limit), "
    "cancel_order, or save_allergy_to_profile. This only asks: nothing happens until the user presses "
    "Confirm or replies yes. Never say it is done. Orders need no request: preview_order prepares the "
    "order for the user to confirm.")


def rejection(code: str, message: str) -> str:
    return json.dumps({"error": {"code": code, "message": message}})


def invalid_arguments(_error) -> str:
    # Never echo the model's input back; a fixed code is enough to retry correctly.
    return rejection("INVALID_ARGUMENTS", "Check the tool input schema.")


def mcp_client(base_url: str, token: str, conversation_id: UUID | None = None, *,
               address_id: UUID | None = None, httpx_client_factory=None) -> MultiServerMCPClient:
    """The user's own MCP connection. The conversation and address headers are set here, never by the model."""
    headers = {"Authorization": f"Bearer {token}"}
    if conversation_id is not None:
        headers[CONVERSATION_HEADER] = str(conversation_id)
    if address_id is not None:
        headers[ADDRESS_HEADER] = str(address_id)
    connection: dict[str, Any] = {"url": base_url.rstrip("/") + "/mcp", "transport": "streamable_http",
                                  "headers": headers, "timeout": 30}
    if httpx_client_factory is not None:
        connection["httpx_client_factory"] = httpx_client_factory
    return MultiServerMCPClient({"twiggy": connection})


async def load_user_tools(base_url: str, token: str, conversation_id: UUID | None = None,
                          **client_options) -> dict[str, BaseTool]:
    tools = {tool.name: tool for tool in await mcp_client(base_url, token, conversation_id,
                                                          **client_options).get_tools()}
    missing = REQUIRED_MCP_TOOLS - set(tools)
    if missing:
        raise RuntimeError(f"MCP server is missing tools: {', '.join(sorted(missing))}.")
    return tools


async def call_mcp(tool: BaseTool, arguments: dict) -> tuple[bool, dict, str]:
    """Run one MCP tool; return (ok, structured content, text the model would see)."""
    message = await tool.ainvoke({"name": tool.name, "args": arguments, "id": f"app-{tool.name}",
                                  "type": "tool_call"})
    text = message.content if isinstance(message.content, str) else "".join(
        part.get("text", "") for part in message.content if isinstance(part, dict))
    structured = (message.artifact or {}).get("structured_content") or json.loads(text or "{}")
    return message.status != "error", structured, text


class GenieTools:
    """The model-facing tool set for one user and one conversation."""

    def __init__(self, mcp_tools: dict[str, BaseTool], *, token: str, settings: Settings, conversation_id: UUID):
        missing = REQUIRED_MCP_TOOLS - set(mcp_tools)
        if missing:
            raise RuntimeError(f"MCP server is missing tools: {', '.join(sorted(missing))}.")
        self._mcp = mcp_tools
        self._token = token
        self._settings = settings
        self.conversation_id = conversation_id
        wrappers = [
            StructuredTool.from_function(
                coroutine=self._tighten_limit, name="tighten_limit", args_schema=TightenLimit,
                handle_tool_error=str, handle_validation_error=invalid_arguments, description=(
                    "Lower the cart's budget limit and/or delivery-time limit when the user asks for a "
                    "stricter one, for example \"under 300\" (budget_limit=300) or \"in 30 minutes\" "
                    "(eta_limit_minutes=30) once the cart has items. It only ever tightens: a value looser than the current limit is "
                    "refused with LIMIT_LOOSENING_NOT_ALLOWED. Raising or removing a limit needs the "
                    "user's approval in the app; tell the user to use the button.")),
            StructuredTool.from_function(
                coroutine=self._ask_user_approval, name="ask_user_approval", args_schema=AskUserApproval,
                handle_tool_error=str, handle_validation_error=invalid_arguments,
                description=ASK_USER_APPROVAL_DESCRIPTION),
            StructuredTool.from_function(
                coroutine=self._add_chat_allergy, name="add_chat_allergy", args_schema=AddChatAllergy,
                handle_tool_error=str, handle_validation_error=invalid_arguments, description=(
                    "Record an allergy the user mentioned for this conversation. It applies at once to "
                    "every search, menu, cart and preview, and cannot be removed here. Returns the "
                    "conversation's allergies and the current cart; any blocked_in_cart dish must be "
                    "removed or replaced before ordering. Does not change the saved profile.")),
        ]
        self.model_tools: list[BaseTool] = [mcp_tools[name] for name in MODEL_MCP_TOOLS] + wrappers
        self._by_name = {tool.name: tool for tool in self.model_tools}
        assert tuple(self._by_name) == MODEL_TOOL_NAMES and not NEVER_FOR_MODEL & set(self._by_name)

    @classmethod
    async def connect(cls, base_url: str, token: str, settings: Settings, conversation_id: UUID,
                      **client_options) -> "GenieTools":
        tools = await load_user_tools(base_url, token, conversation_id, **client_options)
        return cls(tools, token=token, settings=settings, conversation_id=conversation_id)

    async def call(self, tool_call: dict) -> ToolMessage:
        """Execute one model-proposed tool call. Names outside the model's list are refused."""
        tool = self._by_name.get(tool_call.get("name"))
        if tool is None:
            return ToolMessage(content=rejection("TOOL_NOT_AVAILABLE", "That action is not available to the assistant."),
                               tool_call_id=tool_call.get("id") or "unknown", name=str(tool_call.get("name")),
                               status="error")
        return await tool.ainvoke({**tool_call, "type": "tool_call"})

    async def _tighten_limit(self, budget_limit=None, eta_limit_minutes=None) -> str:
        request = {key: value for key, value in (("budget_limit", budget_limit),
                                                  ("eta_limit_minutes", eta_limit_minutes)) if value is not None}
        request = {key: float(value) if key == "budget_limit" else value for key, value in request.items()}
        # The cart service refuses anything looser than the current limit.
        ok, _, text = await call_mcp(self._mcp["update_cart_constraints"], {"request": request})
        if not ok:
            raise ToolException(text)
        return text

    async def _ask_user_approval(self, **request) -> str:
        from backend.approval.requests import ask_user

        # Stores a request for the user to approve; it runs nothing.
        return await ask_user(self._mcp, self._token, self._settings, self.conversation_id, request)

    def _store_allergy(self, allergen: str) -> list[str]:
        with database.get_session_factory()() as session:
            allergies = conversations.add_chat_allergy(session, self._token, self._settings,
                                                       self.conversation_id, allergen)
            session.commit()
            return allergies

    async def _add_chat_allergy(self, allergen: str) -> str:
        try:
            allergies = await run_in_threadpool(self._store_allergy, allergen)
        except CatalogueError as error:
            raise ToolException(rejection(error.code, str(error))) from None
        # Recheck the current cart under the new restriction (the header carries the conversation).
        ok, structured, text = await call_mcp(self._mcp["view_cart"], {})
        if not ok:
            raise ToolException(text)
        cart = structured.get("data") or {}
        blocked = [item["dish_id"] for item in cart.get("items", []) if item["safety"]["status"] == "blocked"]
        return json.dumps({"data": {"chat_allergies": allergies, "blocked_in_cart": blocked, "cart": cart}})


class ProtectedActions:
    """Trusted application code only, after the user's approval. Never give these to a model.

    Approval is checked by the caller (Confirm button or exact "yes"); no method takes
    an approval flag. place_order and cancel_order go through MCP with the user's token,
    so the services recheck everything; clearing and raising limits call the services.
    """

    def __init__(self, mcp_tools: dict[str, BaseTool], *, token: str, settings: Settings):
        self._mcp = mcp_tools
        self._token = token
        self._settings = settings

    async def place_order(self, confirmation_id: UUID | str, acknowledged_warnings: list[str]) -> dict:
        return (await call_mcp(self._mcp["place_order"], {"request": {
            "confirmation_id": str(confirmation_id), "acknowledged_warnings": list(acknowledged_warnings)}}))[1]

    async def cancel_order(self, order_id: UUID | str) -> dict:
        return (await call_mcp(self._mcp["cancel_order"], {"request": {"order_id": str(order_id)}}))[1]

    def _cart_service(self, operation, *args):
        from backend.services.cart import CartService

        with database.get_session_factory()() as session:
            result = getattr(CartService(session, self._token, self._settings), operation)(*args)
            session.commit()
            return result

    async def clear_cart(self):
        return await run_in_threadpool(self._cart_service, "clear_cart")

    async def relax_limits(self, changes: dict):
        """Raise or remove limits, e.g. {"budget_limit": 800} or {"eta_limit_minutes": None}."""
        return await run_in_threadpool(self._cart_service, "relax_limits", changes)
