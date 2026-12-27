from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from backend.api.profile import get_profile
from backend.auth import AuthenticationConfigurationError, resolve_current_user, signing_key
from backend.config import Settings
from backend.database import get_session_factory
from backend.mcp_server.schemas import MenuRequest, ToolRejection, ToolResponse
from backend.schemas.cart import (
    AddCartItem, CartRead, RemoveCartItem, ReplaceCartItem, UpdateCartConstraints, UpdateCartItem,
)
from backend.schemas.catalogue import MenuResponse, SearchFilters, SearchResponse
from backend.schemas.checkout import OrderPlaced, OrderPreview, PlaceOrderRequest, PreviewOrderRequest
from backend.schemas.orders import OrderRead, OrderRequest, OrdersRead
from backend.schemas.profile import ProfileRead
from backend.services import catalogue, checkout
from backend.services.cart import CartService
from backend.services.orders import OrderService


# Trusted application clients (the Genie agent) name the active conversation here,
# never in tool arguments the model fills. Services check that the token's user owns
# it and add its chat allergies; it can only add restrictions. Absent = no conversation.
CONVERSATION_HEADER = "x-twiggy-conversation"
# The delivery address the user picked for this chat turn. Set by Genie's application
# code, never by the model; the services still check that the user owns it.
ADDRESS_HEADER = "x-twiggy-address"
INVALID_CONVERSATION = object()
INVALID_ADDRESS = object()

CATALOGUE_OUTPUTS = {"search_restaurants": ToolResponse[SearchResponse], "get_menu": ToolResponse[MenuResponse]}
CART_INPUTS = {
    "add_to_cart": AddCartItem, "view_cart": None, "update_cart_item": UpdateCartItem,
    "remove_from_cart": RemoveCartItem, "replace_cart_item": ReplaceCartItem,
    "clear_cart": None, "update_cart_constraints": UpdateCartConstraints,
}
COMMERCE_INPUTS = {**CART_INPUTS, "preview_order": PreviewOrderRequest, "place_order": PlaceOrderRequest,
                  "track_order": OrderRequest, "cancel_order": OrderRequest, "list_orders": None}
TOOL_OUTPUTS = {**CATALOGUE_OUTPUTS, **{name: ToolResponse[CartRead] for name in CART_INPUTS},
                "preview_order": ToolResponse[OrderPreview], "place_order": ToolResponse[OrderPlaced],
                "track_order": ToolResponse[OrderRead], "cancel_order": ToolResponse[OrderRead],
                "list_orders": ToolResponse[OrdersRead]}


class CommerceMCP(FastMCP):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            if tool.name in COMMERCE_INPUTS:
                tool.inputSchema["additionalProperties"] = False
        return tools

    async def call_tool(self, name: str, arguments: dict):
        # FastMCP ignores extra top-level arguments by default. Cart tools must
        # reject identity/approval overrides, including on tools with no input.
        if name in COMMERCE_INPUTS:
            allowed = {"request"} if COMMERCE_INPUTS[name] is not None else set()
            if set(arguments) - allowed:
                return TOOL_OUTPUTS[name](error=ToolRejection(
                    code="INVALID_ARGUMENTS", message="Check the tool input schema.",
                )).as_mcp()
        try:
            return await super().call_tool(name, arguments)
        except ToolError as error:
            # SDK argument validation runs before the tool function. Preserve
            # validation while returning a fixed code without echoing inputs.
            if name in TOOL_OUTPUTS and isinstance(error.__cause__, ValidationError):
                invalid_input = error.__cause__.title == f"{name}Arguments"
                invalid_quantity = invalid_input and name in CART_INPUTS and any(
                    detail["loc"] == ("request", "quantity") for detail in error.__cause__.errors())
                return TOOL_OUTPUTS[name](error=ToolRejection(
                    code=("INVALID_QUANTITY" if invalid_quantity else "INVALID_ARGUMENTS") if invalid_input else "INTERNAL_ERROR",
                    message="Check the tool input schema." if invalid_input else "The request could not be completed.",
                )).as_mcp()
            raise


class JWTTokenVerifier:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _verify(self, token: str) -> AccessToken | None:
        try:
            signing_key(self.settings)
            with get_session_factory()() as session:
                user = resolve_current_user(token, session, self.settings)
                return AccessToken(token=token, client_id=str(user.id), subject=str(user.id), scopes=[])
        except (HTTPException, AuthenticationConfigurationError):
            return None

    async def verify_token(self, token: str) -> AccessToken | None:
        return await run_in_threadpool(self._verify, token)


