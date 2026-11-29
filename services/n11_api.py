"""n11.com product-search API client.

The n11 search results page (``GET /arama?q=...``) is server-side rendered and
embeds the complete result set in a ``window.model`` JSON blob. This client
replicates that single request, parses the embedded model, and also supports an
HTML fallback for the rendered ``a.product-item`` cards.

No login is required: search results are public. A Cloudflare ``__cf_bm`` bot
cookie is seeded from captured traffic and refreshed automatically from
``Set-Cookie`` responses by :class:`requests.Session`.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Iterator
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SEARCH_URL = "https://www.n11.com/arama"
PERSONAL_DATA_URL = "https://www.n11.com/rest/v1/getListingPersonalData"
SITE_ROOT = "https://www.n11.com"

USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
)

# Captured from the browser session; Cloudflare renews it on every response.
SEED_COOKIES: dict[str, str] = {
    "__cf_bm": (
        "gZoAcD8EKaGwDy5Sl3SvGo0n46yjKeono4Xx9Cujios-1795979959.9445424-"
        "1.0.1.1-HMZQjb8Oqn0YGiUs8REjs3PkLDtQVXOykUvyfKuv2m0FJz48EnswArwz"
        "mtm9eXI34p5ivc213RRP.9D1C6MNH3OwNxKPLpfG9Yf4AlMUehBr9a8YbshEBZxj.60qb7IT"
    ),
    "clientType": "Web",
}

BASE_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
              "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "accept-language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "cache-control": "no-cache",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

_BLOCK_MARKERS = ("Sorry, you have been blocked", "Attention Required! | Cloudflare",
                  "Just a moment...", "cf-challenge-running")


class N11BlockedError(RuntimeError):
    """Raised when Cloudflare serves a block/challenge page instead of results."""


@dataclass(frozen=True)
class Product:
    """One product from a search-results page."""

    name: str
    price: float | None
    price_str: str
    image_url: str
    product_url: str
    old_price: float | None = None
    old_price_str: str = ""
    product_id: str | None = None
    brand: str | None = None
    currency: str = "TRY"
    review_count: int | None = None
    free_shipping: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SearchResult:
    """Parsed search-results page."""

    query: str
    page: int
    products: tuple[Product, ...]
    total_count: int | None = None
    page_count: int | None = None
    items_per_page: int | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["products"] = [p.to_dict() for p in self.products]
        return d


def parse_price_tr(value: Any) -> float | None:
    """Convert a Turkish-formatted price (``"116.592 TL"``) to a float."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not value:
        return None
    text = str(value).strip()
    text = re.sub(r"[^\d,.]", "", text)
    if not text:
        return None
    # Turkish formatting: "." is the thousands separator, "," is the decimal.
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(".", "")
    try:
        return float(text)
    except ValueError:
        return None


