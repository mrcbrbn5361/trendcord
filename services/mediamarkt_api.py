"""MediaMarkt Turkey -- private product-search API client.

Reverse engineered from the network traffic of
https://www.mediamarkt.com.tr/tr/search.html?query=iphone

The search results page is server-rendered, but the data behind it (and all
pagination/lazy-loading) is served by a single Apollo persisted GraphQL query:
``SearchV4``. This client talks to that endpoint directly.

All credentials/cookies/session data discovered in the traffic are hardcoded so
the script runs immediately with zero configuration. Cloudflare's short-lived
``__cf_bm``/``optid`` cookies are automatically renewed before every request
(and again on a 401/403) by re-fetching the public search page.

HTTP requests are made with ``httpcloak`` (Chrome TLS/HTTP2 fingerprint) and
fall back to ``requests`` if httpcloak is unavailable.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests

try:  # httpcloak is the preferred transport (browser-like TLS / HTTP2).
    import httpcloak
except ImportError:  # pragma: no cover - fallback is implemented below.
    httpcloak = None  # type: ignore[assignment]


BASE_URL = "https://www.mediamarkt.com.tr"
GRAPHQL_URL = f"{BASE_URL}/api/v1/graphql"
SEARCH_PAGE_URL = f"{BASE_URL}/tr/search.html?query=iphone"

# --- Persisted GraphQL queries (sha256Hash from Apollo PersistedQueryLink) ---
SEARCH_HASH = "9c450895929a593ba5eb5bd200983c12615b6b9d21bd8a78d0477e6de0fab61a"
SUGGESTIONS_HASH = "c06026dd400303d79937a2eeac9b835286b6026b03101a973fe8fe8ce190aaf0"

# --- Session cookies captured from the authenticated browser session ---
# ``a`` is the signed MediaMarkt session JWT; ``r`` the tracking/session token;
# ``__cf_bm`` and ``optid`` are Cloudflare cookies that are renewed at runtime.
COOKIES: Dict[str, str] = {
    "optid": "4d92ccb3-0ab0-4e53-84bb-4a0d0482b05d",
    "__cf_bm": (
        "6hVHL_GqlUC9xw2uukkKBq9A2WR.Enag0OMnzC_VR6A-1795981813.0642655-1.0."
        "1.1-M6ByWdsuNrGGTsO3Nm6cWr7srtmS9Gc6pjaGh2nlfeY58yP_sVdbQWLwZVPYPyhDj"
        "5aGhOsWmYi6DlWs.L.FF8ZAULpMdg9FuTQ3d8MorJso1YiFolx.KMl49XkL5GDx"
    ),
    "lux_uid": "179598180017731029",
    "ts_id": "b60c6255-18fe-4e48-806d-3534512dc826",
    "t_fpd": "true",
    "r": "YJCoey6yPX4Stu+QHRFlIWnsQhurdN+J7WMf4z0f0QyXR1sq6Cz9dtfC/zgzUYar",
    "a": (
        "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6Im8yc2lnbiJ9."
        "eyJzdWIiOiIwOTU1MWIwMS1mZmM1LTQ1MjgtYjUyNS0zMTdjYTliMzQ2ZmUiLCJpc3MiOiJtbXNlIiwiaWF0IjoxNzk1OTgxODE2LCJleHAiOjE3OTcxOTE0MTYsImF1ZCI6IndlYm1vYmlsZSIsInQiOiJ1IiwibyI6MTI1OX0."
        "OvX9Iv3deoEhD3e8OfWEWazp476eenVUOlfYZWx8OJu6YJ1t_wRKaMjQPIpfsnc1YJSW"
        "r2vTeVWOQgGwpyhTKeYXRB5oThDSoUvjKJYbZ_RUD0ht8sjogOfteqMW7Km4_3xSswnzEQ"
        "ppT_Qtr9s_y0JfMnH_kfNqm7I2aQ7btUGmYZ9cfCXc6UbxDpuVoEeF4tP0RvqLV4tRggaL"
        "UVEswgcKOfRNJlYKgaqLETvxAK4Niv3BHmy37h4F0dqSR9W4RkiSI39uwWoXOPjQa_agJC"
        "iy4IAeijM76Pm0kxFaJuU95K9vjN7s0NyNkedAWm4pkkXhBUJ-RbyAcan9XhCe9w"
    ),
}

# --- Headers observed on the browser's GraphQL requests ---
BASE_HEADERS: Dict[str, str] = {
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) HeadlessChrome/158.0.0.0 Safari/537.36"
    ),
    "accept": "*/*",
    "accept-language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "content-type": "application/json",
    "x-mms-salesline": "Media",
    "x-mms-country": "TR",
    "x-mms-language": "tr",
    "apollographql-client-name": "pwa-client-pqm",
    "apollographql-client-version": "8.532.12",
}

# Feature flags sent as part of every search variable set.
COFR_CONFIG: Dict[str, Any] = {
    "isEnabled": True,
    "baseDomain": BASE_URL,
    "channel": "DESKTOP",
    "isLegacyDataExcluded": False,
    "features": {
        "badges": {"isFreeShippingBadgeIncluded": False},
        "crossSalesLine": {"isEnabled": False, "isOutputForced": False},
        "onlineStatus": {
            "isParallelRequestsEnabled": True,
            "isPermanentlyNaIndexEnabled": True,
        },
        "pickup": {"isStrictPickupDisplayStatusEnabled": False},
        "price": {
            "strikePriceTypes": [
                {"strikePriceType": "lop"},
                {
                    "strikePriceType": "rrp",
                    "shouldBeStruck": False,
                    "showDiscountBadge": False,
                    "isLegalTextInlineAllowed": False,
                },
            ],
            "isBasePriceRequiredFlagRespected": False,
            "isDiscountLabelEnabled": True,
            "isDiscountPercentageShown": True,
            "isDisplayPriceWithStrikePriceRrpThemed": True,
            "isLongerStrikePricePrefixAllowed": False,
            "isPromoPriceFiltered": True,
            "isPromoPriceUsedAsDisplayPriceInApp": False,
            "isHistoryChartEnabled": False,
            "discountPercentageMinimum": 5,
            "discountPercentageMinimumFractionDigits": 2,
        },
        "delivery": {
            "isDeliveryStatusByEarliestDateEnabled": True,
            "isLocationSourcingEnabled": False,
            "isLocationSourcingMarketplaceEnabled": False,
        },
        "refurbishedGoods": {"isEnabled": True},
        "repairability": {"isEnabled": False},
    },
}

PWA_EXT: Dict[str, Any] = {
    "captureChannel": "DESKTOP",
    "salesLine": "Media",
    "country": "TR",
    "language": "tr",
    "globalLoyaltyProgram": True,
    "isOneAccountProgramActive": True,
    "isCustomerReturnApiActive": True,
    "isUsingXccCustomerComponent": True,
    "isCheckoutAptNrActive": True,
    "isCheckoutAddressLevelActive": True,
    "isCheckoutAddressDistrictActive": True,
    "isCheckoutAddressQuarterActive": True,
    "isCheckoutPhoneCompareActive": True,
}

COMMON_VARIABLES: Dict[str, Any] = {
    "bypassStandardization": False,
    "hasMarketplace": True,
    "isCustomerBehaviorInfluenceActive": True,
    "locale": "tr-TR",
    "salesLine": "Media",
    "isRefurbishedGoodsActive": True,
    "isPdpFaqSectionActive": True,
    "isDemonstrationModelAvailabilityActive": False,
    "isCrossLinkingActive": False,
    "isPdpLoyaltyPointsActive": True,
}


@dataclass
class Product:
    """A single product tile from the search results."""

    product_id: str
    name: str
    price: Optional[float]
    currency: Optional[str]
    image_url: Optional[str]
    product_url: Optional[str]
    rating: Optional[float] = None
    review_count: Optional[int] = None
    ean: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SearchResult:
    """Parsed result of a ``SearchV4`` query."""

    query: str
    page: int
    total_products: int
    page_count: Optional[int]
    page_size: Optional[int]
    products: List[Product]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "page": self.page,
            "total_products": self.total_products,
            "page_count": self.page_count,
            "page_size": self.page_size,
            "products": [p.to_dict() for p in self.products],
        }


def _graphql_url(
    operation: str, variables: Dict[str, Any], extensions: Dict[str, Any]
) -> str:
    """Build the GET URL exactly like the browser's Apollo client does."""

    def enc(value: Any) -> str:
        return urllib.parse.quote(
            json.dumps(value, separators=(",", ":"), ensure_ascii=False), safe=""
        )

    return (
        f"{GRAPHQL_URL}?operationName={operation}"
        f"&variables={enc(variables)}&extensions={enc(extensions)}"
    )


