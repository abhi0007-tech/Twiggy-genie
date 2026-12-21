from typing import Annotated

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
from backend.schemas.catalogue import MenuResponse, SearchFilters, SearchResponse
from backend.schemas.profile import ProfileRead
from backend.services import catalogue


CATALOGUE_OUTPUTS = {"search_restaurants": ToolResponse[SearchResponse], "get_menu": ToolResponse[MenuResponse]}


class CatalogueMCP(FastMCP):
    async def call_tool(self, name: str, arguments: dict):
        try:
            return await super().call_tool(name, arguments)
        except ToolError as error:
            # SDK argument validation runs before the tool function. Preserve
            # validation while returning a fixed code without echoing inputs.
            if name in CATALOGUE_OUTPUTS and isinstance(error.__cause__, ValidationError):
                invalid_input = error.__cause__.title == f"{name}Arguments"
                return CATALOGUE_OUTPUTS[name](error=ToolRejection(
                    code="INVALID_ARGUMENTS" if invalid_input else "INTERNAL_ERROR",
                    message="Check the tool input schema." if invalid_input else "The catalogue request could not be completed.",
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
    mcp = CatalogueMCP(
        "Twiggy Genie", stateless_http=True, json_response=True, streamable_http_path="/mcp",
        log_level="WARNING", token_verifier=JWTTokenVerifier(settings),
        auth=AuthSettings(issuer_url=settings.mcp_server_url, resource_server_url=None,
                          required_scopes=[], validate_token_resource=False),
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.mcp_allowed_hosts, allowed_origins=settings.mcp_allowed_origins,
        ),
    )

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

    def read_catalogue(token: str | None, request: SearchFilters | MenuRequest):
        try:
            if token is None:
                return ToolRejection(code="AUTHENTICATION_REQUIRED", message="Authentication required.")
            with get_session_factory()() as session:
                user = resolve_current_user(token, session, settings)
                if isinstance(request, SearchFilters):
                    return catalogue.search_restaurants(session, user.id, request, settings)
                return catalogue.get_menu(session, user.id, request.restaurant_id, settings, request.address_id)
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
        default 20). Text/cuisine are literal case-insensitive substrings. veg=true
        adds a veg-only restriction; saved diet and allergies always apply. Choose
        an owned address_id or omit it to use the earliest saved address. Never
        supply a user ID or override the city or profile. Results omit blocked
        dishes and closed restaurants and sort by restaurant ID then dish ID.
        Unverified means an unknown allergy cannot be verified; never call it safe.
        Delivery minutes include prep plus Haversine travel at 25 km/h. Success is
        in data; a rejection has isError=true and error.code. Descriptions are omitted.
        """
        access = get_access_token()
        outcome = await run_in_threadpool(read_catalogue, access.token if access else None, filters)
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
        outcome = await run_in_threadpool(read_catalogue, access.token if access else None, request)
        response = (ToolResponse[MenuResponse](error=outcome) if isinstance(outcome, ToolRejection)
                    else ToolResponse[MenuResponse](data=outcome))
        return response.as_mcp()

    return mcp
