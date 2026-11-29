# PttAVM search API client

`api_client.py` fetches PttAVM product-search results with **name, price, image
URL and product URL**. It uses a plain `httpcloak` session with the browser
cookies captured during the recorded Chrome session, so it runs with no setup.

## APIs discovered

| Endpoint | Method | Purpose |
|---|---|---|
| `https://bff.pttavm.com/api/v1/search` | GET | Primary JSON search. Params: `query`, `size`, `anonymousId`, `page`, optional `sort` (`price_asc`, `price_desc`, `newest`, `best_seller`, `relevance`). Returns `products[]`, `totalCount`, `sortOptions`. |
| `https://www.pttavm.com/arama?q=...` | GET | Server-rendered search page. Contains a JSON-LD `ItemList` used as a fallback when the JSON API is blocked. |
| `https://bff.pttavm.com/api/v1/suggestions?query=...` | GET | Search autocomplete suggestions. |
| `https://api.pttavm.com/v2/eptnew/access-token` | POST | Session/token endpoint. Guests receive `access_token: null`; it refreshes `PHPSESSID`. |

## Authentication

Everything is hardcoded in the script:

- Cloudflare `cf_clearance`, `__cf_bm`, `cf_chl_rc_ni` cookies for both
  `bff.pttavm.com` and `www.pttavm.com` (Cloudflare scopes clearance per host).
- `pttavm`, `PHPSESSID`, `altay_anonymous_id`, `cf_chl_rc_ni` session cookies.
- `x-csrf-token`, `x-session-id`, `x-experiments` and `x-platform` headers.
- Chrome user agent matching the one used when the clearance was issued.

Plain `requests` is rejected by Cloudflare (HTTP 403), so `httpcloak` with the
`chrome-latest` preset is the primary transport; `requests` remains as a
fallback. If a request returns 401/403/429, `refresh_cloudflare_clearance()`
best-effort re-solves the Turnstile checkbox in a short-lived Playwright
Chromium session and replaces the stale cookies before retrying.

## Requirements

```
pip install httpcloak requests beautifulsoup4
pip install playwright && playwright install chromium   # optional, auto-refresh only
```

## Usage

```bash
python api_client.py
```

```python
from api_client import PttAvmClient

client = PttAvmClient()

# First page of results (name, price, image URL, product URL)
products = client.search_products("iphone", page=1, size=48)
for p in products[:5]:
    print(p.name, p.price_text, p.image_url, p.product_url)

# Pagination and sorting
cheap = client.search_products("iphone", page=2, sort="price_asc")
all_products = client.collect_products("iphone", pages=3)

# Other endpoints
print(client.suggestions("iphone"))
print(client.access_token())

# HTML fallback explicitly
print(client.search_page_html("iphone"))
```

`Product` fields: `id`, `name`, `price` (float), `price_text` (Turkish formatted,
e.g. `82.246,52 TL`), `currency`, `image_url`, `product_url`.

## Caveats

- `cf_clearance` is tied to the issuing IP and user agent. If the script is run
  from a different network, the automatic Playwright refresh is needed; if
  Playwright is unavailable the HTML fallback (whose cookie may still be valid)
  is tried.
- Cloudflare's managed challenge loads `brunhild.challenges.cloudflare.com`,
  which only has IPv6 DNS records here. During capture it was mapped to
  `104.18.95.41` in `C:\Windows\System32\drivers\etc\hosts`; the Playwright
  refresh needs that mapping (or working IPv6) to complete a new challenge.
- The JSON API and the server-rendered page rank results differently; the JSON
  API is the authoritative source used by this client.
- `price` prefers the discounted price; `price_text` is the site-displayed
  string. Some listings have no price (returns `None`).
- The API page size observed is 48; `totalCount` (2400 for `iphone`) is the
  searchable pool, while `actualTotalCount` is the whole catalogue.
- Guest sessions have no bearer token; the `access-token` call only maintains
  the session cookie.
