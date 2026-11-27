"""FastAPI rota ve MCP JSON-RPC entegrasyon testleri (ASGI, ag yok)."""
import asyncio
import os
import sys

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from web.app import app


def _call(method, path, json=None, headers=None):
    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            return await c.request(method, path, json=json, headers=headers or {})
    return asyncio.run(run())


def test_public_pages_ok():
    for path in ["/", "/features", "/how-it-works", "/radar", "/analiz", "/endeks",
                 "/glitch", "/arbitraj", "/komutlar", "/mcp", "/api-docs",
                 "/robots.txt", "/sitemap.xml", "/llms.txt", "/llms-full.txt",
                 "/health", "/metrics"]:
        r = _call("GET", path)
        assert r.status_code == 200, f"{path} -> {r.status_code}"


def test_mcp_rpc():
    from web.api_mobile import issue_token
    token, _ = issue_token("999999999999999999")

    def rpc(payload):
        return _call("POST", "/mcp", json=payload,
                     headers={"Authorization": "Bearer " + token})

    r = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r.status_code == 200
    assert r.json()["result"]["protocolVersion"] == "2025-06-18"

    r = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert len(r.json()["result"]["tools"]) >= 24

    r = rpc({"jsonrpc": "2.0", "id": 3, "method": "nope"})
    assert r.json()["error"]["code"] == -32601


def test_public_api_auth_required():
    r = _call("GET", "/api/public/trending")
    assert r.status_code == 401
    r = _call("GET", "/api/public/market")
    assert r.status_code == 401