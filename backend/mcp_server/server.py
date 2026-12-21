from fastapi import HTTPException
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.concurrency import run_in_threadpool

from backend.api.profile import get_profile
from backend.auth import AuthenticationConfigurationError, resolve_current_user, signing_key
from backend.config import Settings
from backend.database import get_session_factory
from backend.schemas.profile import ProfileRead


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
    mcp = FastMCP(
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

    return mcp
