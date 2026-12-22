import asyncio
from contextlib import contextmanager
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
from langchain_mcp_adapters.client import MultiServerMCPClient
from mcp.server.auth.provider import AccessToken
from pydantic import ValidationError
import pytest

from backend.config import Settings
from backend.mcp_server import server
from backend.mcp_server.schemas import MenuRequest, ToolResponse
from backend.models import Dish, Restaurant
from backend.schemas.catalogue import MenuResponse, SearchFilters, SearchResponse
from backend.services.catalogue import CatalogueError
from backend.tests.test_eval_mcp import EXPECTED_MCP_TOOLS, bearer, create_eval, eval_app, serve_http  # noqa: F401


@pytest.fixture
def isolated_tools(monkeypatch):
    settings = Settings(_env_file=None)
    user_id = uuid4()
    @contextmanager
    def session_scope():
        yield SimpleNamespace()
    monkeypatch.setattr(server, "get_session_factory", lambda: session_scope)
    monkeypatch.setattr(server, "resolve_current_user", lambda *_: SimpleNamespace(id=user_id))
    monkeypatch.setattr(server, "get_access_token", lambda: AccessToken(
        token="synthetic-unit-token", client_id=str(user_id), scopes=[],
    ))
    return server.create_mcp_server(settings), settings, user_id


def test_published_catalogue_schemas_and_descriptions_are_typed(isolated_tools):
    mcp, _, _ = isolated_tools
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert set(tools) == EXPECTED_MCP_TOOLS
    for name, argument, input_model, output_model in (
        ("search_restaurants", "filters", SearchFilters, SearchResponse),
        ("get_menu", "request", MenuRequest, MenuResponse),
    ):
        tool = tools[name]
        assert set(tool.inputSchema["properties"]) == {argument}
        assert tool.inputSchema["$defs"][input_model.__name__]["additionalProperties"] is False
        assert set(tool.outputSchema["properties"]) == {"data", "error"}
        assert output_model.__name__ in tool.outputSchema["$defs"]
        assert tool.annotations.readOnlyHint and not tool.annotations.destructiveHint
        assert "unverified" in tool.description.casefold() and "address" in tool.description


def test_search_uses_the_shared_service_and_resolved_user(isolated_tools, monkeypatch):
    mcp, settings, user_id = isolated_tools
    calls = []
    expected = SearchResponse(address_id=uuid4(), city="Pune", items=[])
    def search(session, actual_user, filters, actual_settings):
        calls.append((actual_user, filters, actual_settings))
        return expected
    monkeypatch.setattr(server.catalogue, "search_restaurants", search)
    result = asyncio.run(mcp.call_tool("search_restaurants", {"filters": {"max_price": 100, "spice_max": 0}}))
    assert not result.isError
    parsed = ToolResponse[SearchResponse].model_validate(result.structuredContent)
    assert parsed.data == expected and parsed.error is None
    assert calls == [(user_id, SearchFilters(max_price=100, spice_max=0), settings)]


@pytest.mark.parametrize("arguments", (
    {}, {"filters": {"spice_min": 4, "spice_max": 1}},
    {"filters": {"user_id": str(uuid4())}}, {"filters": {"allergens": []}},
))
def test_argument_rejections_have_a_fixed_code(isolated_tools, arguments):
    result = asyncio.run(isolated_tools[0].call_tool("search_restaurants", arguments))
    assert result.isError
    assert result.structuredContent["error"]["code"] == "INVALID_ARGUMENTS"


