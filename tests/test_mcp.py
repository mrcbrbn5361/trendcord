"""MCP JSON-RPC server birim testleri."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import mcp_server


def test_initialize():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r["result"]["protocolVersion"] == "2025-06-18"
    assert r["result"]["capabilities"]["tools"] == {"listChanged": False}


def test_tools_list():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in r["result"]["tools"]]
    assert "trendcord_search_products" in names
    assert "trendcord_create_alert" in names
    assert len(names) >= 13


def test_unknown_tool():
    r = mcp_server.handle({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "nope", "arguments": {}},
    })
    assert r["error"]["code"] == -32601


def test_unknown_method():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 4, "method": "nope"})
    assert r["error"]["code"] == -32601

def test_new_tools_exist():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
    names = [t["name"] for t in r["result"]["tools"]]
    assert "trendcord_lookup_url" in names
    assert "trendcord_get_product" in names
    assert "trendcord_compare_products" in names
    assert len(names) >= 16


def test_search_schema_filters():
    r = mcp_server.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/list"})
    tool = next(t for t in r["result"]["tools"] if t["name"] == "trendcord_search_products")
    props = tool["inputSchema"]["properties"]
    assert "min_price" in props and "max_price" in props and "sort" in props


def test_lookup_url_invalid():
    class DummyScraper:
        def is_product_url(self, url):
            return False
    mcp_server.set_instances(None, None, DummyScraper())
    r = mcp_server.handle({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "trendcord_lookup_url", "arguments": {"url": "https://example.com"}},
    })
    assert "invalid_product_url" in r["result"]["content"][0]["text"]
    mcp_server.set_instances(None, None, None)
