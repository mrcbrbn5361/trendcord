#!/usr/bin/env python3
"""Trendyol product search API client.

Reverse engineered from ``https://www.trendyol.com/sr?q=iphone``.

The search page is server-rendered, but the very same product objects are
exposed as clean JSON by the public storefront search API that the page itself
uses for its infinite-scroll pagination.  No login, API key or bearer token is
involved: the search endpoints are anonymous.

Generated: 2026-11-29
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any, Iterator

import requests

# --------------------------------------------------------------------------- #
# Constants captured from the browser traffic
# --------------------------------------------------------------------------- #

API_BASE = (
    "https://apigw.trendyol.com/discovery-sfint-search-service/api/search/v1"
)
PRODUCTS_ENDPOINT = f"{API_BASE}/products/"
AGGREGATIONS_ENDPOINT = f"{API_BASE}/aggregations"
SEARCH_PAGE_URL = "https://www.trendyol.com/sr"
SITE_ORIGIN = "https://www.trendyol.com"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# These headers were sent by the real page when it fetched page 2 of the
# results.  None of them carry credentials; they only identify the caller.
DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Content-Type": "application/json",
    "Origin": SITE_ORIGIN,
    "Referer": f"{SEARCH_PAGE_URL}?q=iphone",
    "x-web-req-host": "www.trendyol.com",
    "x-web-req-source": "single-search-result",
    "x-web-req-originalurl": "/sr?q=iphone",
    "baggage": (
        "ty.kbt.name=ViewSearchResult,ty.platform=Web,"
        "ty.business_unit=Core%20Commerce,ty.channel=TR,"
        "com.trendyol.observability.business_transaction.name=ViewSearchResult,"
        "ty.source.service.name=Web%20Shell%20Core,"
        "ty.source.deployment.environment=production,"
        "ty.source.service.version=dc855ce3,"
        "ty.source.client.path=%2F%3Alanguage(%5Ba-z%5D%7B2%7D),"
        "ty.source.service.type=client"
    ),
}

# Anonymous cookies observed in the traffic.  They are NOT authentication:
# the API returns the same data without any cookies at all.  They are applied
# anyway so requests looks exactly like the browser.  If a cookie gets stale
# and triggers a block, _Transport drops the cookie jar and retries.
OBSERVED_COOKIES: dict[str, str] = {
    "platform": "web",
    "AZ_SELECTED": "false",
    "storefrontId": "1",
    "countryCode": "TR",
    "language": "tr",
    "anonUserId": "7a68de75-7097-43ae-99a0-13160c7eeb94",
    "csrf-secret": "5u89cTrSpsUr7LrVBv0fab9K",
}

STOREFRONT_PARAMS: dict[str, Any] = {
    "storefrontId": 1,
    "countryCode": "TR",
    "language": "tr",
    "channelId": 1,
}

# Values of the `sst` parameter seen in `data._links.sort` on the page.
SORT_OPTIONS: dict[str, str] = {
    "recommended": "SCORE",
    "score": "SCORE",
    "price_asc": "PRICE_BY_ASC",
    "price_desc": "PRICE_BY_DESC",
    "newest": "MOST_RECENT",
    "best_seller": "BEST_SELLER",
    "most_favourite": "MOST_FAVOURITE",
    "most_rated": "MOST_RATED",
}

SSR_PROPS_RE = re.compile(
    r'window\["__single-search-result__PROPS"\]\s*=\s*'
)


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #


class TrendyolError(RuntimeError):
    """Base class for client errors."""


class TransportError(TrendyolError):
    """The HTTP request failed (including Cloudflare blocks)."""


class ParseError(TrendyolError):
    """The response did not contain the expected product payload."""


# --------------------------------------------------------------------------- #
# Transport (requests -> optional httpcloak -> optional browser CDP)
# --------------------------------------------------------------------------- #


class _Transport:
    """Small HTTP wrapper with bot-block fallbacks and cookie self-healing."""

    def __init__(
        self,
        *,
        cdp_endpoint: str | None = None,
        prefer_httpcloak: bool = True,
        timeout: float = 30.0,
    ) -> None:
        self.timeout = timeout
        self.cdp_endpoint = cdp_endpoint
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self.session.cookies.update(OBSERVED_COOKIES)
        self.prefer_httpcloak = prefer_httpcloak
        self._httpcloak = None
        if prefer_httpcloak:
            try:  # pragma: no cover - optional third-party library
                import httpcloak  # type: ignore[import-not-found]

                self._httpcloak = httpcloak
            except ImportError:
                self._httpcloak = None

    @staticmethod
    def _blocked(response: requests.Response) -> bool:
        return response.status_code in (401, 403, 429, 503)

    def _reset_anonymous_session(self) -> None:
        """Re-establish the anonymous session, mirroring a fresh page load."""
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self.session.cookies.update(OBSERVED_COOKIES)
        try:
            self.session.get(
                f"{SEARCH_PAGE_URL}?q=iphone", timeout=self.timeout
            )
        except requests.RequestException:
            pass

    def _get_with_requests(
        self, url: str, params: dict[str, Any] | None, headers: dict[str, str]
    ) -> requests.Response:
        response = self.session.get(
            url, params=params, headers=headers, timeout=self.timeout
        )
        if self._blocked(response):
            self._reset_anonymous_session()
            response = self.session.get(
                url, params=params, headers=headers, timeout=self.timeout
            )
        return response

    def _get_with_httpcloak(
        self, url: str, params: dict[str, Any] | None, headers: dict[str, str]
    ) -> requests.Response | None:  # pragma: no cover - optional dependency
        """Best-effort adapter for the optional httpcloak package."""
        if self._httpcloak is None:
            return None
        target = requests.Request("GET", url, params=params).prepare().url
        for call in (
            lambda: self._httpcloak.get(target, headers=headers),
            lambda: self._httpcloak.request("GET", target, headers=headers),
        ):
            try:
                candidate = call()
            except Exception:
                continue
            if candidate is not None and getattr(candidate, "status_code", 0) == 200:
                return candidate  # type: ignore[return-value]
        return None

    def _get_with_cdp(
        self, url: str, params: dict[str, Any] | None, headers: dict[str, str]
    ) -> str | None:  # pragma: no cover - fallback only
        """Fetch through an already-running Chrome over CDP."""
        if not self.cdp_endpoint:
            return None
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return None
        target = requests.Request("GET", url, params=params).prepare().url
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(self.cdp_endpoint)
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()
            result = page.evaluate(
                """async ([url, headers]) => {
                    const r = await fetch(url, {headers, credentials: 'include'});
                    return {status: r.status, body: await r.text()};
                }""",
                [target, headers],
            )
            browser.close()
        if result["status"] == 200:
            return str(result["body"])
        return None

    def get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        """GET a JSON document, walking the available transport fallbacks."""
        headers = dict(DEFAULT_HEADERS)
        response = self._get_with_requests(url, params, headers)
        if not self._blocked(response):
            response.raise_for_status()
            return response.json()

        cloaked = self._get_with_httpcloak(url, params, headers)
        if cloaked is not None:
            return cloaked.json()

        body = self._get_with_cdp(url, params, headers)
        if body is not None:
            return json.loads(body)

        raise TransportError(
            f"{url} returned HTTP {response.status_code} "
            "(Cloudflare/bot protection); no fallback succeeded"
        )

    def get_text(self, url: str, params: dict[str, Any]) -> str:
        """GET the server-rendered search page as HTML."""
        headers = dict(DEFAULT_HEADERS)
        headers["Accept"] = "text/html,application/xhtml+xml,*/*;q=0.8"
        response = self._get_with_requests(url, params, headers)
        if not self._blocked(response):
            response.raise_for_status()
            return response.text

        cloaked = self._get_with_httpcloak(url, params, headers)
        if cloaked is not None:
            return cloaked.text

        body = self._get_with_cdp(url, params, headers)
        if body is not None:
            return body

        raise TransportError(
            f"{url} returned HTTP {response.status_code}; no fallback succeeded"
        )


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Product:
    """One product card from Trendyol search results."""

    id: int
    name: str
    brand: str
    price: float | None
    price_text: str
    currency: str
    image_url: str
    product_url: str
    rating: float | None = None
    rating_count: int = 0
    free_cargo: bool = False

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "Product":
        price = raw.get("price") or {}
        rating = raw.get("ratingScore") or {}
        relative_url = raw.get("url") or ""
        product_url = (
            relative_url
            if relative_url.startswith("http")
            else f"{SITE_ORIGIN}{relative_url}"
        )
        amount_text = str(price.get("currentText") or "")
        currency = str(price.get("currency") or "TL")
        current = price.get("current")
        try:
            amount = float(current) if current is not None else None
        except (TypeError, ValueError):
            amount = None
        return cls(
            id=int(raw.get("id") or raw.get("contentId") or 0),
            name=str(raw.get("name") or ""),
            brand=str(raw.get("brand") or ""),
            price=amount,
            price_text=(f"{amount_text} {currency}").strip() or str(
                (raw.get("singlePrice") or {}).get("salePrice") or ""
            ),
            currency=currency,
            image_url=str(raw.get("image") or ""),
            product_url=product_url,
            rating=float(rating["averageRating"])
            if rating.get("averageRating") is not None
            else None,
            rating_count=int(rating.get("totalCount") or 0),
            free_cargo=bool(raw.get("freeCargo")),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SearchResult:
    """One page of product search results."""

    query: str
    page: int
    products: tuple[Product, ...]
    total: int
    currency: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "page": self.page,
            "total": self.total,
            "currency": self.currency,
            "products": [p.to_dict() for p in self.products],
        }


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def _product_params(
    query: str,
    page: int,
    page_size: int,
    sort: str | None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "q": query,
        "pathModel": "sr",
        "pi": page,
        "pageSize": page_size,
        "initialSearchText": query,
        "searchStrategy": "DEFAULT",
        "isTyPlusIncluded": "false",
        "promotionSearch": "false",
        "stickyShellNavigation": "true",
        "isDynamicRenderingAgent": "false",
        "subPathStrategy": "no-subpath",
        **STOREFRONT_PARAMS,
    }
    if page > 1:
        params["offsetParameters"] = f"Product_{(page - 1) * page_size}"
    if sort:
        params["sst"] = SORT_OPTIONS.get(sort.lower(), sort.upper())
    return params


def _parse_result(payload: dict[str, Any], query: str, page: int) -> SearchResult:
    raw_products = payload.get("products")
    if not isinstance(raw_products, list):
        raise ParseError("response has no 'products' array")
    return SearchResult(
        query=query,
        page=page,
        products=tuple(Product.from_api(item) for item in raw_products),
        total=int(payload.get("total") or 0),
        currency=str(payload.get("currency") or "TL"),
    )


def parse_embedded_search_props(html: str, page: int = 1) -> dict[str, Any]:
    """Extract the SSR JSON blob embedded in the search page HTML."""
    match = SSR_PROPS_RE.search(html)
    if not match:
        raise ParseError("embedded __single-search-result__PROPS not found")
    try:
        value, _ = json.JSONDecoder().raw_decode(html, match.end())
    except json.JSONDecodeError as exc:
        raise ParseError(f"could not decode embedded props: {exc}") from exc
    return value


class TrendyolClient:
    """Convenience wrapper around the Trendyol storefront search endpoints."""

    def __init__(
        self,
        *,
        cdp_endpoint: str | None = None,
        prefer_httpcloak: bool = True,
        timeout: float = 30.0,
    ) -> None:
        self.transport = _Transport(
            cdp_endpoint=cdp_endpoint,
            prefer_httpcloak=prefer_httpcloak,
            timeout=timeout,
        )

    def search(
        self,
        query: str = "iphone",
        *,
        page: int = 1,
        page_size: int = 36,
        sort: str | None = None,
    ) -> SearchResult:
        """Fetch one page of product search results.

        Args:
            query: Free-text search term (e.g. ``"iphone"``).
            page: 1-based page index.
            page_size: Number of products per page (the site uses 36).
            sort: One of the keys in :data:`SORT_OPTIONS`, or a raw ``sst``.
        """
        params = _product_params(query, page, page_size, sort)
        try:
            payload = self.transport.get_json(PRODUCTS_ENDPOINT, params)
        except TransportError:
            # Last resort: the search page carries the first 36 products in
            # a server-rendered JSON blob when pagination is not requested.
            if page != 1:
                raise
            html = self.transport.get_text(
                SEARCH_PAGE_URL, {"q": query, **STOREFRONT_PARAMS}
            )
            props = parse_embedded_search_props(html, page)
            payload = dict(props.get("data") or {})
        return _parse_result(payload, query, page)

    def iter_products(
        self,
        query: str = "iphone",
        *,
        max_pages: int = 3,
        page_size: int = 36,
        sort: str | None = None,
    ) -> Iterator[Product]:
        """Yield products across consecutive pages."""
        for page in range(1, max_pages + 1):
            result = self.search(
                query, page=page, page_size=page_size, sort=sort
            )
            yield from result.products
            if len(result.products) < page_size:
                break

    def aggregations(self, query: str = "iphone") -> dict[str, Any]:
        """Fetch filter aggregations (brands, categories, prices, ...)."""
        params = {
            "q": query,
            "pathModel": "sr",
            **STOREFRONT_PARAMS,
        }
        return self.transport.get_json(AGGREGATIONS_ENDPOINT, params)


def search_products(
    query: str = "iphone",
    *,
    page: int = 1,
    page_size: int = 36,
    sort: str | None = None,
) -> SearchResult:
    """Module-level shortcut: fetch a single search-results page."""
    return TrendyolClient().search(
        query, page=page, page_size=page_size, sort=sort
    )


# --------------------------------------------------------------------------- #
# CLI / example usage
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-q", "--query", default="iphone")
    parser.add_argument("-p", "--pages", type=int, default=1)
    parser.add_argument("--page-size", type=int, default=36)
    parser.add_argument("--sort", choices=sorted(SORT_OPTIONS))
    parser.add_argument("--json", action="store_true", help="emit raw JSON")
    parser.add_argument(
        "--cdp-endpoint",
        default=None,
        help="optional Chrome CDP endpoint used only if requests is blocked",
    )
    args = parser.parse_args(argv)

    client = TrendyolClient(cdp_endpoint=args.cdp_endpoint)
    try:
        results = [
            client.search(
                args.query,
                page=page,
                page_size=args.page_size,
                sort=args.sort,
            )
            for page in range(1, args.pages + 1)
        ]
    except TrendyolError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        payload = [result.to_dict() for result in results]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    count = 0
    for result in results:
        print(
            f"# {result.query!r} - page {result.page} "
            f"({len(result.products)} of {result.total} results)"
        )
        for product in result.products:
            count += 1
            print(f"{count:3}. {product.name}")
            print(f"     price : {product.price_text}")
            print(f"     image : {product.image_url}")
            print(f"     url   : {product.product_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