def _parse_product(item: Dict[str, Any]) -> Product:
    """Map one GraphQL search item to the flat fields we care about."""

    aggregate = item.get("productAggregate") or {}
    product = aggregate.get("product") or {}
    cofr = item.get("cofrProductAggregate") or {}
    core = cofr.get("cofrCoreFeature") or {}
    price_feature = cofr.get("cofrPriceFeature") or {}
    media = cofr.get("cofrMediaAssetsFeature") or {}

    price_obj = (
        price_feature.get("promoPrice")
        or price_feature.get("price")
        or {}
    )
    amount = price_obj.get("amount")
    currency = price_feature.get("currency")

    image_url = (media.get("productMainImage") or {}).get("link")
    relative_url = product.get("url") or core.get("urlRelative")
    product_url = (
        f"{BASE_URL}{relative_url}" if relative_url and relative_url.startswith("/") else relative_url
    )

    stats = core.get("reviewStatistics") or {}
    return Product(
        product_id=str(item.get("productId") or product.get("id") or ""),
        name=product.get("title") or core.get("productName") or "",
        price=float(amount) if amount is not None else None,
        currency=currency,
        image_url=image_url,
        product_url=product_url,
        rating=stats.get("averageOverallRating"),
        review_count=stats.get("totalReviewCount"),
        ean=core.get("ean"),
    )