def test_menu_reuses_service_codes_and_suppresses_unexpected_error_details(isolated_tools, monkeypatch):
    mcp, settings, user_id = isolated_tools
    request = {"restaurant_id": "R001", "address_id": str(uuid4())}
    calls = []
    def reject(session, actual_user, restaurant_id, actual_settings, address_id):
        calls.append((actual_user, restaurant_id, actual_settings, address_id))
        raise CatalogueError("CITY_MISMATCH", "Restaurant is outside the selected address city.", 409)
    monkeypatch.setattr(server.catalogue, "get_menu", reject)
    result = asyncio.run(mcp.call_tool("get_menu", {"request": request}))
    assert result.isError
    assert ToolResponse[MenuResponse].model_validate(result.structuredContent).error.code == "CITY_MISMATCH"
    assert calls == [(user_id, "R001", settings, MenuRequest(**request).address_id)]
    def unexpected(*_):
        raise RuntimeError("synthetic-private-error-detail")
    monkeypatch.setattr(server.catalogue, "get_menu", unexpected)
    result = asyncio.run(mcp.call_tool("get_menu", {"request": request}))
    assert result.isError and result.structuredContent["error"]["code"] == "INTERNAL_ERROR"
    assert "synthetic-private-error-detail" not in result.model_dump_json()


