# Trendyol search API client

`api_client.py` fetches Trendyol product search results — **name, price, image URL
and product URL** — from the public storefront search API used by the
`https://www.trendyol.com/sr?q=iphone` results page.

## Discovered endpoints

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `https://apigw.trendyol.com/discovery-sfint-search-service/api/search/v1/products/` | GET | Product search results (paginated JSON) |
| `https://apigw.trendyol.com/discovery-sfint-search-service/api/search/v1/aggregations` | GET | Filter aggregations (brands/categories/prices) |
| `https://www.trendyol.com/sr?q=…` | GET | Server-rendered page; contains the same products in `window["__single-search-result__PROPS"]` (fallback) |
| `/api/search/v1/color-variants`, `/api/social-proof/v1`, `…/api/stamps/` | GET/POST | Card decoration only; not required for the mission |

Representative captured request:

```
GET /discovery-sfint-search-service/api/search/v1/products/
    ?q=iphone&pathModel=sr&pi=2&offsetParameters=Product_36
    &initialSearchText=iphone&searchStrategy=DEFAULT&isTyPlusIncluded=false
    &storefrontId=1&countryCode=TR&language=tr&channelId=1
Host: apigw.trendyol.com
Accept: application/json
Origin: https://www.trendyol.com
x-web-req-host: www.trendyol.com
x-web-req-source: single-search-result
```

A `sst` parameter controls sorting (`SCORE`, `PRICE_BY_ASC`, `PRICE_BY_DESC`,
`MOST_RECENT`, `BEST_SELLER`, `MOST_FAVOURITE`, `MOST_RATED`). Page 1 uses 36
products; later pages send `offsetParameters=Product_<36*(page-1)>`.

## Authentication

**None required.** The session is anonymous. The page shows "Giriş Yap" (log
in); no login, token refresh, OAuth or API-key flow exists in the traffic.
The cookies seen in the requests (`platform`, `storefrontId`, `countryCode`,
`language`, `anonUserId`, `csrf-secret`, Cloudflare `_cfuvid`/`__cflb`,
analytics IDs) are all anonymous/session-decoration cookies. They are
hardcoded in `OBSERVED_COOKIES` for fidelity, but the API returns identical
data with no cookies at all. If one goes stale and a request is blocked, the
transport drops the jar, reloads the anonymous search page and retries.

## Usage

```bash
python api_client.py                      # first page for "iphone"
python api_client.py -q "samsung" -p 3    # 3 pages
python api_client.py --sort price_asc --json
```

```python
from api_client import TrendyolClient, search_products

result = search_products("iphone", page=1, page_size=10)
for product in result.products:
    print(product.name, product.price_text, product.image_url, product.product_url)

client = TrendyolClient()
for product in client.iter_products("iphone", max_pages=2):
    print(product.to_dict())

filters = client.aggregations("iphone")
```

`Product` fields: `id`, `name`, `brand`, `price` (numeric TRY), `price_text`
(e.g. `"57.399 TL"`), `currency`, `image_url`, `product_url`, `rating`,
`rating_count`, `free_cargo`.

## Bot protection / fallbacks

- The results page itself can return a Cloudflare 1020 block (`Sorry, you have
  been blocked`) for a plain/headless browser fingerprint. Using a normal
  desktop Chrome user-agent clears it in a real browser. The
  `apigw.trendyol.com` JSON API is **not** blocked from plain `requests`
  (verified: HTTP 200, 194 KB response), so the client normally never hits
  the HTML page. The SSR-HTML fallback therefore needs `--cdp-endpoint`
  pointing at a real Chrome session if it is ever used.
- Transport order is `requests` → optional `httpcloak` (when installed) →
  browser fetch through Playwright CDP (pass `--cdp-endpoint`, e.g.
  `http://127.0.0.1:9222`) → server-rendered HTML parsing.
- `httpcloak` is not installed in this environment and was not needed.
- No HAR recording step was involved in this capture.

## Caveats

- `total` is a coarse value (e.g. `100000`) and does not reflect a finite
  result count; stop paginating when a page returns fewer items than
  `page_size`.
- Prices are in Turkish lira and `price_text` uses Turkish thousand
  separators. Product URLs are relative in the API and are expanded to
  absolute URLs by the client.
- Sorting by price returns many phone accessories, not just phones — the API
  matches the literal query tokens.
- The API is undocumented and may change without notice.