def create_mcp_server(settings: Settings) -> FastMCP:
    mcp = CommerceMCP(
        "Twiggy Genie", stateless_http=True, json_response=True, streamable_http_path="/mcp",
        log_level="WARNING", token_verifier=JWTTokenVerifier(settings),
        auth=AuthSettings(issuer_url=settings.mcp_server_url, resource_server_url=None,
                          required_scopes=[], validate_token_resource=False),
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.mcp_allowed_hosts, allowed_origins=settings.mcp_allowed_origins,
        ),
    )

    def header_uuid(name: str, invalid):
        """A UUID header from the HTTP request, read in the tool's own context."""
        try:
            request = mcp.get_context().request_context.request
        except (LookupError, ValueError):
            return None
        value = request.headers.get(name) if request is not None else None
        if value is None:
            return None
        try:
            return UUID(value)
        except ValueError:
            return invalid

    def conversation_header():
        """The active conversation from the HTTP request."""
        return header_uuid(CONVERSATION_HEADER, INVALID_CONVERSATION)

    def address_header():
        """The turn's chosen delivery address from the HTTP request, if any."""
        return header_uuid(ADDRESS_HEADER, INVALID_ADDRESS)

    def with_address(request, address):
        """The turn's address wins over any address_id in the arguments."""
        if address is INVALID_ADDRESS:
            raise catalogue.CatalogueError("ADDRESS_NOT_FOUND", "Select one of your saved addresses.")
        return request if address is None else request.model_copy(update={"address_id": address})

    def conversation_kwargs(conversation):
        if conversation is INVALID_CONVERSATION:
            raise catalogue.CatalogueError("CONVERSATION_NOT_FOUND", "Conversation not found.")
        return {} if conversation is None else {"conversation_id": conversation}

    def read_profile(token: str) -> ProfileRead:
        with get_session_factory()() as session:
            user = resolve_current_user(token, session, settings)
            return get_profile(user=user, session=session)

    @mcp.tool()
    async def get_user_profile() -> ProfileRead:
        """Read the authenticated user's diet, allergens and default budget. Takes no user ID."""
        access = get_access_token()
        if access is None:
            raise ToolError("Authentication required.")
        try:
            return await run_in_threadpool(read_profile, access.token)
        except HTTPException as error:
            message = "Profile not found." if error.status_code == 404 else "Authentication required."
            raise ToolError(message) from None

    def read_catalogue(token: str | None, request: SearchFilters | MenuRequest, conversation=None, address=None):
        try:
            if token is None:
                return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
            extra = conversation_kwargs(conversation)
            request = with_address(request, address)
            with get_session_factory()() as session:
                user = resolve_current_user(token, session, settings)
                if isinstance(request, SearchFilters):
                    return catalogue.search_restaurants(session, user.id, request, settings, **extra)
                return catalogue.get_menu(session, user.id, request.restaurant_id, settings, request.address_id,
                                          **extra)
        except catalogue.CatalogueError as error:
            return ToolRejection(code=error.code, message=str(error))
        except HTTPException:
            return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
        except Exception:
            return ToolRejection(code="INTERNAL_ERROR", message="The catalogue request could not be completed.")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
    async def search_restaurants(filters: SearchFilters) -> Annotated[CallToolResult, ToolResponse[SearchResponse]]:
        """Find matching dishes from open restaurants in the user's saved-address city.

        Pass filters={} for defaults, or filters with text, cuisine, veg, max_price,
        min_rating, spice_min/spice_max (0–5), max_delivery_minutes and limit (1–100,
        default 20). Spice runs 0–5: "spicy" means spice_min=4, "mild" means
        spice_max=1. "Under X rupees" maps to max_price=X and "in N minutes" to
        max_delivery_minutes=N; also pass them to add_to_cart as limits. Text/cuisine are literal case-insensitive substrings. veg=true
        adds a veg-only restriction; saved diet and allergies always apply. Choose
        an owned address_id or omit it to use the earliest saved address. Never
        supply a user ID or override the city or profile. Results omit blocked
        dishes and closed restaurants and sort by restaurant ID then dish ID.
        Unverified means an unknown allergy cannot be verified; never call it safe.
        Delivery minutes include prep plus Haversine travel at 25 km/h. Success is
        in data; a rejection has isError=true and error.code. Descriptions are omitted.
        """
        access = get_access_token()
        outcome = await run_in_threadpool(read_catalogue, access.token if access else None, filters,
                                          conversation_header(), address_header())
        response = (ToolResponse[SearchResponse](error=outcome) if isinstance(outcome, ToolRejection)
                    else ToolResponse[SearchResponse](data=outcome))
        return response.as_mcp()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
    async def get_menu(request: MenuRequest) -> Annotated[CallToolResult, ToolResponse[MenuResponse]]:
        """Read the full menu of a restaurant using the authenticated user's preferences.

        Pass request={"restaurant_id": "R001"}, optionally with an owned address_id.
        Omission uses the earliest saved address. Restaurants must be in that
        address's city; otherwise error.code is CITY_MISMATCH. Each dish is marked
        eligible, blocked or unverified by the user's saved diet/allergies. Do not
        recommend blocked dishes or call unverified dishes safe. A menu includes
        all dishes even when restaurant.is_open is false; closed restaurants cannot
        accept orders. Prices and delivery minutes are included. Never pass a user
        ID, city or profile override. Success is in data; rejections have isError=true
        and error.code. Restaurant descriptions are never included.
        """
        access = get_access_token()
        outcome = await run_in_threadpool(read_catalogue, access.token if access else None, request,
                                          conversation_header(), address_header())
        response = (ToolResponse[MenuResponse](error=outcome) if isinstance(outcome, ToolRejection)
                    else ToolResponse[MenuResponse](data=outcome))
        return response.as_mcp()

    def execute_cart(token: str | None, operation: str, request, conversation=None, address=None):
        try:
            if token is None:
                return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
            extra = conversation_kwargs(conversation)
            if address is INVALID_ADDRESS:
                raise catalogue.CatalogueError("ADDRESS_NOT_FOUND", "Select one of your saved addresses.")
            if address is not None:
                extra["address_id"] = address
            with get_session_factory()() as session:
                service = CartService(session, token, settings, **extra)
                # Operations are chosen by application code, never a tool argument.
                # In particular, the real clear function is deliberately absent.
                operations = {
                    "view": service.view_cart, "add": service.add_item, "update": service.update_item,
                    "remove": service.remove_item, "replace": service.replace_item,
                    "constraints": service.update_constraints,
                }
                result = operations[operation]() if operation == "view" else operations[operation](request)
                result = CartRead.model_validate(result)
                if operation != "view":
                    session.commit()
                return result
        except catalogue.CatalogueError as error:  # CartError and conversation rejections
            return ToolRejection(code=error.code, message=str(error))
        except HTTPException:
            return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
        except Exception:
            return ToolRejection(code="INTERNAL_ERROR", message="The cart request could not be completed.")

    async def cart_response(operation: str, request=None) -> CallToolResult:
        access = get_access_token()
        outcome = await run_in_threadpool(execute_cart, access.token if access else None, operation, request,
                                          conversation_header(), address_header())
        return (ToolResponse[CartRead](error=outcome) if isinstance(outcome, ToolRejection)
                else ToolResponse[CartRead](data=outcome)).as_mcp()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False))
    async def add_to_cart(request: AddCartItem) -> Annotated[CallToolResult, ToolResponse[CartRead]]:
        """Add a dish to the authenticated user's cart, merging its positive integer quantity.

        Pass request with dish_id, quantity and optional budget_limit or eta_limit_minutes.
        When the user said "under X rupees" pass budget_limit=X; for "in N minutes" pass
        eta_limit_minutes=N, so the limit is stored on the cart. Limits may only tighten; omitted/null values preserve them. Request limits are
        hard; a saved profile budget is soft and produces warnings. All items must be
        from one open restaurant in the saved-address city and pass diet/allergy rules.
        An empty cart may change restaurants while keeping its limits. Never supply
        user IDs, allergy overrides or approval flags. Success returns the current cart
        in data; failures return isError=true with a fixed error.code and change nothing.
        Unverified dishes require acknowledgement later; never describe them as safe.
        """
        return await cart_response("add", request)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
    async def view_cart() -> Annotated[CallToolResult, ToolResponse[CartRead]]:
        """Read only the authenticated user's cart; takes no arguments and changes nothing.

        Returns items with quantities, unit prices, line totals and current safety,
        total, delivery_minutes, stored budget/ETA limits and their sources, version
        and warning_codes. ETA uses longest prep plus travel at 25 km/h. Unverified
        never means safe. Current blocked items may be removed or replaced.
        """
        return await cart_response("view")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    async def update_cart_item(request: UpdateCartItem) -> Annotated[CallToolResult, ToolResponse[CartRead]]:
        """Set an existing dish's positive integer quantity; does not increment it.

        Pass request with dish_id, quantity and optional tighter budget_limit or
        eta_limit_minutes. Shared cart rules recheck the proposed cart atomically;
        failures leave items, version and limits unchanged. Use remove_from_cart to
        remove a dish. Success is data; rejections use fixed error.code values.
        """
        return await cart_response("update", request)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False))
    async def remove_from_cart(request: RemoveCartItem) -> Annotated[CallToolResult, ToolResponse[CartRead]]:
        """Remove an existing dish completely from the authenticated user's cart.

        Pass request={"dish_id": "D0001"}. Removing the final item keeps budget
        and delivery limits. Missing items return CART_ITEM_NOT_FOUND. This cannot
        clear or loosen limits; the Twiggy app handles approved clears separately.
        """
        return await cart_response("remove", request)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False))
    async def replace_cart_item(request: ReplaceCartItem) -> Annotated[CallToolResult, ToolResponse[CartRead]]:
        """Atomically swap an existing dish for another dish in the same restaurant.

        Pass request with dish_id and replacement_dish_id, optionally quantity
        and tighter budget_limit/eta_limit_minutes. Omitted quantity preserves the
        old quantity; an existing target is merged. Diet, allergens, city, opening
        and hard limits are checked by the cart service. A failed swap changes
        nothing. Success is data; a rejection has isError=true and error.code.
        """
        return await cart_response("replace", request)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    async def update_cart_constraints(request: UpdateCartConstraints) -> Annotated[CallToolResult, ToolResponse[CartRead]]:
        """Tighten the cart's budget_limit and/or eta_limit_minutes without editing items.

        At least one limit is required. Request limits are hard; a requested value
        cannot exceed an existing limit and null never removes a limit. If the current
        cart violates the proposed limits the service rejects the entire change.
        Success is the updated cart in data; failures include BUDGET_EXCEEDED,
        ETA_EXCEEDED or LIMIT_LOOSENING_NOT_ALLOWED and leave the cart unchanged.
        """
        return await cart_response("constraints", request)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
    async def clear_cart() -> Annotated[CallToolResult, ToolResponse[CartRead]]:
        """Ask the user to clear the cart in the Twiggy app and click Confirm there.

        This MCP tool takes no arguments, changes nothing and always returns
        APPROVAL_REQUIRED for an authenticated caller. It cannot clear items or
        reset limits, and accepts no approval flag. Only trusted application code
        may call the real clearing service after user confirmation (Day 4).
        """
        access = get_access_token()
        return ToolResponse[CartRead](error=ToolRejection(
            code="APPROVAL_REQUIRED" if access else "AUTHENTICATION_REQUIRED",
            message="Ask the user to clear the cart in the Twiggy app and click Confirm."
                    if access else "Authentication required.",
        )).as_mcp()

    def execute_checkout(token: str | None, request: PreviewOrderRequest | PlaceOrderRequest, conversation=None,
                         address=None):
        try:
            if token is None:
                return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
            extra = conversation_kwargs(conversation)
            if isinstance(request, PreviewOrderRequest):
                # Placing an order uses the address stored with its confirmation, never a header.
                request = with_address(request, address)
            operation, output = ((checkout.place_order, OrderPlaced) if isinstance(request, PlaceOrderRequest)
                                 else (checkout.preview_order, OrderPreview))
            with get_session_factory()() as session:
                result = output.model_validate(operation(session, token, settings, request, **extra))
                session.commit()
                return result
        except catalogue.CatalogueError as error:  # CartError and conversation rejections
            return ToolRejection(code=error.code, message=str(error))
        except HTTPException:
            return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
        except Exception:
            return ToolRejection(code="INTERNAL_ERROR", message="The checkout request could not be completed.")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False))
    async def preview_order(request: PreviewOrderRequest = PreviewOrderRequest()) -> Annotated[CallToolResult, ToolResponse[OrderPreview]]:
        """Recheck the authenticated user's cart and prepare a five-minute order confirmation.

        Omit arguments or pass request={} to use the default (earliest saved) address.
        To choose another saved address pass request={"address_id": "<saved UUID>"}.
        It must belong to the user and be in the cart restaurant's city. Free-text
        addresses, user IDs and allergy overrides are rejected. Empty, closed,
        other-city, diet/allergen-blocked or hard-limit-breaking carts are rejected.
        Returns confirmation_id, expires_at, items, total, delivery_minutes and
        warning_codes: OVER_DEFAULT_BUDGET, HIGH_VALUE or ALLERGEN_UNVERIFIED.
        Show all warnings to the user; unverified never means safe. This stores a
        snapshot and supersedes the previous preview, but places no order, clears
        no cart and resets no limits. Any cart change invalidates the confirmation.
        Success is data; failures have isError=true and a fixed error.code.
        """
        access = get_access_token()
        outcome = await run_in_threadpool(execute_checkout, access.token if access else None, request,
                                          conversation_header(), address_header())
        return (ToolResponse[OrderPreview](error=outcome) if isinstance(outcome, ToolRejection)
                else ToolResponse[OrderPreview](data=outcome)).as_mcp()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False))
    async def place_order(request: PlaceOrderRequest) -> Annotated[CallToolResult, ToolResponse[OrderPlaced]]:
        """Place the authenticated user's order from a valid, unexpired preview confirmation.

        Call only after the user confirmed that preview and acknowledged every
        warning. Pass request with confirmation_id and acknowledged_warnings (a
        list of the exact warning codes shown; [] only when there are none).
        Never invent acknowledgements or supply a user ID, address or price override.
        Current cart/version, restaurant, city, diet, allergies, hard limits, prices
        and confirmed snapshots are rechecked. Changes require a fresh preview.
        Success atomically consumes the confirmation, creates one PLACED order and
        empties the cart/reset limits. Returns order_id, status, total and estimated
        delivery_minutes. Duplicate calls reject with CONFIRMATION_USED. Other
        fixed codes include CONFIRMATION_NOT_FOUND, CONFIRMATION_EXPIRED,
        CART_CHANGED and WARNINGS_NOT_ACKNOWLEDGED. Rejections change nothing.
        The Twiggy agent must invoke this through trusted approval code, not give
        this callable to the LLM. This tool places an order; preview alone does not.
        """
        access = get_access_token()
        outcome = await run_in_threadpool(execute_checkout, access.token if access else None, request,
                                          conversation_header())
        return (ToolResponse[OrderPlaced](error=outcome) if isinstance(outcome, ToolRejection)
                else ToolResponse[OrderPlaced](data=outcome)).as_mcp()

    def execute_order(token: str | None, operation: str, request: OrderRequest | None):
        try:
            if token is None:
                return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
            with get_session_factory()() as session:
                service = OrderService(session, token, settings)
                operations = {"track": service.track_order, "cancel": service.cancel_order, "list": service.list_orders}
                output = OrdersRead if operation == "list" else OrderRead
                result = output.model_validate(operations[operation]() if operation == "list"
                                               else operations[operation](request))
                session.commit()  # Reads may persist missed simulator transitions.
                return result
        except catalogue.CatalogueError as error:
            return ToolRejection(code=error.code, message=str(error))
        except HTTPException:
            return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
        except Exception:
            return ToolRejection(code="INTERNAL_ERROR", message="The order request could not be completed.")

    async def order_response(operation: str, request: OrderRequest | None = None) -> CallToolResult:
        access = get_access_token()
        outcome = await run_in_threadpool(execute_order, access.token if access else None, operation, request)
        output = OrdersRead if operation == "list" else OrderRead
        return (ToolResponse[output](error=outcome) if isinstance(outcome, ToolRejection)
                else ToolResponse[output](data=outcome)).as_mcp()

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
    async def track_order(request: OrderRequest) -> Annotated[CallToolResult, ToolResponse[OrderRead]]:
        """Track an order owned by the authenticated user. Pass request={"order_id": "<UUID>"}.

        Returns status, chronological history, placed_at, total and estimated_delivery_at.
        Simulation advances at 15/35/90/150 seconds from placement, without a worker.
        Missed transitions are recorded once, even after a restart. Estimated delivery
        is the simulator deadline (placement + 150 seconds), not the commerce prep/travel
        estimate. Foreign or unknown IDs return ORDER_NOT_FOUND. Never pass a user ID.
        """
        return await order_response("track", request)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True))
    async def cancel_order(request: OrderRequest) -> Annotated[CallToolResult, ToolResponse[OrderRead]]:
        """Cancel an owned order only after the user explicitly approved cancellation.

        Pass request={"order_id": "<UUID>"}. Allowed only while the current status is
        PLACED, ACCEPTED or PREPARING; otherwise ORDER_NOT_CANCELLABLE. Cancelling an already
        cancelled order is safe and changes nothing. Unknown/foreign IDs return
        ORDER_NOT_FOUND. Returns current status and history. Never invent approval.
        The Twiggy agent must call this through trusted button-approval code and
        must not expose this callable to the LLM. No approval flag or user ID is accepted.
        """
        return await order_response("cancel", request)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True))
    async def list_orders() -> Annotated[CallToolResult, ToolResponse[OrdersRead]]:
        """List only the authenticated user's orders, newest placement first; takes no arguments.

        Returns orders with current status, chronological history, total and simulated
        estimated_delivery_at (placement + 150 seconds). Refreshes elapsed statuses
        without a worker. Never supply a user ID; another user's orders are excluded.
        """
        return await order_response("list")

    return mcp
