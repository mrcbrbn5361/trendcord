"""Opsiyonel harici arama sağlayıcıları (Serper / Brave).

API key yoksa sessizce boş döner; Trendcord canlı araması best-effort kalır.
"""
import os
import re
import time
import httpx


_cache = {}
_CACHE_TTL = 600


def _get_cache(key):
    item = _cache.get(key)
    if item and time.time() - item[0] < _CACHE_TTL:
        return item[1]
    return None


def _set_cache(key, value):
    _cache[key] = (time.time(), value)


def search_serper(query: str, limit: int = 10):
    key = os.getenv("SERPER_API_KEY", "").strip()
    if not key:
        return []
    ck = f"serper:{query}:{limit}"
    cached = _get_cache(ck)
    if cached is not None:
        return cached
    try:
        r = httpx.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": f"site:trendyol.com {query}", "num": min(limit, 20)},
            timeout=20,
        )
        r.raise_for_status()
        out = []
        for item in (r.json().get("organic") or [])[:limit]:
            url = item.get("link", "")
            m = re.search(r"-p-(\d+)", url)
            out.append({
                "product_id": m.group(1) if m else "",
                "name": item.get("title", "")[:120],
                "url": url,
                "snippet": (item.get("snippet") or "")[:240],
                "source": "google",
            })
        _set_cache(ck, out)
        return out
    except Exception:
        return []


def search_brave(query: str, limit: int = 10):
    key = os.getenv("BRAVE_API_KEY", "").strip()
    if not key:
        return []
    ck = f"brave:{query}:{limit}"
    cached = _get_cache(ck)
    if cached is not None:
        return cached
    try:
        r = httpx.get(
            "https://api.search.brave.com/res/v1/web/search",
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
            params={"q": f"site:trendyol.com {query}", "count": min(limit, 20)},
            timeout=20,
        )
        r.raise_for_status()
        out = []
        for item in ((r.json().get("web") or {}).get("results") or [])[:limit]:
            url = item.get("url", "")
            m = re.search(r"-p-(\d+)", url)
            out.append({
                "product_id": m.group(1) if m else "",
                "name": item.get("title", "")[:120],
                "url": url,
                "snippet": (item.get("description") or "")[:240],
                "source": "brave",
            })
        _set_cache(ck, out)
        return out
    except Exception:
        return []


def external_search(query: str, limit: int = 10):
    out = search_serper(query, limit)
    if not out:
        out = search_brave(query, limit)
    return out