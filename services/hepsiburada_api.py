#!/usr/bin/env python3
"""Hepsiburada product-search API client.

Reverse engineered from the real browser traffic of
``https://www.hepsiburada.com/ara?q=iphone``.

The search-results page is server-side rendered: the product listing is
embedded in an inline ``window.MORIA.PRODUCTLIST... 'STATE': {...}`` script
inside the HTML returned by ``GET /ara?q=<query>``.  All the other XHRs seen
in the traffic (``htm*.hepsiburada.com/api/v1/s/desktop/r6t2x``,
``hba*.hepsiburada.com/api/*``, ...) are web-vitals / analytics beacons, not
product data.  The only additional data API that returns product-shaped JSON
is the sponsored-brands endpoint, also implemented below.

The site is protected by Akamai Bot Manager.  A plain ``requests`` call is
rejected with 403 even with the browser cookies, because the TLS/HTTP2
fingerprint is checked.  ``httpcloak`` with a Chrome preset emulates the real
browser fingerprint and is therefore used as the primary transport; a
``requests`` session with the captured cookies and a Playwright-CDP fetch are
kept as fallbacks.

No configuration is required: run ``python api_client.py``.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterator, List, Optional

# Prefer the self-contained vendored dependency so the script runs without
# any installation step; fall back to a system-wide httpcloak if present.
_VENDOR_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
if os.path.isdir(_VENDOR_DIR) and _VENDOR_DIR not in sys.path:
    sys.path.insert(0, _VENDOR_DIR)

# ---------------------------------------------------------------------------
# Constants captured from the observed browser traffic
# ---------------------------------------------------------------------------

BASE_URL = "https://www.hepsiburada.com"
SEARCH_PATH = "/ara"
SPONSORED_BRANDS_URL = (
    "https://hepsiads-gw.hepsiburada.com/sponsored-brands/v2/display/api/v1"
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

BROWSER_HEADERS: Dict[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
              "image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "max-age=0",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

JSON_HEADERS: Dict[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": BASE_URL,
    "Referer": BASE_URL + SEARCH_PATH,
}

# Anti-bot cookies observed on the search request.  Used only by the
# ``requests`` fallback; httpcloak obtains fresh ones automatically.
BROWSER_COOKIES: Dict[str, str] = {
    "hbCountryCode": "TR",
    "_abck": (
        "8318AAD991D7961A3EDC62F98317B55F~-1~"
        "YAAQVWd7XKy91xWiAQAAi2+3KBGw4FB86aKCyEzN4qaHwhv1CIntNgrfpkojZ/"
        "j4nzbO/2DMOnEOZwVtpfXsMhDljSXJf2zDwzxkAixSmw6BE1ONqOOm+yYbO+izt"
        "MvnhJqSdFPkjwbgmjPqgl//GaIsMqyurq62MM+Q6YZRCasE4Oj3w9dxxdBWHwjgA"
        "7/eMug4cSVt17HZE4LEo8bB1rCDF7K7Gquutb49ItlUC1JyKZXlwC2b2xS9O4M"
        "Twa+rbOg0SAjc5udu+g+FoHTMonkUNjNbf5HExWAvdjq+u2W3z1gRKt3LcfyO8TG"
        "4YveKc5wuZ2LDZOtZD40qNiO5waUWm4NADH3Ua+3cJcUIob/YB6eVxw0SWl/bIdX"
        "0m93c1QXj2b3qXLZIFTtZKAdTWZ9g1QqhYGXKj+hfxeuMmvSkd8fZhK17ZVSLk0b"
        "4B3/Fn+YCP8RGZu65QvRVnapeQN2qzDDEnIboH+Cq7KcDXJNiDxmXNbL069l/wcNV"
        "ExXZLaRk6KQmCLNq2Qyp4wXF8uAuhGX6GAbcVy6GzsShBXHNDlN0hbNCNmvFXLSER"
        "f/O5qJ+lnckLQ==~-1~-1~-1~AAQAAAAG%2f%2f%2f%2f%2fz%2fNkChjrbzZu"
        "10509X%2ffoxAQfg09Yi5APJOQGXS1V5euN1zr41c4PoPT0QMjdg9gVxG7B0Utv"
        "K7ROjFWBANUtTKbGO8KBQ1+81n~-1"
    ),
    "bm_sz": (
        "9E9A1C9D4F9A8480FBA0D22F46027AC5~"
        "YAAQVWd7XD+61xWiAQAAvWS3KAI1nMQbD92aVJqrtVrSMqCR2d14SWnDpdu/4zdQd"
        "DMImj+LhMGcmncuEeNvZqTBGgV1RyBR/gpWwdlCy2Bq+a3QtI9BjWUP/uFJZ02Y6e"
        "oSOyzShHgfoES7vfkxw+9FQlK6IULfYQNZVrjelRldNJvw+a7pzUf4guFggW2400"
        "sRhA4ZKg5wVjZbMojw333bYzJWPFVXGCCWU3KsndkFkb2w59velqGi2gQH5Txc/zp"
        "EpbC5VFdvy9n9pYIUFfuazTdrRh1HED9Rl/ao70VQdSniulKT5chrF6pAz6Ky7LHUm"
        "4GTH446N0cbrRgaMFWUGEvaTWD1Pis5zF1fMaySOaVNLdJ4Dq5d0mF4DwMrRFKUv/"
        "puu3SPO27vDkoEWMpb~4404791~3420213"
    ),
    "_gcl_au": "1.1.1927102619.1795979425",
    "_ga": "GA1.2.1504599539.1795979425",
    "_gid": "GA1.2.749443343.1795979425",
}

CDP_ENDPOINT = "http://127.0.0.1:9222"

_PRODUCTLIST_MARKER = re.compile(
    r"window\.MORIA\.PRODUCTLIST\s*=\s*Object\.assign\([\s\S]*?'STATE':\s*"
)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class Product:
    """One product card from the search results."""

    name: str
    price: float
    image_url: str
    product_url: str
    sku: str = ""
    product_id: str = ""
    brand: str = ""
    original_price: Optional[float] = None
    currency: str = "TRY"
    rating: Optional[float] = None
    review_count: Optional[int] = None
    merchant: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Transport helpers
# ---------------------------------------------------------------------------


def _build_httpcloak_session() -> Any:
    """Return an ``httpcloak`` session emulating a desktop Chrome browser."""
    import httpcloak  # type: ignore

    session = httpcloak.Session(preset="chrome-latest-windows", timeout=45)
    session.headers.update(BROWSER_HEADERS)
    return session


def _build_requests_session() -> Any:
    """Return a ``requests`` session preloaded with the captured cookies."""
    import requests

    session = requests.Session()
    session.headers.update(BROWSER_HEADERS)
    for name, value in BROWSER_COOKIES.items():
        session.cookies.set(name, value, domain=".hepsiburada.com")
    return session


class HepsiburadaClient:
    """Client for Hepsiburada's search-results data.

    The transport is selected in this order:

    1. ``httpcloak`` with a Chrome TLS/HTTP2 fingerprint (bypasses Akamai).
    2. ``requests`` with the captured browser cookies.
    3. A fetch performed inside a live Chrome via Playwright CDP.

    A 401/403 triggers an automatic re-authentication: cookies are cleared,
    a fresh session is created and the homepage is requested to obtain new
    Akamai cookies before the original request is retried.
    """

    def __init__(self, transport: str = "auto", max_retries: int = 2) -> None:
        self.max_retries = max_retries
        self.transport = transport
        self._session: Any = None
        self._session_factory = self._select_factory(transport)
        self._new_session()

    def _select_factory(self, transport: str):
        if transport == "httpcloak":
            return _build_httpcloak_session
        if transport == "requests":
            return _build_requests_session
        try:
            import httpcloak  # noqa: F401

            return _build_httpcloak_session
        except ImportError:
            return _build_requests_session

    def _new_session(self) -> None:
        self._session = self._session_factory()

    def _reauthenticate(self) -> None:
        """Drop the stale session and obtain fresh anti-bot cookies."""
        try:
            self._session.close()
        except Exception:
            pass
        self._new_session()
        try:
            self._session.get(BASE_URL + "/", headers=BROWSER_HEADERS, timeout=30)
        except Exception:
            pass

    def _get(self, url: str, headers: Dict[str, str], params: Optional[Dict[str, Any]] = None) -> Any:
        """GET with automatic retry and re-authentication on 401/403."""
        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self._session.get(
                    url, headers=headers, params=params, timeout=45
                )
                if response.status_code == 200:
                    return response
                if response.status_code in (401, 403) and attempt < self.max_retries:
                    self._reauthenticate()
                    continue
                last_error = RuntimeError(
                    f"GET {url} returned HTTP {response.status_code}"
                )
            except Exception as exc:  # network / transport failure
                last_error = exc
                if attempt < self.max_retries:
                    self._reauthenticate()
                    continue
            break

        # Last resort: perform the request through the real browser via CDP.
        try:
            html = self._fetch_via_cdp(self._url_with_params(url, params))
            return _SimpleResponse(html)
        except Exception as cdp_exc:
            raise RuntimeError(
                f"All transports failed for {url}. Last error: {last_error}. "
                f"Playwright CDP fallback: {cdp_exc}"
            ) from cdp_exc

    @staticmethod
    def _url_with_params(url: str, params: Optional[Dict[str, Any]]) -> str:
        if not params:
            return url
        from urllib.parse import urlencode

        return url + ("&" if "?" in url else "?") + urlencode(params)

    @staticmethod
    def _fetch_via_cdp(url: str) -> str:
        """Fetch a page with a live Chrome profile through Playwright CDP."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(CDP_ENDPOINT)
            try:
                context = browser.contexts[0] if browser.contexts else browser.new_context()
                page = context.new_page()
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(2500)
                    return page.content()
                finally:
                    page.close()
            finally:
                browser.close()

    # -----------------------------------------------------------------
    # API endpoints
    # -----------------------------------------------------------------

    def fetch_search_page(self, query: str, page: int = 1) -> str:
        """GET ``/ara?q=<query>`` and return the raw server-rendered HTML."""
        params: Dict[str, Any] = {"q": query}
        if page > 1:
            params["page"] = page
        response = self._get(
            BASE_URL + SEARCH_PATH, headers=BROWSER_HEADERS, params=params
        )
        html = response.text
        if "MORIA.PRODUCTLIST" not in html:
            raise RuntimeError(
                "Search page did not contain product data (possibly blocked)"
            )
        return html

    def fetch_sponsored_brands(self, query: str, page: int = 1) -> List[Dict[str, Any]]:
        """GET the sponsored-brands listing API observed in the traffic.

        Usually returns an empty list for organic queries, but it is a real
        product-shaped JSON endpoint and is provided for completeness.
        """
        slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-") or "q"
        url = f"{SPONSORED_BRANDS_URL}/{slug}/pages"
        params = {
            "page": page,
            "productCount": 36,
            "q": query,
            "showFirst": "false",
            "showSize": 12,
        }
        response = self._get(url, headers=JSON_HEADERS, params=params)
        payload = response.json()
        return payload if isinstance(payload, list) else []

    # -----------------------------------------------------------------
    # Parsing / public API
    # -----------------------------------------------------------------

    @staticmethod
    def _unescape_js_json(raw: str) -> str:
        """Reverse the single escaping pass applied to the inline JSON."""
        out: List[str] = []
        i = 0
        while i < len(raw):
            if raw[i] == "\\" and i + 1 < len(raw):
                nxt = raw[i + 1]
                if nxt == '"':
                    out.append('"')
                    i += 2
                    continue
                if nxt == "\\":
                    out.append("\\")
                    i += 2
                    continue
            out.append(raw[i])
            i += 1
        return "".join(out)

    @classmethod
    def parse_search_page(cls, html: str) -> Dict[str, Any]:
        """Extract ``data`` from the embedded MORIA.PRODUCTLIST state."""
        match = _PRODUCTLIST_MARKER.search(html)
        if not match:
            raise ValueError("MORIA.PRODUCTLIST state not found in HTML")

        decoder = json.JSONDecoder()
        candidates = (
            html[match.end():],
            cls._unescape_js_json(html[match.end():]),
        )
        last_error: Optional[Exception] = None
        for candidate in candidates:
            try:
                state, _ = decoder.raw_decode(candidate)
                return state.get("data", state)
            except Exception as exc:
                last_error = exc
        raise ValueError(f"Could not decode embedded product JSON: {last_error}")

    @staticmethod
    def _default_variant(product: Dict[str, Any]) -> Dict[str, Any]:
        variants = product.get("variantList") or []
        if not variants:
            return {}
        return next((v for v in variants if v.get("isDefault")), variants[0])

    @classmethod
    def product_from_record(cls, record: Dict[str, Any]) -> Product:
        """Convert one embedded product record into a :class:`Product`."""
        variant = cls._default_variant(record)
        listing = variant.get("listing") or {}
        price_info = listing.get("priceInfo") or {}
        images = variant.get("images") or []
        image_link = images[0].get("link", "") if images else ""
        if image_link:
            image_link = image_link.replace("{size}", "222-222")
            if not image_link.endswith("/format:webp"):
                image_link += "/format:webp"

        url = variant.get("url") or ""
        product_url = BASE_URL + url if url.startswith("/") else url

        raw_price = price_info.get("price")
        try:
            price = float(raw_price) if raw_price is not None else 0.0
        except (TypeError, ValueError):
            price = 0.0

        raw_original = price_info.get("originalPrice")
        try:
            original = float(raw_original) if raw_original is not None else None
        except (TypeError, ValueError):
            original = None

        return Product(
            name=variant.get("name") or record.get("name", ""),
            price=price,
            image_url=image_link,
            product_url=product_url,
            sku=variant.get("sku", ""),
            product_id=record.get("productId", ""),
            brand=record.get("brand", ""),
            original_price=original,
            currency="TRY",
            rating=record.get("customerReviewRating"),
            review_count=record.get("customerReviewCount"),
            merchant=listing.get("merchantName", "") or "",
            extra={
                "main_category": (record.get("mainCategory") or {}).get("name", ""),
                "is_deep_link": product_url,
            },
        )

    def search_products(
        self, query: str, page: int = 1
    ) -> List[Product]:
        """Fetch one page of results and return parsed products."""
        html = self.fetch_search_page(query, page=page)
        data = self.parse_search_page(html)
        return [self.product_from_record(r) for r in data.get("products", [])]

    def search_all(
        self, query: str, max_pages: int = 1
    ) -> Iterator[Product]:
        """Iterate products across consecutive result pages."""
        for page in range(1, max_pages + 1):
            products = self.search_products(query, page=page)
            if not products:
                break
            yield from products


# ---------------------------------------------------------------------------
# Example usage
# ---------------------------------------------------------------------------


def main() -> None:
    client = HepsiburadaClient()
    products = client.search_products("iphone", page=1)
    print(f"Fetched {len(products)} products from Hepsiburada search\n")
    for product in products[:10]:
        print(f"- {product.name}")
        print(f"  Price : {product.price:,.2f} {product.currency}")
        print(f"  Image : {product.image_url}")
        print(f"  URL   : {product.product_url}\n")
    print("Full result as JSON:")
    print(json.dumps([p.to_dict() for p in products], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
