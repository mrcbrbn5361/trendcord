#!/usr/bin/env python3
"""Client for Teknosa product search results.

Two public endpoints are used, neither requires an account:

1. ``GET https://teknosa-api-v2.wawlabs.com/search?q=<query>``
   The JSON search API used by Teknosa's own search box. It returns every
   matching product (name, sale price, image and product URL) in one response.
   This is the primary endpoint and works with plain ``requests``.

2. ``GET https://www.teknosa.com/arama/?s=<query>&page=<n>``
   The server-rendered search results page. Its ``schemaJSONPlp`` JSON-LD block
   contains the same four fields. Plain ``requests`` is blocked by Cloudflare
   here, so this fallback uses ``httpcloak`` with a Chrome TLS/HTTP2 preset.

Run ``python api_client.py`` for an example search.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Any, Iterable
from urllib.parse import urljoin

import requests

try:  # optional: only needed for the HTML fallback
    import httpcloak
except ImportError:  # pragma: no cover - depends on the local environment
    httpcloak = None

SEARCH_API_URL = "https://teknosa-api-v2.wawlabs.com/search"
SEARCH_PAGE_URL = "https://www.teknosa.com/arama/"
CLOAK_PRESET = "chrome-158-windows"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
ACCEPT_LANGUAGE = "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"

# The only cookies observed in the browser traffic were Cloudflare bot
# cookies (__cf_bm, cf_clearance, _cfuvid) and anonymous storefront cookies
# (JSESSIONID, ROUTE, RMAUserID, mnuid). They are bound to a TLS fingerprint,
# IP and short expiry, so hardcoding them would break the client; both
# endpoints are public and work without them.

_PRICE_RE = re.compile(r"-?\d+(?:\.\d+)?")
_JSONLD_RE = re.compile(
    r'<script id="schemaJSONPlp" type="application/ld\+json"[^>]*>(.*?)</script>',
    re.S | re.I,
)
_TOTAL_PAGES_RE = re.compile(
    r'class="paging-total-pages"\s+value="(\d+)"', re.I
)
_NEXT_RE = re.compile(r'<link rel="next" href="([^"]+)"', re.I)


class SearchError(RuntimeError):
    """Raised when a search request fails or returns an unusable response."""


@dataclass(frozen=True)
class Product:
    """A single product from a Teknosa search result."""

    name: str
    price: float | None
    image_url: str
    product_url: str
    currency: str | None = None
    product_id: str | None = None
    brand: str | None = None
    seller: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_price(value: Any) -> tuple[float | None, str | None]:
    """Extract a number and currency from values like ``'189099.00 TRY'``."""
    if isinstance(value, (int, float)):
        return float(value), None
    if not isinstance(value, str):
        return None, None
    match = _PRICE_RE.search(value.replace(",", "."))
    if not match:
        return None, None
    currency_match = re.search(r"\b([A-Z]{3})\b", value)
    return float(match.group(0)), currency_match.group(1) if currency_match else None


class TeknosaClient:
    """Search Teknosa products with connection reuse and error handling."""

    def __init__(self, timeout: int = 60, retries: int = 2) -> None:
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": ACCEPT_LANGUAGE,
            }
        )
        self._cloak = None

    def close(self) -> None:
        self.session.close()
        if self._cloak is not None:
            self._cloak.close()
            self._cloak = None

    def __enter__(self) -> "TeknosaClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # -- endpoint 1: JSON search API ------------------------------------

    def search_api(
        self, query: str, limit: int | None = None
    ) -> list[Product]:
        """Search through the public Wawlabs JSON search API.

        Do not pass ``field_list``: the site's autocomplete uses
        ``field_list=id`` for redirects, which strips all product details.
        """
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string")

        params = {"q": query.strip()}
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                response = self.session.get(
                    SEARCH_API_URL, params=params, timeout=self.timeout
                )
                response.raise_for_status()
                payload = response.json()
                results = payload.get("res") or []
                products = [
                    self._product_from_api(row)
                    for row in results
                    if isinstance(row, dict)
                ]
                return products[:limit] if limit is not None else products
            except (requests.RequestException, ValueError, KeyError) as exc:
                last_error = exc
                if attempt < self.retries:
                    time.sleep(0.5 * (attempt + 1))
        raise SearchError(f"Search API request failed: {last_error}")

    @staticmethod
    def _product_from_api(row: dict[str, Any]) -> Product:
        price, currency = _parse_price(
            row.get("Sale_Price_txt_tr") or row.get("Price_txt_tr")
        )
        list_price, list_currency = _parse_price(row.get("Price_txt_tr"))
        return Product(
            name=str(row.get("Title_txt_tr") or row.get("title") or "").strip(),
            price=price if price is not None else list_price,
            image_url=str(row.get("Image_txt_tr") or row.get("image") or ""),
            product_url=str(row.get("Link_txt_tr") or row.get("link") or ""),
            currency=currency or list_currency,
            product_id=str(row.get("id") or "") or None,
            brand=row.get("Brand_txt_tr") or row.get("brand"),
            seller=row.get("seller_name"),
        )

    # -- endpoint 2: server-rendered search page (Cloudflare protected) --

    def _cloak_session(self) -> Any:
        if httpcloak is None:
            raise SearchError(
                "httpcloak is required for the HTML fallback: pip install httpcloak"
            )
        if self._cloak is None:
            self._cloak = httpcloak.Session(
                preset=CLOAK_PRESET, timeout=self.timeout
            )
        return self._cloak

    def search_page(
        self, query: str, page: int = 0, limit: int | None = None
    ) -> list[Product]:
        """Fetch one page of the rendered search results via httpcloak.

        Parses the ``schemaJSONPlp`` JSON-LD block, which has name, price,
        image and a relative product URL for each product.
        """
        if page < 0:
            raise ValueError("page must be >= 0")
        params: dict[str, Any] = {"s": query.strip()}
        if page:
            params["page"] = page
        cloaked = self._cloak_session()
        response = cloaked.get(SEARCH_PAGE_URL, params=params, timeout=self.timeout)
        if response.status_code != 200:
            raise SearchError(
                f"Search page returned HTTP {response.status_code} "
                "(Cloudflare may have blocked this fingerprint/IP)"
            )
        match = _JSONLD_RE.search(response.text)
        if not match:
            raise SearchError("No schemaJSONPlp product data found in the page")
        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise SearchError(f"Invalid JSON-LD in search page: {exc}") from exc

        products = [
            self._product_from_jsonld(entry["item"], response.url)
            for entry in data.get("itemListElement", [])
            if isinstance(entry, dict) and entry.get("item", {}).get("@type") == "Product"
        ]
        return products[:limit] if limit is not None else products

    @staticmethod
    def _product_from_jsonld(item: dict[str, Any], page_url: str) -> Product:
        offer = item.get("offers") or {}
        price, currency = _parse_price(offer.get("price"))
        return Product(
            name=str(item.get("name") or "").strip(),
            price=price,
            image_url=str(item.get("image") or ""),
            product_url=urljoin(page_url, str(item.get("url") or "")),
            currency=currency or offer.get("priceCurrency"),
            product_id=item.get("url", "").rstrip("/").split("-p-")[-1] or None,
            brand=item.get("brand"),
        )

    def page_count(self, query: str) -> int | None:
        """Return the number of pages announced by the search page, if any."""
        cloaked = self._cloak_session()
        response = cloaked.get(
            SEARCH_PAGE_URL, params={"s": query.strip()}, timeout=self.timeout
        )
        total_match = _TOTAL_PAGES_RE.search(response.text)
        if total_match:
            return int(total_match.group(1)) + 1
        match = _NEXT_RE.search(response.text)
        if not match:
            return None
        next_url = match.group(1).replace("&amp;", "&")
        page_match = re.search(r"[?&]page=(\d+)", next_url)
        return int(page_match.group(1)) + 1 if page_match else None

    # -- convenience ----------------------------------------------------

    def search(self, query: str, limit: int | None = None) -> list[Product]:
        """Search with the JSON API, falling back to the rendered page."""
        try:
            return self.search_api(query, limit=limit)
        except SearchError:
            return self.search_page(query, page=0, limit=limit)

    def search_all_pages(
        self, query: str, max_pages: int = 58
    ) -> Iterable[Product]:
        """Yield products from every page of the rendered search results."""
        pages = min(self.page_count(query) or 1, max_pages)
        for page in range(pages):
            yield from self.search_page(query, page=page)


def main() -> None:
    query = "iphone"
    with TeknosaClient() as client:
        products = client.search(query, limit=5)
        print(f"{len(products)} products for {query!r}")
        for product in products:
            price = (
                f"{product.price:.2f} {product.currency or 'TRY'}"
                if product.price is not None
                else "n/a"
            )
            print(f"- {product.name}\n  {price}\n  {product.image_url}\n  {product.product_url}")


if __name__ == "__main__":
    main()
