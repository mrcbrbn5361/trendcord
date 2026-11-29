#!/usr/bin/env python3
"""PttAVM product-search API client.

Primary endpoint: ``GET https://bff.pttavm.com/api/v1/search`` which returns
JSON products (name, price, image and product URL).  A server-rendered HTML
fallback (``GET https://www.pttavm.com/arama``) parses the page's JSON-LD
``ItemList`` when the JSON API is unavailable.

All cookies/tokens observed during the recorded browser session are
hardcoded, so no configuration is required.  Cloudflare-protected requests are
made with httpcloak (Chrome TLS/HTTP2 fingerprint); plain ``requests`` is a
fallback when httpcloak is not installed.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any, Dict, Iterable, List, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

try:
    import httpcloak
except ImportError:  # pragma: no cover - optional dependency
    httpcloak = None  # type: ignore[assignment]

import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
ACCEPT_LANGUAGE = "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"

SEARCH_API = "https://bff.pttavm.com/api/v1/search"
SUGGESTIONS_API = "https://bff.pttavm.com/api/v1/suggestions"
ACCESS_TOKEN_API = "https://api.pttavm.com/v2/eptnew/access-token"
SEARCH_PAGE = "https://www.pttavm.com/arama"

ANONYMOUS_ID = "1c3c5fec-b095-4fc2-a45c-2a62c30bb0ab"
CSRF_TOKEN = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJkYXRhIjp7ImtleSI6Ik1qdW02QXV0UE9kaEgy"
    "WUw0TFVsT1VDY1VuWm1yMFhxbG5vZ3owc1k2YTVDbk93RGxNemhNdmc0NFdLOHdBOHg0eE85b1Zu"
    "YURMaENyaEtNTWZOclpvYlF3T2Z1NWtjeXlyYkZCNFE2QW1zV1Z1V0s5d3hHSHBNZyJ9fQ."
    "ETCTxBR5exUN1DF1YcKa5H4j7kQIst1WucH1VESqNH8"
)
SESSION_ID = "0672199a-f007-413a-b664-791dd48a8aab"

# Cloudflare-scoped cookies captured from a solved Turnstile challenge.
BFF_COOKIES: Dict[str, str] = {
    "altay_anonymous_id": ANONYMOUS_ID,
    "PHPSESSID": "74058931c89c95ef029577c0e2",
    "cf_clearance": (
        "Clrc8xWIrVOaMWb03C8pTNfY-R0O_WEDWXgy2xNIpAaLYPIcyql_dNrqc2ajG2AmyE4LI7ggjIm"
        "LwtHCI8BW7Ifp1LK6aZKzcIsAV6EjsrVv2lL_ekVAGLtpnlKT2UJMdAyjKMu8OIL3v7FwP0y39g"
        "yuup1g5pPZFa0RjJwpOGKHHLjvGoDT7O6j7jTfYim_CnLeCUK7Rz7fg2rGBg1dIe4SGJ0emOTm_"
        "SQKGQT-A4iaw60vxyx1pfpBv1TOZ1sJN0xqBRDkhmL3mSKwsvTas-tcLK7eh9UsuvvXC1-DTRfyu"
        "1K5X6tex4MXK8wdBXJwQoMAVcybJ3qJ8mteJFwh6Qw_8QevHsVbztvc2pkxfAy01wehDa4BRzUAx"
        "op_tQvRxyeUHrR8_ZJBxzfPw3pswg0YxESL_G-mZ2ymjhdEy-yn80_wStTSPH7uyEJMgZEzGIOYL"
        "j0tFPFzY7YALGrK"
    ),
    "__cf_bm": (
        "AKZIKBI0YSnbStUqdcDhLspVHuiNoXBk8np5GdEeWlA-1795981321.8781192-1.0.1.1-"
        "NpcutMf74MN54aEunwV4l.nv0WZc.usEtMpT4fedWrfKhyga5KHsb5vFdwqxmC.OZZ_.OlixPJIn"
        "YYYZZEsMjY_.BoJGxhcF0sQc1srDGuPvh0lZAXgrUpPqNMiAVTj8"
    ),
    "cf_chl_rc_ni": "1",
}

WWW_COOKIES: Dict[str, str] = {
    "pttavm": (
        "4bb3a3d8cd8fd11b5060f8863adf0eb7471eb577d86b28e7832dd0411c98643c7756dd4d"
    ),
    "cf_clearance": (
        "CsPzrdQ3sp-M1-MQVa_AKmOR4qwe4VX15YprZYq80tuGZz9YPJZ6F7EDHVECG5Id_PBNSx6TpLn"
        "C75A0vksqFv7x-18nOpdggOdox7BJEZL3Zp8I6viDEEjmp023AqziG3X5lxgb63rzaT03rHCY4s3"
        "ulb9WsTPzeqTXvhZC_D1O7CWYcPF9vFF3uYDvkn4JbPsFs4OYldj_v-20iba_pQVMwF1ITV7R-SUt"
        "oRq99TikX4iW7joiX7KqNSZgMCAWDleaZRLFK_Wf2O0ZCxE8J264on3JeXS9y_m300fqQaRkaQ5rL"
        "MsiZp9F6Pt1hgv2YI2_9y2tzZ_P9H74L3zh0RH8esd6iTH4qeCkkKYhp5P4bQHabcIkxg3-c21xc4"
        "uylZVmoe5xop5XWONgUVXVA7tnt7wMtgHtlFAbwMY2a_tA3HudCRa-Cw"
    ),
    "cf_chl_rc_ni": "3",
    "__cf_bm": (
        "w_oZezm9SLdtax0HME5778dOCmsWfLZRdoVDAf62mdI-1795981051.9722416-1.0.1.1-"
        "EcQar4js0vRzUiv1mZ0.0rQFl1ZDFaMI38C6K0kzELqNAIYuLqYhNwJ4fvfOuVl.NW73GwBwlGbd"
        "U0F30IuLZJmsIOf35UTX3OmJsLpDG0h5qgrZbKqJAICyNTvHkITV"
    ),
}


@dataclass(frozen=True)
class Product:
    """One product returned by a PttAVM search."""

    id: Optional[int]
    name: str
    price: Optional[float]
    price_text: Optional[str]
    currency: str
    image_url: Optional[str]
    product_url: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ApiError(RuntimeError):
    """Raised when no supported transport can reach a PttAVM endpoint."""


class PttAvmClient:
    """Client for PttAVM search endpoints with browser-grade request cloaking."""

    def __init__(self, timeout: int = 30) -> None:
        self.timeout = timeout
        self._cloak_session = (
            httpcloak.Session(preset="chrome-latest") if httpcloak else None
        )
        self._requests_session = requests.Session()
        self._requests_session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept-Language": ACCEPT_LANGUAGE,
            }
        )
        self._refreshed_at = 0.0

    # ------------------------------------------------------------------
    # transport
    # ------------------------------------------------------------------
    @staticmethod
    def _json_headers(referer: str) -> Dict[str, str]:
        return {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": ACCEPT_LANGUAGE,
            "Referer": referer,
            "Origin": "https://www.pttavm.com",
            "x-csrf-token": CSRF_TOKEN,
            "x-experiments": "W10=",
            "x-session-id": SESSION_ID,
        }

    @staticmethod
    def _html_headers() -> Dict[str, str]:
        return {
            "User-Agent": USER_AGENT,
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": ACCEPT_LANGUAGE,
            "Upgrade-Insecure-Requests": "1",
            "Cache-Control": "max-age=0",
        }

    def _get(
        self,
        url: str,
        params: Dict[str, Any],
        headers: Dict[str, str],
        cookies: Dict[str, str],
    ) -> Any:
        """GET with httpcloak first, requests second, browser refresh on 403."""
        last_error: Optional[Exception] = None
        for attempt in (1, 2):
            response = None
            if self._cloak_session is not None:
                try:
                    response = self._cloak_session.get(
                        url,
                        params=params,
                        headers=headers,
                        cookies=dict(cookies),
                        timeout=self.timeout,
                    )
                except Exception as exc:  # pragma: no cover - network dependent
                    last_error = exc
            if response is None or getattr(response, "status_code", 0) in (403, 429):
                try:
                    response = self._requests_session.get(
                        url,
                        params=params,
                        headers=headers,
                        cookies=dict(cookies),
                        timeout=self.timeout,
                    )
                except Exception as exc:  # pragma: no cover - network dependent
                    last_error = exc
            if response is None:
                break
            status = getattr(response, "status_code", 0)
            if status == 200:
                return response
            if status in (401, 403, 429) and attempt == 1:
                # Re-authenticate: solve the Cloudflare Turnstile challenge in a
                # browser and replace the stale cf_clearance cookies.
                refreshed = self.refresh_cloudflare_clearance()
                if refreshed:
                    cookies = (
                        dict(BFF_COOKIES)
                        if "bff.pttavm.com" in url
                        else dict(WWW_COOKIES)
                    )
                    continue
            last_error = ApiError(f"HTTP {status} from {url}")
        raise ApiError(str(last_error) if last_error else f"request failed: {url}")

    def refresh_cloudflare_clearance(self) -> bool:
        """Best-effort re-authentication when a cf_clearance cookie goes stale.

        Launches a short-lived Chromium session, hides the automation markers,
        solves the visible Turnstile checkbox and stores the renewed cookies in
        the hardcoded cookie dictionaries.  Returns True on success.
        """
        if time.time() - self._refreshed_at < 30:
            return False
        self._refreshed_at = time.time()
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:  # pragma: no cover - optional dependency
            return False

        init_script = """
        Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        if (!window.chrome) window.chrome = {runtime: {}};
        Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
        Object.defineProperty(navigator, 'languages',
            {get: () => ['tr-TR', 'tr', 'en-US', 'en']});
        """
        targets = [
            (
                f"{SEARCH_API}?query=iphone&size=1&page=1&anonymousId={ANONYMOUS_ID}",
                BFF_COOKIES,
                "bff.pttavm.com",
            ),
            (f"{SEARCH_PAGE}?q=iphone", WWW_COOKIES, "www.pttavm.com"),
        ]
        solved_any = False
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                context = browser.new_context(
                    user_agent=USER_AGENT, locale="tr-TR", viewport={"width": 1280, "height": 720}
                )
                context.add_init_script(init_script)
                page = context.new_page()
                for url, cookie_store, domain in targets:
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=45000)
                        for _ in range(3):
                            checkbox = page.locator(
                                'iframe[src*="challenges.cloudflare.com"] '
                                'input[type="checkbox"]'
                            )
                            if checkbox.count() == 0:
                                break
                            checkbox.first.click(timeout=5000)
                            page.wait_for_timeout(2500)
                        for cookie in context.cookies():
                            if cookie["name"] in {
                                "cf_clearance", "__cf_bm", "cf_chl_rc_ni", "pttavm", "PHPSESSID"
                            } and domain.endswith(cookie["domain"].lstrip(".")):
                                cookie_store[cookie["name"]] = cookie["value"]
                                solved_any = True
                    except Exception:
                        continue
                browser.close()
        except Exception:
            return False
        return solved_any

    # ------------------------------------------------------------------
    # endpoints
    # ------------------------------------------------------------------
    def search(
        self,
        query: str,
        page: int = 1,
        size: int = 48,
        sort: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Call ``GET /api/v1/search`` and return the raw JSON payload."""
        params: Dict[str, Any] = {
            "query": query,
            "size": size,
            "anonymousId": ANONYMOUS_ID,
            "page": page,
        }
        if sort:
            params["sort"] = sort
        response = self._get(
            SEARCH_API, params, self._json_headers("https://www.pttavm.com/"), BFF_COOKIES
        )
        data = response.json()
        if not isinstance(data, dict) or "products" not in data:
            raise ApiError(f"unexpected search response: {str(data)[:200]}")
        return data

    def suggestions(self, query: str) -> Dict[str, Any]:
        """Call ``GET /api/v1/suggestions`` (search autocomplete)."""
        response = self._get(
            SUGGESTIONS_API,
            {"query": query},
            self._json_headers("https://www.pttavm.com/"),
            BFF_COOKIES,
        )
        return response.json()

    def access_token(self) -> Dict[str, Any]:
        """Call ``POST /v2/eptnew/access-token`` to renew the guest/guest token.

        Guest sessions legitimately receive ``access_token: null``; the call
        still refreshes the PHPSESSID cookie used by the other APIs.
        """
        headers = self._json_headers("https://www.pttavm.com/")
        headers["x-platform"] = "web"
        try:
            if self._cloak_session is not None:
                response = self._cloak_session.post(
                    ACCESS_TOKEN_API,
                    headers=headers,
                    cookies=dict(BFF_COOKIES),
                    timeout=self.timeout,
                )
            else:
                response = self._requests_session.post(
                    ACCESS_TOKEN_API,
                    headers=headers,
                    cookies=dict(BFF_COOKIES),
                    timeout=self.timeout,
                )
            return response.json()
        except Exception as exc:
            raise ApiError(f"access-token request failed: {exc}") from exc

    def search_page_html(self, query: str, page: int = 1) -> List[Product]:
        """Fallback: parse JSON-LD products from the server-rendered search page."""
        params = {"q": query}
        if page > 1:
            params["page"] = page
        response = self._get(SEARCH_PAGE, params, self._html_headers(), WWW_COOKIES)
        soup = BeautifulSoup(response.text, "html.parser")
        script = soup.find("script", {"type": "application/ld+json"})
        if script is None or not script.string:
            raise ApiError("no JSON-LD product list found in search page")
        payload = json.loads(script.string)
        products: List[Product] = []
        for entry in payload.get("itemListElement", []):
            item = entry.get("item", {})
            offer = item.get("offers", {})
            products.append(
                Product(
                    id=_product_id_from_url(item.get("url")),
                    name=item.get("name", ""),
                    price=_to_float(offer.get("price")),
                    price_text=offer.get("price"),
                    currency=offer.get("priceCurrency", "TRY"),
                    image_url=item.get("image"),
                    product_url=item.get("url", ""),
                )
            )
        return products

    # ------------------------------------------------------------------
    # high-level helpers
    # ------------------------------------------------------------------
    def search_products(
        self,
        query: str,
        page: int = 1,
        size: int = 48,
        sort: Optional[str] = None,
        use_html_fallback: bool = True,
    ) -> List[Product]:
        """Return normalized products (name, price, image URL, product URL)."""
        try:
            return parse_search_products(self.search(query, page, size, sort))
        except ApiError:
            if not use_html_fallback:
                raise
            return self.search_page_html(query, page)

    def collect_products(
        self,
        query: str,
        pages: int = 1,
        size: int = 48,
        sort: Optional[str] = None,
    ) -> List[Product]:
        """Collect products across several result pages."""
        results: List[Product] = []
        for page in range(1, pages + 1):
            results.extend(self.search_products(query, page, size, sort))
            time.sleep(0.4)
        return results


