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
