"""Client for ÇiçekSepeti (ciceksepeti.com) product search results.

The search results page is a server-rendered Next.js document. There is no
public JSON API: all product data (name, price, image, URL) is embedded in the
HTML of GET /arama. This client fetches that document and parses the product
cards out of it.

Transport order:
  1. httpcloak  - Chrome TLS / HTTP2 fingerprint (preferred)
  2. requests   - plain HTTP client with a real (non-headless) Chrome UA
  3. Playwright - fetch through a real browser via CDP (last resort)

No authentication, cookies or API keys are required for public search data.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any, Iterator
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.ciceksepeti.com"
SEARCH_PATH = "/arama"

# A real desktop Chrome UA is essential: Cloudflare blocks "HeadlessChrome".
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)

HEADERS: dict[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

HTTPCLOAK_PRESETS = (
    "chrome-158-windows",
    "chrome-157-windows",
    "chrome-156-windows",
)

_TIMEOUT = 45
_PRICE_RE = re.compile(r"\d[\d.]*(?:,\d+)?")
_MARKER = "data-cs-product-box"


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #
@dataclass
class Product:
    """One product from a ÇiçekSepeti search results page."""

    name: str
    price: str | None
    price_value: float | None
    original_price: str | None
    image_url: str | None
    product_url: str
    product_id: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _parse_price(text: str | None) -> float | None:
    """Convert a Turkish price string ('63.999 TL') into a float."""
    if not text:
        return None
    match = _PRICE_RE.search(text)
    if not match:
        return None
    try:
        return float(match.group(0).replace(".", "").replace(",", "."))
    except ValueError:
        return None


def _text(card: Any, attr: str) -> str | None:
    """Read a data-cs-pb-* element's text from a product card."""
    el = card.select_one(f"[data-cs-pb-{attr}]")
    if el is None:
        return None
    value = el.get_text(" ", strip=True)
    return value or None


def _looks_like_results(html: str) -> bool:
    return _MARKER in html


# --------------------------------------------------------------------------- #
# Transports
# --------------------------------------------------------------------------- #
def _fetch_with_httpcloak(url: str) -> str | None:
    """Fetch the document with an impersonated Chrome TLS/HTTP2 fingerprint."""
    try:
        import httpcloak
    except ImportError:
        return None

    for preset in HTTPCLOAK_PRESETS:
        try:
            response = httpcloak.get(
                url,
                preset=preset,
                timeout=_TIMEOUT,
                headers=HEADERS,
            )
            html = response.text
            if response.status_code == 200 and _looks_like_results(html):
                return html
        except Exception:
            continue
    return None


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def _fetch_with_requests(url: str, session: requests.Session | None = None) -> str:
    """Fetch the document with ``requests``; raise for HTTP errors."""
    sess = session or _session()
    response = sess.get(url, timeout=_TIMEOUT)
    response.raise_for_status()
    html = response.text
    if not _looks_like_results(html):
        raise RuntimeError("search results markup missing (possibly blocked by Cloudflare)")
    return html


def _fetch_with_playwright(url: str) -> str | None:
    """Last resort: load the URL in a real browser and return page HTML."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=False)
            page = browser.new_page(user_agent=USER_AGENT, locale="tr-TR")
            page.goto(url, wait_until="domcontentloaded", timeout=_TIMEOUT * 1000)
            html = page.content()
            browser.close()
        return html if _looks_like_results(html) else None
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def fetch_search_html(
    query: str,
    page: int = 1,
    *,
    session: requests.Session | None = None,
    sort: str | None = None,
) -> str:
    """Fetch the raw HTML for one page of search results.

    Args:
        query: Search keyword, e.g. ``"iphone"``.
        page: 1-based page number.
        session: Optional ``requests.Session`` for connection reuse.
        sort: Optional site sort value (``2`` = price desc, ``3`` = price asc).

    Returns:
        The decoded HTML document.
    """
    params: dict[str, str] = {"query": query}
    if page > 1:
        params["page"] = str(page)
    if sort is not None:
        params["orderby"] = str(sort)

    url = urljoin(BASE_URL, SEARCH_PATH) + "?" + requests.compat.urlencode(params)

    html = _fetch_with_httpcloak(url)
    if html is not None:
        return html

    try:
        return _fetch_with_requests(url, session)
    except Exception:
        pass

    html = _fetch_with_playwright(url)
    if html is not None:
        return html

    raise RuntimeError(
        "All transports failed or were blocked for %r. Check network access to "
        "ciceksepeti.com." % url
    )


def parse_products(html: str) -> list[Product]:
    """Parse product cards from a ÇiçekSepeti search results document.

    The cards use stable data attributes:
      ``a[data-cs-product-box]``, ``[data-cs-pb-name]``,
      ``[data-cs-pb-price-text]``, ``[data-cs-pb-first-price-text]``,
      ``img[data-cs-pb-image]``.
    """
    soup = BeautifulSoup(html, "html.parser")
    products: list[Product] = []

    for card in soup.select("a[data-cs-product-box]"):
        href = card.get("href") or ""
        image = card.select_one("img[data-cs-pb-image]")
        name = _text(card, "name")

        price_text = _text(card, "price-text")
        first_price = _text(card, "first-price-text")

        # Some cards show a "Sepet Fiyatı" (basket price) instead of a plain
        # price. Keep the visible text and also expose a numeric value.
        products.append(
            Product(
                name=name or (image.get("alt") if image else None) or "",
                price=price_text,
                price_value=_parse_price(price_text),
                original_price=first_price,
                image_url=image.get("src") if image else None,
                product_url=urljoin(BASE_URL + "/", href.split("?", 1)[0]),
                product_id=card.get("data-product-id"),
            )
        )

    return products


def search(
    query: str = "iphone",
    page: int = 1,
    *,
    session: requests.Session | None = None,
    sort: str | None = None,
) -> list[Product]:
    """Search ÇiçekSepeti and return products with name, price, image and URL."""
    return parse_products(fetch_search_html(query, page, session=session, sort=sort))


def iter_pages(
    query: str,
    start_page: int = 1,
    max_pages: int = 3,
    *,
    session: requests.Session | None = None,
) -> Iterator[Product]:
    """Yield products from consecutive result pages."""
    for page in range(start_page, start_page + max_pages):
        yield from search(query, page, session=session)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="iphone")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--sort", choices=["2", "3"], default=None)
    args = parser.parse_args()

    products = search(args.query, page=args.page, sort=args.sort)
    print(json.dumps([p.to_dict() for p in products], ensure_ascii=False, indent=2))
    print(f"\n{len(products)} products for {args.query!r}, page {args.page}", file=sys.stderr)


if __name__ == "__main__":
    main()