def test_no_context_token_is_rejected_without_a_database(isolated_tools, monkeypatch):
    monkeypatch.setattr(server, "get_access_token", lambda: None)
    result = asyncio.run(isolated_tools[0].call_tool("search_restaurants", {"filters": {}}))
    assert result.isError and result.structuredContent["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_invalid_service_output_is_an_internal_error(isolated_tools, monkeypatch):
    monkeypatch.setattr(server.catalogue, "search_restaurants", lambda *_: {"internal": "synthetic-private-detail"})
    result = asyncio.run(isolated_tools[0].call_tool("search_restaurants", {"filters": {}}))
    assert result.isError and result.structuredContent["error"]["code"] == "INTERNAL_ERROR"
    assert "synthetic-private-detail" not in result.model_dump_json()


def test_typed_tool_response_requires_one_outcome():
    with pytest.raises(ValidationError):
        ToolResponse[SearchResponse]()


def adapter_client(base, token):
    def http_client(headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth, trust_env=False)
    return MultiServerMCPClient({"twiggy": {
        "url": base + "/mcp", "transport": "streamable_http", "headers": bearer(token),
        "timeout": 30, "httpx_client_factory": http_client,
    }})


async def invoke(tool, arguments):
    return await tool.ainvoke({"name": tool.name, "args": arguments, "id": uuid4().hex, "type": "tool_call"})


def failure_detail(message) -> str:
    """The fixed error code and message of a failed tool call, plus recent server exceptions."""
    from backend.tests.test_eval_mcp import SERVER_EXCEPTIONS

    content = message.content if isinstance(message.content, str) else "".join(
        part.get("text", "") for part in message.content if isinstance(part, dict))
    try:
        error = json.loads(content).get("error") or {}
        detail = f"{message.name} failed: {error.get('code')}: {error.get('message')}"
    except (ValueError, AttributeError):
        detail = f"{message.name} failed: {content[:300]}"
    if SERVER_EXCEPTIONS:
        detail += f"; server exceptions: {SERVER_EXCEPTIONS[-3:]}"
    return detail


def success_payload(message, response_model):
    assert message.status == "success", failure_detail(message)
    result = ToolResponse[response_model].model_validate(message.artifact["structured_content"])
    assert result.error is None
    assert "description" not in json.dumps(message.artifact).casefold()
    return result.data.model_dump(mode="json")


@pytest.fixture
def adapter_catalogue(eval_app):
    app, settings, session_scope = eval_app
    prefix = "TM" + uuid4().hex[:12]
    with session_scope() as session:
        for suffix, city, opened in (("A", "Bengaluru", True), ("B", "Pune", True)):
            session.add(Restaurant(id=prefix + suffix, name=prefix + suffix, city=city, cuisine="Indian",
                                   description="SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE", lat=0, lng=0,
                                   rating=4, open_hours="10:00-23:00", is_open=opened, price_band=1))
        session.flush()
        for suffix, name, veg, jain, allergens in (
            ("1", "Plain Rice", "veg", True, []), ("2", "Peanut Rice", "veg", False, ["peanut"]),
            ("3", "Egg Curry", "egg", False, ["egg"]), ("4", "Fish Curry", "nonveg", False, []),
        ):
            session.add(Dish(id=prefix + suffix, restaurant_id=prefix + "A", name=name, veg_type=veg,
                             jain_friendly=jain, allergens=allergens, spice_level=0,
                             price=100, prep_minutes=10, rating=4))
        session.commit()
    return app, settings, prefix


@pytest.mark.neon
def test_langchain_adapter_lists_searches_and_menus_for_isolated_users_over_real_http(adapter_catalogue):
    app, settings, prefix = adapter_catalogue
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        first, first_id = create_eval(rest, settings, diet="eggetarian", allergens=["peanuts"])
        second, second_id = create_eval(rest, settings, diet="nonveg", allergens=["egg"])
        assert first_id != second_id
        expected = {}
        for token in (first, second):
            search = rest.get("/api/restaurants/search", headers=bearer(token), params={"text": prefix, "limit": 100})
            menu = rest.get(f"/api/restaurants/{prefix}A/menu", headers=bearer(token))
            assert search.status_code == menu.status_code == 200
            expected[token] = search.json(), menu.json()

        async def exercise():
            clients = [adapter_client(base, token) for token in (first, second)]
            tools = [{tool.name: tool for tool in await client.get_tools()} for client in clients]
            assert all(set(group) == EXPECTED_MCP_TOOLS for group in tools)
            async def check_user(index, token, suffixes):
                search_message = await invoke(tools[index]["search_restaurants"], {"filters": {"text": prefix, "limit": 100}})
                menu_message = await invoke(tools[index]["get_menu"], {"request": {"restaurant_id": prefix + "A"}})
                search = success_payload(search_message, SearchResponse)
                menu = success_payload(menu_message, MenuResponse)
                assert (search, menu) == expected[token]
                assert [item["id"] for item in search["items"]] == [prefix + suffix for suffix in suffixes]
                return menu
            # Interleave both identities, then overlap their adapter calls.
            first_menu = await check_user(0, first, "13")
            second_menu = await check_user(1, second, "124")
            assert [item["safety"]["status"] for item in first_menu["items"]] == ["eligible", "blocked", "eligible", "blocked"]
            assert [item["safety"]["status"] for item in second_menu["items"]] == ["eligible", "eligible", "blocked", "eligible"]
            await asyncio.gather(check_user(0, first, "13"), check_user(1, second, "124"))
        asyncio.run(exercise())


@pytest.mark.neon
def test_langchain_adapter_preserves_fixed_rejection_codes_over_real_http(adapter_catalogue):
    app, settings, prefix = adapter_catalogue
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        token, _ = create_eval(rest, settings)
        other_token, _ = create_eval(rest, settings)
        foreign_address = rest.get("/api/addresses", headers=bearer(other_token)).json()[0]["id"]
        async def exercise():
            tools = {tool.name: tool for tool in await adapter_client(base, token).get_tools()}
            for arguments, code in (
                ({"restaurant_id": prefix + "B"}, "CITY_MISMATCH"),
                ({"restaurant_id": prefix + "A", "address_id": foreign_address}, "ADDRESS_NOT_FOUND"),
                ({"restaurant_id": prefix + "missing"}, "RESTAURANT_NOT_FOUND"),
                ({"restaurant_id": prefix + "A", "user_id": str(uuid4())}, "INVALID_ARGUMENTS"),
            ):
                message = await invoke(tools["get_menu"], {"request": arguments})
                assert message.status == "error"
                assert json.loads(message.content[0]["text"])["error"]["code"] == code
            invalid = await invoke(tools["search_restaurants"], {"filters": {"spice_min": 5, "spice_max": 0}})
            assert invalid.status == "error"
            assert json.loads(invalid.content[0]["text"])["error"]["code"] == "INVALID_ARGUMENTS"
        asyncio.run(exercise())
