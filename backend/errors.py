"""Last-resort JSON error for unhandled exceptions, inside the CORS layer.

Starlette's own ServerErrorMiddleware sits outside CORSMiddleware, so its plain 500
carries no CORS headers and a browser reports it as a network failure. This middleware
is added before CORSMiddleware, so it runs inside it and its 500 gets CORS headers.

It is pure ASGI, not BaseHTTPMiddleware, so streamed responses (SSE, /mcp) pass
through untouched. The traceback is logged server-side only; the client gets a fixed
message.
"""
import json
import logging


logger = logging.getLogger(__name__)

INTERNAL_ERROR_BODY = json.dumps(
    {"detail": {"code": "INTERNAL_ERROR", "message": "Something went wrong."}}).encode()


class InternalErrorMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            logger.exception("Unhandled error on %s %s", scope.get("method"), scope.get("path"))
            if started:
                # Headers are already sent; the response cannot be replaced, so close it.
                raise
            await send({"type": "http.response.start", "status": 500,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", str(len(INTERNAL_ERROR_BODY)).encode())]})
            await send({"type": "http.response.body", "body": INTERNAL_ERROR_BODY})