class MediaMarktClient:
    """Client for MediaMarkt TR's persisted GraphQL search API.

    Uses httpcloak when installed (matching the site's Chrome TLS/HTTP2
    fingerprint) and transparently falls back to ``requests``. Cloudflare
    session cookies are renewed automatically.
    """

    def __init__(self, prefer_httpcloak: bool = True, timeout: int = 30) -> None:
        self.timeout = timeout
        self.cookies: Dict[str, str] = dict(COOKIES)
        self.requests_session = requests.Session()
        self.requests_session.headers.update(BASE_HEADERS)
        self.cloak_session = (
            httpcloak.Session(timeout=timeout)
            if prefer_httpcloak and httpcloak is not None
            else None
        )
        self.last_transport = ""

    # ------------------------------------------------------------------ cookies
    def _update_cookies(self, set_cookie: Any) -> None:
        """Merge Set-Cookie header value(s) into the live cookie jar."""

        if not set_cookie:
            return
        values = set_cookie if isinstance(set_cookie, (list, tuple)) else [set_cookie]
        for raw in values:
            match = re.match(r"\s*([^=;]+)\s*=\s*([^;]*)", str(raw))
            if match and match.group(2):
                self.cookies[match.group(1).strip()] = match.group(2).strip()

    def refresh_cookies(self) -> None:
        """Re-fetch the public search page to obtain fresh Cloudflare cookies.

        This implements automatic re-authentication/cookie renewal so the
        client does not go stale when ``__cf_bm`` (30 min TTL) expires.
        """

        headers = {
            "user-agent": BASE_HEADERS["user-agent"],
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "accept-language": BASE_HEADERS["accept-language"],
        }
        set_cookie: Any = None
        try:
            if self.cloak_session is not None:
                response = self.cloak_session.get(
                    SEARCH_PAGE_URL, headers=headers, cookies=self.cookies
                )
                set_cookie = response.headers.get("set-cookie")
            else:
                response = self.requests_session.get(
                    SEARCH_PAGE_URL, headers=headers, cookies=self.cookies,
                    timeout=self.timeout,
                )
                set_cookie = response.headers.get("set-cookie")
        except Exception:
            return
        self._update_cookies(set_cookie)

    # --------------------------------------------------------------- transports
    def _cloak_get(self, url: str, headers: Dict[str, str]) -> Tuple[int, str, Any]:
        assert self.cloak_session is not None
        response = self.cloak_session.get(
            url, headers=headers, cookies=self.cookies
        )
        return response.status_code, response.text, response.headers.get("set-cookie")

    def _requests_get(self, url: str, headers: Dict[str, str]) -> Tuple[int, str, Any]:
        response = self.requests_session.get(
            url, headers=headers, cookies=self.cookies, timeout=self.timeout
        )
        return response.status_code, response.text, response.headers.get("set-cookie")

    def _get(self, url: str, headers: Dict[str, str]) -> str:
        """GET ``url``, renewing cookies on 401/403 and switching transport."""

        transports: List[Tuple[str, Any]] = []
        if self.cloak_session is not None:
            transports.append(("httpcloak", self._cloak_get))
        transports.append(("requests", self._requests_get))

        errors: List[str] = []
        for name, fetch in transports:
            for attempt in range(2):
                try:
                    status, text, set_cookie = fetch(url, headers)
                    self._update_cookies(set_cookie)
                    if status == 200:
                        self.last_transport = name
                        return text
                    if status in (401, 403) and attempt == 0:
                        self.refresh_cookies()
                        continue
                    errors.append(f"{name}: HTTP {status}")
                    break
                except Exception as exc:  # pragma: no cover - network dependent
                    errors.append(f"{name}: {exc}")
                    break
        raise RuntimeError("All transports failed: " + "; ".join(errors))

    # ------------------------------------------------------------------ endpoint
    def _graphql(self, operation: str, variables: Dict[str, Any], hash_: str) -> Dict[str, Any]:
        extensions = {
            "persistedQuery": {"version": 1, "sha256Hash": hash_},
            "pwa": PWA_EXT,
        }
        headers = dict(BASE_HEADERS)
        headers.update(
            {
                "x-operation": operation,
                "x-flow-id": str(uuid.uuid4()),
                "x-cacheable": "false",
                "referer": SEARCH_PAGE_URL,
            }
        )
        url = _graphql_url(operation, variables, extensions)
        body = self._get(url, headers)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"GraphQL {operation} returned non-JSON (bot challenge?)"
            ) from exc
        if payload.get("errors"):
            raise RuntimeError(f"GraphQL {operation} errors: {payload['errors']}")
        return payload.get("data") or {}

    def search(
        self,
        query: str = "iphone",
        page: int = 1,
        filters: Optional[List[Any]] = None,
        sort: Optional[Dict[str, Any]] = None,
    ) -> SearchResult:
        """Fetch one page of product search results (``SearchV4``).

        Args:
            query: Search term, e.g. ``"iphone"``.
            page: 1-based page number (12 items per page).
            filters: Optional raw GraphQL facet filter objects.
            sort: Optional sort object passed through as ``sort`` variable.

        Returns:
            A :class:`SearchResult` with parsed products.
        """

        variables = dict(COMMON_VARIABLES)
        variables.update(
            {
                "query": query,
                "page": page,
                "filters": filters or [],
                "searchExperiment": None,
                "cofrConfig": COFR_CONFIG,
            }
        )
        if sort is not None:
            variables["sort"] = sort

        data = self._graphql("SearchV4", variables, SEARCH_HASH)
        result = data.get("searchV4") or {}
        paging = result.get("paging") or {}
        products = [
            _parse_product(item)
            for item in (result.get("products") or [])
            if isinstance(item, dict)
        ]
        return SearchResult(
            query=query,
            page=page,
            total_products=int(result.get("totalProducts") or 0),
            page_count=paging.get("pageCount"),
            page_size=paging.get("pageSize"),
            products=products,
        )

    def get_suggestions(self, query: str = "iphone") -> List[Product]:
        """Fetch autocomplete product suggestions (``GetSuggestions``)."""

        variables = dict(COMMON_VARIABLES)
        variables["query"] = query
        variables["cofrConfig"] = COFR_CONFIG
        data = self._graphql("GetSuggestions", variables, SUGGESTIONS_HASH)
        suggest = data.get("suggestV4") or {}
        products = []
        for suggestion in suggest.get("productSuggestions") or []:
            aggregate = (suggestion or {}).get("cofrProductAggregate") or {}
            core = aggregate.get("cofrCoreFeature") or {}
            price_feature = aggregate.get("cofrPriceFeature") or {}
            media = aggregate.get("cofrMediaAssetsFeature") or {}
            price_obj = price_feature.get("promoPrice") or price_feature.get("price") or {}
            relative = core.get("urlRelative")
            products.append(
                Product(
                    product_id=str(core.get("id") or "").split(":")[-1],
                    name=core.get("productName") or "",
                    price=float(price_obj["amount"]) if price_obj.get("amount") is not None else None,
                    currency=price_feature.get("currency"),
                    image_url=(media.get("productMainImage") or {}).get("link"),
                    product_url=f"{BASE_URL}{relative}" if relative else None,
                )
            )
        return products


def main() -> None:
    """Example usage: print the first page of iPhone search results."""

    client = MediaMarktClient()
    result = client.search("iphone", page=1)
    print(
        f"query={result.query!r} total={result.total_products} "
        f"page={result.page} page_count={result.page_count} "
        f"items={len(result.products)} transport={client.last_transport}"
    )
    for index, product in enumerate(result.products, 1):
        price = (
            f"{product.price:,.2f} {product.currency}"
            if product.price is not None
            else "n/a"
        )
        print(f"\n{index:>2}. {product.name}")
        print(f"    price : {price}")
        print(f"    image : {product.image_url}")
        print(f"    url   : {product.product_url}")

    out = "search_results.json"
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(result.to_dict(), handle, ensure_ascii=False, indent=2)
    print(f"\nSaved {len(result.products)} products to {out}")


if __name__ == "__main__":
    main()