def _to_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _product_id_from_url(url: Optional[str]) -> Optional[int]:
    if not url:
        return None
    tail = url.rsplit("-p-", 1)[-1]
    return int(tail) if tail.isdigit() else None


def parse_search_products(payload: Dict[str, Any]) -> List[Product]:
    """Normalize the JSON search response into a list of :class:`Product`."""
    products: List[Product] = []
    for raw in payload.get("products", []):
        info = raw.get("priceInfo") or {}
        images = raw.get("images") or []
        products.append(
            Product(
                id=raw.get("id"),
                name=raw.get("name", ""),
                price=_to_float(
                    info.get("discountedPrice")
                    if info.get("discountedPrice") is not None
                    else info.get("regularPrice")
                ),
                price_text=(
                    info.get("discountedPriceText")
                    or info.get("regularPriceText")
                    or raw.get("original_price")
                ),
                currency=info.get("currency", "TL"),
                image_url=raw.get("image") or (images[0] if images else None),
                product_url=raw.get("url", ""),
            )
        )
    return products


def main() -> None:
    client = PttAvmClient()
    query = "iphone"
    data = client.search(query, page=1, size=48)
    print(f"Query: {query!r} | total results: {data.get('totalCount')}")
    products: Iterable[Product] = parse_search_products(data)
    for index, product in enumerate(products, 1):
        print(
            f"{index:2}. {product.name}\n"
            f"    price: {product.price_text} ({product.price}) {product.currency}\n"
            f"    image: {product.image_url}\n"
            f"    url:   {product.product_url}"
        )
        if index >= 10:
            break


if __name__ == "__main__":
    main()
