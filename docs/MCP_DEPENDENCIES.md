# MCP dependency verification

Inspected on 21 December 2026 in the project `.venv`, using Python 3.12.4
and pip 24.0 on Windows. All three requested versions installed without
substitution. `pip check` reported `No broken requirements found.`

| Distribution | Installed and pinned version |
| --- | --- |
| `mcp` | `1.30.0` |
| `langchain-mcp-adapters` | `0.3.2` |
| `langgraph` | `1.3.5` |

Relevant resolved dependencies include `langchain-core==1.9.6`,
`starlette==1.11.2`, `httpx==0.29.0`, and `httpx2==2.18.1`.
MCP uses HTTPX; the existing Starlette test client uses HTTPX2.

## Installed code inspected

Paths below are relative to `.venv/Lib/site-packages/` and describe these
specific installed versions, rather than assumptions from another SDK version.

| Capability | Installed implementation |
| --- | --- |
| Streamable HTTP server | `mcp/server/fastmcp/server.py`, `FastMCP.streamable_http_app()` returns a Starlette ASGI application. The default `streamable_http_path` is `/mcp`. |
| Streamable HTTP client | `mcp/client/streamable_http.py`, `streamable_http_client()` accepts a configured `httpx.AsyncClient`. The older `streamablehttp_client()` spelling is deprecated. |
| LangChain client | `langchain_mcp_adapters/client.py`, `MultiServerMCPClient`; `sessions.py`, `StreamableHttpConnection` and `_create_streamable_http_session()`. The typed transport name is `streamable_http`; runtime dispatch also accepts `streamable-http` and `http`. |
| Client auth headers | `langchain_mcp_adapters/sessions.py` accepts `headers`, `auth`, and `httpx_client_factory`, passes headers/auth to the HTTPX client, and supplies it to the SDK through `http_client`. A future bearer token can be supplied through an `Authorization` header. |
| Server authentication | `mcp/server/auth/middleware/bearer_auth.py` contains `BearerAuthBackend` and `RequireAuthMiddleware`. FastMCP requires auth settings together with a token verifier or auth provider to enable its built-in authentication. |
| Transport security | `mcp/server/transport_security.py` defines `TransportSecuritySettings` and Host/Origin validation. FastMCP auto-enables local DNS rebinding protection when its host is loopback. Explicit settings support `enable_dns_rebinding_protection`, `allowed_hosts`, and `allowed_origins`, including `:*` port patterns. |
| FastAPI mounting | `fastapi/applications.py` defines `FastAPI(Starlette)`; `starlette/applications.py` exposes `mount()`. The MCP HTTP app is compatible with this ASGI mounting interface. |

## Notes for the future server implementation

- The HTTP application's lifespan runs `FastMCP.session_manager.run()`. The
  parent FastAPI lifespan must manage the session manager when the MCP app
  is mounted: Starlette's parent router handles lifespan without traversing
  mounted routes. The session manager is created by `streamable_http_app()`.
- Coordinate the mount prefix and SDK route path; both defaulting to `/mcp`
  would produce an unintended `/mcp/mcp` endpoint.
- Pass explicit transport security settings from project configuration when
  the server is implemented. HTTP CORS middleware and MCP Host/Origin checks
  are separate controls.
- The current `DEV_MCP_TOKEN_*` settings do not enable authentication by
  themselves. No verifier, auth middleware, or MCP route has been added.

## Smoke test

`backend/tests/test_mcp_dependencies.py` checks the three installed versions
and imports `FastMCP`, `MultiServerMCPClient`, and LangGraph's `StateGraph`.
It does not construct a server, open a connection, register tools, or build
a graph. The existing test isolation continues to exclude the real `.env`.

Verification results: the full repository test suite passed (`20 passed`),
with Python warnings treated as errors. A second `pip check` also passed.
The tests used a fresh directory under `.cache/` for pytest temporary files
to avoid the Windows sandbox's system temporary-directory cleanup restriction.
No live MCP transport, authentication flow, or mounted server was exercised.