def _extract_model(html: str) -> dict[str, Any]:
    """Read the ``window.model = {...}`` JSON object from the page HTML."""
    match = re.search(r"window\.model\s*=\s*", html)
    if not match:
        return {}
    try:
        obj, _ = json.JSONDecoder().raw_decode(html[match.end():])
    except (ValueError, json.JSONDecodeError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _clean_image_url(value: Any) -> str:
    """Return a usable http(s) image URL, skipping SVG placeholders."""
    if isinstance(value, list):
        for item in value:
            url = _clean_image_url(item)
            if url:
                return url
        return ""
    text = str(value or "").strip()
    if not text or text.startswith("data:"):
        return ""
    if "{0}" in text:
        text = text.format("640")
    return urljoin(SITE_ROOT, text)


def _product_from_model(item: dict[str, Any]) -> Product | None:
    name = str(item.get("title") or "").strip()
    raw_url = str(item.get("urlWithoutSellerShop") or item.get("url") or "").strip()
    if not name or not raw_url:
        return None
    if raw_url.startswith("/"):
        raw_url = urljoin(SITE_ROOT, raw_url)
    image_url = _clean_image_url(item.get("imageUrl") or item.get("imagePathList"))
    price_str = str(item.get("priceStr") or item.get("displayPriceStr") or "").strip()
    old_str = str(item.get("oldPrice") or "").strip()
    price = parse_price_tr(item.get("price") if item.get("price") is not None else price_str)
    old_price = parse_price_tr(old_str) if old_str else None
    if old_price is not None and price is not None and old_price <= price:
        old_price = None
    return Product(
        name=name,
        price=price,
        price_str=price_str,
        image_url=image_url,
        product_url=raw_url.split("?")[0],
        old_price=old_price,
        old_price_str=old_str,
        product_id=str(item["id"]) if item.get("id") is not None else None,
        brand=item.get("brand"),
        review_count=item.get("totalReviewCount") or item.get("reviewCount"),
        free_shipping=bool(item.get("isFreeShipping")),
    )


def _products_from_html(html: str) -> list[Product]:
    """Fallback parser for the rendered ``a.product-item`` cards."""
    soup = BeautifulSoup(html, "html.parser")
    products: list[Product] = []
    for card in soup.select("a.product-item"):
        title = card.select_one("h2.product-item-title")
        if not title:
            continue
        name = title.get_text(" ", strip=True)
        href = card.get("href") or ""
        product_url = urljoin(SITE_ROOT, href).split("?")[0]
        image = ""
        for img in card.select("img.listing-items-image"):
            candidate = img.get("src") or img.get("data-src") or ""
            image = _clean_image_url(candidate)
            if image:
                break
        current = card.select_one("h3.price-currency")
        old = card.select_one(".old-price .price")
        products.append(Product(
            name=name,
            price=parse_price_tr(current.get_text(strip=True)) if current else None,
            price_str=current.get_text(" ", strip=True) if current else "",
            image_url=image,
            product_url=product_url,
            old_price=parse_price_tr(old.get_text(strip=True)) if old else None,
            old_price_str=old.get_text(" ", strip=True) if old else "",
            product_id=card.get("data-prod-id"),
        ))
    return products


def parse_search_page(html: str, query: str, page: int) -> SearchResult:
    """Parse a captured search HTML document into a :class:`SearchResult`."""
    model = _extract_model(html)
    products: list[Product] = []
    seen: set[str] = set()
    for raw in model.get("searchResults") or []:
        product = _product_from_model(raw if isinstance(raw, dict) else {})
        if product and product.product_url not in seen:
            products.append(product)
            seen.add(product.product_url)
    if not products:
        for product in _products_from_html(html):
            if product.product_url not in seen:
                products.append(product)
                seen.add(product.product_url)

    pagination = model.get("pagination") or (model.get("data") or {}).get("pagination") or {}
    return SearchResult(
        query=query,
        page=int(pagination.get("currentPage") or page),
        products=tuple(products),
        total_count=pagination.get("totalCount") or model.get("totalCount"),
        page_count=pagination.get("pageCount"),
        items_per_page=pagination.get("itemsPerPage"),
    )


class N11Client:
    """Logged-out client for n11.com product search."""

    def __init__(self, timeout: int = 30, max_retries: int = 3) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers.update(BASE_HEADERS)
        self.session.headers["user-agent"] = USER_AGENTS[0]
        for key, value in SEED_COOKIES.items():
            self.session.cookies.set(key, value, domain=".n11.com")

    def _get(self, url: str, params: dict[str, Any] | None = None,
             json_response: bool = False) -> requests.Response:
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            self.session.headers["user-agent"] = USER_AGENTS[attempt % len(USER_AGENTS)]
            headers = JSON_HEADERS if json_response else None
            try:
                response = self.session.get(url, params=params, headers=headers,
                                            timeout=self.timeout)
                response.raise_for_status()
                if not json_response and any(m in response.text[:5000] for m in _BLOCK_MARKERS):
                    raise N11BlockedError("Cloudflare blocked the request")
                return response
            except (requests.RequestException, N11BlockedError) as exc:
                last_error = exc
                if attempt + 1 >= self.max_retries:
                    break
                self.session.cookies.clear()
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"GET {url} failed after {self.max_retries} attempts") from last_error

    def search(self, query: str, page: int = 1, **extra_params: Any) -> SearchResult:
        """Fetch and parse one page of search results for ``query``.

        n11 paginates with the ``pg`` query parameter (``page`` is ignored).
        """
        params: dict[str, Any] = {"q": query, "pg": page}
        params.update(extra_params)
        response = self._get(SEARCH_URL, params)
        return parse_search_page(response.text, query, page)

    def iter_pages(self, query: str, max_pages: int | None = None,
                   **extra_params: Any) -> Iterator[Product]:
        """Yield products across consecutive result pages."""
        page = 1
        while True:
            result = self.search(query, page=page, **extra_params)
            if not result.products:
                break
            yield from result.products
            if max_pages is not None and page >= max_pages:
                break
            if result.page_count and page >= result.page_count:
                break
            page += 1

    def get_listing_personal_data(self) -> dict[str, Any]:
        """Fetch the auxiliary personalization/config JSON used by the listing page."""
        response = self._get(PERSONAL_DATA_URL, {"hasDataLayerQ": "true"}, json_response=True)
        return response.json()


def main() -> None:
    client = N11Client()
    result = client.search("iphone")
    print(f"query={result.query!r} page={result.page} "
          f"total={result.total_count} pages={result.page_count} "
          f"returned={len(result.products)}")
    for product in result.products[:5]:
        print(f"- {product.name}\n  price={product.price_str} "
              f"({product.price})\n  image={product.image_url}\n  url={product.product_url}")
    print("\nFull JSON:")
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
