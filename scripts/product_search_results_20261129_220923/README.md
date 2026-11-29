# Hepsiburada Product Search API Client

`api_client.py` fetches product search results (name, price, image URL, product URL)
from Hepsiburada's search results page, based on real browser network traffic
captured at `https://www.hepsiburada.com/ara?q=iphone`.

## Run

```bash
python api_client.py
```

No environment variables, config files or manual setup are needed. It prints
the first 10 products and the full result set as JSON.

```python
from api_client import HepsiburadaClient

client = HepsiburadaClient()

# One page (36 products by default)
products = client.search_products("iphone", page=1)
for p in products:
    print(p.name, p.price, p.image_url, p.product_url)

# Multiple pages (page size is 36, 175 results for "iphone" at capture time)
for p in client.search_all("iphone", max_pages=3):
    print(p.name)

# The sponsored-brands JSON API seen in the traffic
print(client.fetch_sponsored_brands("iphone"))
```

## APIs discovered in the traffic

| Endpoint | Purpose | Used by client |
| --- | --- | --- |
| `GET https://www.hepsiburada.com/ara?q=<query>[&page=N]` | Server-rendered search results. The product list is embedded in an inline `window.MORIA.PRODUCTLIST... 'STATE': {...}` script (~2.5 MB HTML). Contains `productId`, `variantList[].name`, `listing.priceInfo.price`, `images[].link`, `url`, ratings, merchant, facets and pagination. | **Yes — primary data source** |
| `GET https://hepsiads-gw.hepsiburada.com/sponsored-brands/v2/display/api/v1/<slug>/pages?page=1&productCount=36&q=<query>&showFirst=false&showSize=12` | Sponsored product cards (returned `[]` for this query). CORS-restricted to `www.hepsiburada.com`. | Yes (`fetch_sponsored_brands`) |
| `POST https://htm1..htm10.hepsiburada.com/api/v1/s/desktop/r6t2x` | `@hb/leo-js` web-vitals/telemetry beacons (CLS, page views). | No — not product data |
| `POST https://hba1..hba10.hepsiburada.com/api/l8k3q`, `/api/d4p1n`, `/api/x5w9h`, `/api/f2y3m`, `/api/j9z6r`, `/api/b7c8l`, `/api/r6t2x` | `@hb/hbus` analytics (`WebVitals`, page/session events). | No — not product data |
| `POST https://shipping-external.hepsiburada.com/duedateapi/querymodel/withtext/v3` | Delivery-date estimates per product. | No — not needed for the mission |

## Authentication / bot detection

* No login or bearer token is required for search data. There is no sign-in or
  token-refresh flow in the search traffic.
* The site is protected by **Akamai Bot Manager**. A first request from a
  headless browser or plain `requests` returns **403** with an
  `HBBlockandCaptcha.html` page. Two things mattered in the capture:
  1. A normal Chrome `User-Agent` (not `HeadlessChrome`).
  2. A genuine browser TLS/HTTP2 fingerprint — the anti-bot cookie pair
     (`_abck`, `bm_sz`) alone was **not** enough for `requests`.
* The client therefore uses **`httpcloak`** with the `chrome-latest-windows`
  preset as the primary transport; it obtained HTTP 200 and the full product
  HTML in testing. The Akamai cookies captured from the browser are hardcoded
  in `BROWSER_COOKIES` for the `requests` fallback, and the session's cookie
  jar handles cookie renewal automatically.
* Any 401/403 triggers automatic re-authentication: the stale session is
  closed, a fresh session is created, the homepage is fetched to collect new
  anti-bot cookies, and the request is retried (up to 2 times).
* Emergency fallback: if both HTTP transports fail, the page is fetched
  through a live Chrome via Playwright CDP at `http://127.0.0.1:9222`. This
  requires Chrome started with remote debugging enabled.

## Dependencies

* `httpcloak>=1.7.4` (primary; `pip install httpcloak`)
* `requests` (fallback)
* `playwright` (last-resort CDP fallback)

## Caveats

* Prices are in Turkish lira (`TRY`, field `currency`). `price` is numeric;
  `original_price` is the pre-discount price when present.
* The image template uses a `{size}` placeholder; the client substitutes
  `222-222` and appends `/format:webp`, matching the URLs the page requested.
* `product_url` is absolute; the API returns paths relative to
  `https://www.hepsiburada.com`.
* The search page is SSR HTML, not a pure JSON API — parsing depends on the
  `window.MORIA.PRODUCTLIST` inline script. If Hepsiburada changes that
  component name or state format, `parse_search_page` must be updated.
* `fetch_sponsored_brands` returned an empty list during capture; sponsored
  placements may be absent or require additional targeting parameters.
* Product count, prices and merchant names are dynamic and will differ from
  the capture. The client reads live data on every call.
* The telemetry beacons are intentionally not replicated — they do not carry
  product data and replaying them would only pollute analytics.
