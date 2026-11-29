"""Katmanlı fetch yardımları: httpx -> Playwright fallback.

Amaç: bot koruması/JS render olan sitelerde best-effort veri çekmek.
Hedef siteleri yormamak için timeout, domain throttle, retry ve kısa cache kullanılır.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
import random
import threading
import time
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("trendcord.fetcher")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0",
]

_DOMAIN_LOCK = threading.Lock()
_DOMAIN_LAST: dict[str, float] = {}
_CACHE_LOCK = threading.Lock()
# Sync Playwright ayni anda birden fazla thread'de Chromium acarsa 2GB VM'de
# bellek patliyor ve interpreter SEGV ile çöküyor. Tek browser ile sinirli.
_PW_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, dict]] = {}
CACHE_TTL_SECONDS = 120
DEFAULT_DOMAIN_DELAY = 0.8

# Domain bazlı politika: daha nazik/özel davranış
DOMAIN_POLICIES: dict[str, dict] = {
    "defacto.com.tr": {"delay": 0.8, "mobile_ua": True},
    "koctas.com.tr": {"delay": 0.8, "mobile_ua": True},
    "lcw.com": {"delay": 2.5, "playwright_first": True, "degraded": True},
    "lcwaikiki.com": {"delay": 2.5, "playwright_first": True, "degraded": True},
    "decathlon.com.tr": {"delay": 2.5, "playwright_first": True, "degraded": True},
    "itopya.com": {"delay": 2.0, "playwright_first": True},
    "incehesap.com": {"delay": 2.0, "playwright_first": True},
    "sinerji.gen.tr": {"delay": 2.0, "playwright_first": True},
}


def _domain(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _policy_for(url: str) -> dict:
    d = _domain(url)
    for k, v in DOMAIN_POLICIES.items():
        if d == k or d.endswith("." + k):
            return v
    return {}


def _throttle(url: str):
    d = _domain(url) or "_"
    pol = _policy_for(url)
    delay = float(pol.get("delay", DEFAULT_DOMAIN_DELAY))
    with _DOMAIN_LOCK:
        now = time.time()
        wait = delay - (now - _DOMAIN_LAST.get(d, 0.0))
        if wait > 0:
            time.sleep(min(wait, 5.0))
        _DOMAIN_LAST[d] = time.time()


def _cache_key(url: str, params: dict | None) -> str:
    if not params:
        return url
    try:
        req = httpx.Request("GET", url, params=params)
        return str(req.url)
    except Exception:
        return url


def _cache_get(key: str):
    with _CACHE_LOCK:
        row = _CACHE.get(key)
        if not row:
            return None
        ts, val = row
        if time.time() - ts > CACHE_TTL_SECONDS:
            _CACHE.pop(key, None)
            return None
        return dict(val)


def _cache_set(key: str, val: dict):
    with _CACHE_LOCK:
        if len(_CACHE) > 500:
            # basit temizlik
            now = time.time()
            for k, (ts, _) in list(_CACHE.items()):
                if now - ts > CACHE_TTL_SECONDS:
                    _CACHE.pop(k, None)
            if len(_CACHE) > 500:
                _CACHE.clear()
        _CACHE[key] = (time.time(), dict(val))


def fetch_html_httpx(url: str, params: dict | None = None, timeout: float = 20.0) -> tuple[str, int, str]:
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    try:
        r = httpx.get(url, params=params, timeout=timeout, headers=headers, follow_redirects=True)
        return r.text or "", int(r.status_code), str(r.url)
    except Exception:
        return "", 0, str(url)


def fetch_html_playwright(url: str, timeout_ms: int = 25000, wait_ms: int = 1500) -> tuple[str, int, str]:
    """Chromium'u ayri surecte calistirir; ana surec SEGV'den korunur.

    TRENDCORD_PW=0 ise tamamen devre disi: 2GB VM'de Chromium cgroup bellegini
    doldurup servisi SEGV ile çökertiyordu. Arama HTTP-only calisir.
    """
    if os.getenv("TRENDCORD_PW", "0") != "1":
        return "", 0, str(url)
    import json, subprocess, sys
    script = str(Path(__file__).resolve().parent / "pw_fetch.py")
    try:
        r = subprocess.run(
            [sys.executable, script, str(url), str(int(timeout_ms)), str(int(wait_ms))],
            capture_output=True, text=True,
            timeout=max(5.0, int(timeout_ms) / 1000 + 10),
        )
        if r.returncode != 0:
            logger.debug("playwright child failed %s: %s", url, r.stderr[-200:])
            return "", 0, str(url)
        data = json.loads(r.stdout.strip().splitlines()[-1])
        return data.get("html") or "", int(data.get("status") or 0), data.get("url") or str(url)
    except Exception as e:
        logger.debug("playwright fetch failed for %s: %s", url, e)
        return "", 0, str(url)


def fetch_html(url: str, params: dict | None = None, timeout: float = 20.0, allow_playwright: bool = True, use_cache: bool = True) -> dict:
    """HTTPX dener; blok/boş/JS gereken durumlarda Playwright fallback yapar."""
    key = _cache_key(url, params)
    if use_cache:
        cached = _cache_get(key)
        if cached is not None:
            cached["cached"] = True
            return cached

    pol = _policy_for(url)
    _throttle(url)
    # Mobil UA ile acilan siteler (bot korumasi desktop UA'yi engelliyor)
    if pol.get("mobile_ua"):
        headers = {
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml",
        }
        try:
            import httpx as _h
            rr = _h.get(url, params=params, timeout=timeout, headers=headers, follow_redirects=True)
            if rr.status_code == 200 and len(rr.text or "") > 20000:
                return {"html": rr.text, "status": 200, "url": str(rr.url), "method": "httpx-mobile", "policy": pol}
        except Exception:
            pass

    # Domain politikası Playwright-first isteyebilir
    if allow_playwright and pol.get("playwright_first"):
        pw_url = str(url)
        if params:
            try:
                req = httpx.Request("GET", url, params=params)
                pw_url = str(req.url)
            except Exception:
                pass
        html2, status2, final2 = fetch_html_playwright(pw_url)
        if html2 and len(html2) > 500:
            out = {"html": html2, "status": status2, "url": final2 or pw_url, "method": "playwright", "policy": pol}
            if use_cache:
                _cache_set(key, out)
            return out
        # Playwright başarısızsa httpx'e düş

    html, status, final_url = fetch_html_httpx(url, params=params, timeout=timeout)
    blocked = status in {403, 429, 503} or len(html) < 2000
    very_small = status == 200 and 0 < len(html) < 15000
    looks_spa = False
    if html and status == 200:
        low = html.lower()
        has_price = ("tl" in low) or ("price" in low)
        script_heavy = low.count("<script") >= 20
        looks_spa = script_heavy and (not has_price or len(html) < 80000)
    if (not blocked) and html and not looks_spa and not very_small:
        out = {"html": html, "status": status, "url": final_url, "method": "httpx", "policy": pol}
        if use_cache:
            _cache_set(key, out)
        return out

    if allow_playwright:
        pw_url = str(final_url or url)
        if params:
            try:
                req = httpx.Request("GET", url, params=params)
                pw_url = str(req.url)
            except Exception:
                pass
        html2, status2, final2 = fetch_html_playwright(pw_url)
        if html2 and len(html2) > len(html or ""):
            out = {"html": html2, "status": status2 or status, "url": final2 or pw_url, "method": "playwright", "policy": pol}
            if use_cache:
                _cache_set(key, out)
            return out

    out = {"html": html, "status": status, "url": final_url, "method": "httpx", "policy": pol}
    if use_cache:
        _cache_set(key, out)
    return out
