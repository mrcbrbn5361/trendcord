"""Client for Vatan Bilgisayar product search/listing results.

The search URL redirects to a server-rendered category page. Product data is
delivered as HTML; additional pages come from the Category/LoadMoreProducts
endpoint as HTML fragments. Both responses are parsed into Product records.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://www.vatanbilgisayar.com"
SEARCH_URL = f"{BASE_URL}/arama/iphone/"
LOAD_MORE_URL = f"{BASE_URL}/Category/LoadMoreProducts"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) HeadlessChrome/158.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS: dict[str, str] = {
    "user-agent": USER_AGENT,
    "accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,"
        "image/avif,image/webp,image/apng,*/*;q=0.8,"
        "application/signed-exchange;v=b3;q=0.7"
    ),
    "accept-language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "sec-ch-ua": '"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "upgrade-insecure-requests": "1",
}

XHR_HEADERS: dict[str, str] = {
    "accept": "*/*",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "x-requested-with": "XMLHttpRequest",
}

CAPTURED_COOKIES: dict[str, str] = {
    "_ga_5VWLM3S706": "GS2.1.s1795981500$o1$g0$t1795981500$j60$l0$h0",
    "_ga": "GA1.1.1705320299.1795981500",
    "_gcl_au": "1.1.1662915600.1795981501",
    "__obref": "9b255077-368a-486e-b5a7-47373add6c61",
    "_fbp": "fb.1.1795981502202.744774958225608606",
}


@dataclass(frozen=True)
class Product:
    """One product from a search results page."""

    name: str
    price: float | None
    image_url: str | None
    product_url: str
    list_price: float | None = None
    product_code: str | None = None
    rating: float | None = None
    page: int = 1


def build_session() -> requests.Session:
    """Create a session with the captured browser headers and cookies."""
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    for name, value in CAPTURED_COOKIES.items():
        session.cookies.set(name, value, domain=".vatanbilgisayar.com")
    retry = Retry(
        total=3,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def parse_price(text: str | None) -> float | None:
    """Convert a Turkish-formatted price such as '149.999 TL' to a number."""
    if not text:
        return None
    cleaned = text.strip().replace(".", "").replace(",", ".")
    digits = "".join(ch for ch in cleaned if ch.isdigit() or ch == ".")
    try:
        return float(digits) if digits else None
    except ValueError:
        return None


def parse_products(html: str, page: int = 1) -> list[Product]:
    """Extract name, price, image URL and product URL from listing HTML."""
    soup = BeautifulSoup(html, "html.parser")
    products: list[Product] = []
    for card in soup.select("div.product-list--list-page"):
        link = card.select_one("a.product-list-link")
        if link is None:
            continue
        href = link.get("href", "")
        if not href:
            continue

        name_node = card.select_one(".product-list__product-name h3")
        name = name_node.get_text(" ", strip=True) if name_node else ""

        image_node = card.select_one("img.lazyimg") or card.select_one("img.owl-lazy")
        image_url: str | None = None
        if image_node is not None:
            for attr in ("data-src", "src"):
                candidate = image_node.get(attr, "")
                if candidate and "placeHolder" not in candidate:
                    image_url = candidate if candidate.startswith("http") else BASE_URL + candidate
                    break

        web_price_node = card.select_one(".web-ozel-fiyat")
        list_price_node = card.select_one(".product-list__price")
        list_price = parse_price(list_price_node.get_text(strip=True)) if list_price_node else None
        price = parse_price(web_price_node.get_text(strip=True)) if web_price_node else list_price

        code_node = card.select_one(".product-list__product-code")
        rating_node = card.select_one(".product-card-bottom__score")
        rating_text = rating_node.get_text(strip=True) if rating_node else None
        rating = float(rating_text.replace(",", ".")) if rating_text else None

        products.append(
            Product(
                name=name,
                price=price,
                image_url=image_url,
                product_url=href if href.startswith("http") else BASE_URL + href,
                list_price=list_price,
                product_code=code_node.get_text(strip=True) if code_node else None,
                rating=rating,
                page=page,
            )
        )
    return products


def parse_total_pages(html: str) -> int:
    """Read the total page count exposed by the load-more button."""
    soup = BeautifulSoup(html, "html.parser")
    button = soup.select_one("#loadMoreBtn")
    if button is None:
        return 1
    try:
        return max(1, int(button.get("data-total-pages", 1)))
    except (TypeError, ValueError):
        return 1


def _request(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    referer: str | None = None,
) -> Any:
    """GET a URL, falling back to httpcloak when requests is blocked."""
    headers = dict(XHR_HEADERS) if params else {}
    if referer:
        headers["Referer"] = referer
    try:
        response = session.get(url, params=params, headers=headers, timeout=45)
        response.raise_for_status()
        return response
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 0
        if status not in (401, 403, 429):
            raise
        try:
            import httpcloak
        except ImportError:
            raise exc
        cloak_headers = {**DEFAULT_HEADERS, **headers}
        cloaked = httpcloak.get(url, params=params, headers=cloak_headers, timeout=45)
        if cloaked.status_code != 200:
            raise exc
        return cloaked


def _refresh_session(session: requests.Session, search_url: str) -> None:
    """Re-visit the search page to refresh cookies when a request is rejected."""
    session.get(search_url, timeout=45)
    for name, value in CAPTURED_COOKIES.items():
        session.cookies.set(name, value, domain=".vatanbilgisayar.com")


def fetch_search_page(
    session: requests.Session, url: str = SEARCH_URL
) -> tuple[str, str, int]:
    """Fetch a search URL and return (html, resolved_url, total_pages)."""
    try:
        response = _request(session, url)
    except requests.HTTPError:
        _refresh_session(session, url)
        response = _request(session, url)
    html = response.text
    resolved_url = str(getattr(response, "url", None) or url)
    return html, resolved_url, parse_total_pages(html)


def fetch_more_products(
    session: requests.Session, page: int, href: str
) -> list[Product]:
    """Fetch one additional page through Category/LoadMoreProducts."""
    params = {"page": page, "href": href}
    try:
        response = _request(session, LOAD_MORE_URL, params=params, referer=href)
    except requests.HTTPError:
        _refresh_session(session, href)
        response = _request(session, LOAD_MORE_URL, params=params, referer=href)
    return parse_products(response.text, page)


def search_products(
    url: str = SEARCH_URL,
    max_pages: int | None = None,
    session: requests.Session | None = None,
) -> list[Product]:
    """Return products from the search results page and its extra pages."""
    session = session or build_session()
    html, resolved_url, total_pages = fetch_search_page(session, url)
    products = parse_products(html, page=1)
    last_page = total_pages if max_pages is None else min(max_pages, total_pages)
    for page in range(2, last_page + 1):
        products.extend(fetch_more_products(session, page, resolved_url))
    return products


def search_by_query(query: str, max_pages: int | None = None) -> list[Product]:
    """Search by keyword using the site's /arama/ route."""
    url = f"{BASE_URL}/arama/{quote(query.strip().replace(' ', '-').lower())}/"
    return search_products(url=url, max_pages=max_pages)


def main() -> None:
    """Example usage: fetch every page and print the results as JSON."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        products = search_products(SEARCH_URL)
    except requests.RequestException as exc:
        print(f"Request failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(json.dumps([asdict(product) for product in products], ensure_ascii=False, indent=2))
    print(f"Fetched {len(products)} products", file=sys.stderr)


if __name__ == "__main__":
    main()
