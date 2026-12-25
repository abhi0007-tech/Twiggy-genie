from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.routing import Route

from backend.api.auth import router as auth_router
from backend.api.cart import router as cart_router
from backend.api.catalogue import router as catalogue_router
from backend.api.chat import router as chat_router
from backend.api.groups import router as groups_router
from backend.api.eval import router as eval_router
from backend.api.orders import router as orders_router
from backend.api.profile import router as profile_router
from backend.api.suggestions import router as suggestions_router
from backend.auth import signing_key
from backend.config import Settings
from backend.database import get_database_url
from backend.errors import InternalErrorMiddleware
from backend.mcp_server.server import create_mcp_server
from backend.services.catalogue import CatalogueError


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    if settings.app_env.strip().lower() in {"production", "prod"}:
        signing_key(settings)
        # Validate configuration only: startup must not connect or create tables.
        get_database_url(settings)
    mcp = create_mcp_server(settings)
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_app):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
    app.state.settings = settings
    # Added first, so it sits inside CORS: its JSON 500 still carries CORS headers.
    app.add_middleware(InternalErrorMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.frontend_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, error: RequestValidationError):
        # FastAPI's default validation errors may echo a submitted password.
        errors = [{key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(CatalogueError)
    async def catalogue_error(_request, error: CatalogueError):
        return JSONResponse(status_code=error.status_code,
                            content={"detail": {"code": error.code, "message": str(error)}})

    app.include_router(auth_router)
    app.include_router(catalogue_router)
    app.include_router(suggestions_router)
    app.include_router(cart_router)
    app.include_router(profile_router)
    app.include_router(eval_router)
    app.include_router(orders_router)
    app.include_router(groups_router)
    app.include_router(chat_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "healthy"}

    # An exact ASGI route avoids /mcp/mcp and leaves other REST routes untouched.
    app.router.routes.append(Route("/mcp", mcp_app, methods=["GET", "POST", "DELETE"]))
    return app


app = create_app()
