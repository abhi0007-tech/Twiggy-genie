from importlib.metadata import version


def test_mcp_dependency_versions_and_imports():
    """Verify public imports without starting servers, clients, or workflows."""
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langgraph.graph import StateGraph
    from mcp.server.fastmcp import FastMCP

    expected = {
        "mcp": "1.30.0",
        "langchain-mcp-adapters": "0.3.2",
        "langgraph": "1.3.5",
    }
    assert {name: version(name) for name in expected} == expected
    assert callable(FastMCP.streamable_http_app)
    assert callable(MultiServerMCPClient.get_tools)
    assert callable(StateGraph)
