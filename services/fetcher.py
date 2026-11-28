"""Katmanlı fetch yardımcıları: httpx -> Playwright fallback.

Amaç: bot koruması/JS render olan sitelerde best-effort veri çekmek.
Hedef siteleri yormamak için timeout ve kısa bekleme kullanılır.
"""
from __future__ import annotations

import logging
import random
import time

import httpx

logger = logging.getLogger("trendcord.fetcher")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
]


def fetch_html_httpx(url: str, params: dict | None = None, timeout: float = 20.0) -> tuple[str, int, str]:
    headers = {"User-Agent": random.choice(USER_AGENTS), "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8"}
    try:
        r = httpx.get(url, params=params, timeout=timeout, headers=headers, follow_redirects=True)
        return r.text or "", int(r.status_code), str(r.url)
    except Exception as e:
        return "", 0, str(url)


def fetch_html_playwright(url: str, timeout_ms: int = 25000, wait_ms: int = 1500) -> tuple[str, int, str]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        logger.debug("playwright unavailable: %s", e)
        return "", 0, str(url)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ])
            context = browser.new_context(
                user_agent=random.choice(USER_AGENTS),
                locale="tr-TR",
                viewport={"width": 1366, "height": 768},
                extra_http_headers={"Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8"},
            )
            try:
                context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
            except Exception:
                pass
            page = context.new_page()
            status = 0
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                status = int(resp.status) if resp else 0
            except Exception:
                status = 0
            try:
                page.wait_for_timeout(wait_ms)
                # küçük scroll bazı lazy içerikleri tetikler
                page.mouse.wheel(0, 1200)
                page.wait_for_timeout(500)
            except Exception:
                pass
            html = page.content()
            final_url = page.url
            context.close()
            browser.close()
            return html or "", status, final_url
    except Exception as e:
        logger.debug("playwright fetch failed for %s: %s", url, e)
        return "", 0, str(url)


def fetch_html(url: str, params: dict | None = None, timeout: float = 20.0, allow_playwright: bool = True) -> dict:
    """HTTPX dener; blok/boş/JS gereken durumlarda Playwright fallback yapar."""
    html, status, final_url = fetch_html_httpx(url, params=params, timeout=timeout)
    blocked = status in {403, 429, 503} or len(html) < 2000
    very_small = status == 200 and 0 < len(html) < 15000
    looks_spa = False
    if html and status == 200:
        # JS-rendered sayfalarda urun/fiyat sinyali zayif olabilir
        low = html.lower()
        has_price = ("tl" in low) or ("price" in low)
        script_heavy = low.count("<script") >= 20
        looks_spa = script_heavy and (not has_price or len(html) < 80000)
    if (not blocked) and html and not looks_spa and not very_small:
        return {"html": html, "status": status, "url": final_url, "method": "httpx"}

    if allow_playwright:
        # Playwright GET params için URL'yi kendimiz kur
        pw_url = str(final_url or url)
        if params:
            try:
                req = httpx.Request("GET", url, params=params)
                pw_url = str(req.url)
            except Exception:
                pass
        html2, status2, final2 = fetch_html_playwright(pw_url)
        if html2 and len(html2) > len(html or ""):
            return {"html": html2, "status": status2 or status, "url": final2 or pw_url, "method": "playwright"}
    return {"html": html, "status": status, "url": final_url, "method": "httpx"}