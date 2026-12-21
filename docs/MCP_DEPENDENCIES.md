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

## Original integration notes (before implementation)

- The HTTP application's lifespan runs `FastMCP.session_manager.run()`. The
  parent FastAPI lifespan must manage the session manager when the MCP app
  is mounted: Starlette's parent router handles lifespan without traversing
  mounted routes. The session manager is created by `streamable_http_app()`.
- Coordinate the mount prefix and SDK route path; both defaulting to `/mcp`
  would produce an unintended `/mcp/mcp` endpoint.
- Pass explicit transport security settings from project configuration when
  the server is implemented. HTTP CORS middleware and MCP Host/Origin checks
  are separate controls.
- At dependency verification time, the temporary development-token settings did
  not enable authentication. They have since been removed; see the update below.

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

## Eval/JWT integration update

The server is now implemented in `backend/mcp_server/server.py`, registered at
exactly `/mcp` in FastAPI with the SDK session manager in the parent lifespan.
It uses stateless Streamable HTTP with JSON responses, explicit transport
security settings and the SDK bearer-auth middleware. The verifier calls
`backend.auth.resolve_current_user`; the tool uses that same resolver and the
existing REST profile reader. Both seven-day eval JWTs and 30-minute login JWTs
are accepted. No static-token fallback or demo-profile tool is registered.

At the eval/JWT integration step only `get_user_profile` was exposed, with no
user ID input and a Pydantic `ProfileRead` output schema. The client must supply an Authorization bearer
header. This implementation uses the application's JWTs directly and does not
add OAuth discovery/login endpoints.

All 27 eval/MCP tests passed within the full 236-test backend run, including
SDK initialize/list/call on fresh local HTTP servers, two eval users isolated
across REST/MCP, ten concurrent profile calls without identity mixing,
login-token acceptance, invalid-token rejection and configured Host/Origin
validation. The HTTP route regression verifies `/mcp` returns 200 without a
redirect, `/mcp/mcp` returns 404 and `/health` works. Writes used outer rollback
transactions; a lock protects the shared test connection without serializing
the HTTP clients. All existing development-table counts/checksums were unchanged.
A configured synthetic public Host was tested; actual public hosting and MCP
Inspector were NOT VERIFIED.

## Catalogue tools and LangChain adapter

`search_restaurants` and `get_menu` now call the same catalogue services as REST.
The installed SDK supports `Annotated[CallToolResult, PydanticModel]`, used to
publish typed success/error envelopes while setting `isError` for rejections.
It validates the returned structured content against that Pydantic model.
Input validation remains enabled; a small FastMCP subclass translates argument
validation failures to `INVALID_ARGUMENTS` without including submitted values.
Service errors preserve fixed codes such as `CITY_MISMATCH`.

The installed adapter accepts `streamable_http` connections with bearer headers.
Tool-call-style `ainvoke` returns a LangChain `ToolMessage`; successful structured
MCP content is in `artifact["structured_content"]`, while execution errors set
`status="error"` and retain the JSON error text. The new tests use
`MultiServerMCPClient.get_tools()` and invoke both catalogue tools over fresh
loopback HTTP servers with distinct eval tokens and rollback-isolated data.

Actual verification: the focused adapter run passed both real-HTTP tests; the
full backend run passed 463 tests with warnings treated as errors. Search/menu
results matched REST, interleaved and concurrent users retained their own diet
and allergies, and fixed rejection codes reached the LangChain error messages.
All existing development-table counts/checksums and raw files were unchanged.
`pip check` passed. Actual public hosting and MCP Inspector were NOT VERIFIED.
