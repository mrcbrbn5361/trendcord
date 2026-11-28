"""Akakçe uyumluluk katmanı (best-effort, public HTML).

Akakçe ürün sayfaları JavaScript ağırlıklı olduğundan tam parse garanti edilmez;
bu modül kategori/ürün adı, en ucuz fiyat ve mümkünse satıcı tekliflerini çıkarır.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

import httpx


USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _safe_float(val):
    try:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return float(val)
        s = str(val).strip().replace(".", "").replace(",", ".")
        m = re.search(r"(\d+(?:\.\d+)?)", s)
        return float(m.group(1)) if m else None
    except Exception:
        return None


def _extract_jsonld_offers(html: str) -> list[dict]:
    offers = []
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html or "", re.I | re.S):
        raw = m.group(1).strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            # Product may be nested in @graph
            candidates = [item]
            if isinstance(item.get("@graph"), list):
                candidates.extend([x for x in item["@graph"] if isinstance(x, dict)])
            for obj in candidates:
                off = obj.get("offers")
                if off is None:
                    continue
                off_list = off if isinstance(off, list) else [off]
                for o in off_list:
                    if not isinstance(o, dict):
                        continue
                    seller = o.get("seller")
                    seller_name = ""
                    if isinstance(seller, dict):
                        seller_name = str(seller.get("name") or "").strip()
                    elif isinstance(seller, str):
                        seller_name = seller.strip()
                    price = _safe_float(o.get("price") or o.get("lowPrice") or o.get("highPrice"))
                    url = str(o.get("url") or "").strip()
                    if price is None and not seller_name:
                        continue
                    offers.append({
                        "seller_name": seller_name[:200],
                        "price": price,
                        "currency": str(o.get("priceCurrency") or "TRY"),
                        "url": url[:1000],
                        "availability": str(o.get("availability") or "")[:120],
                        "source": "jsonld",
                    })
    # dedupe by seller+price+url
    seen = set()
    uniq = []
    for o in offers:
        k = (o.get("seller_name"), o.get("price"), o.get("url"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(o)
    return uniq


def _extract_html_offers(html: str) -> list[dict]:
    """Best-effort: Akakçe ürün sayfası satıcı satırlarından teklif çıkarır."""
    offers = []
    # Common pattern: seller name links/blocks near price text
    # Try to capture rows with TL prices and nearby store names.
    row_patterns = [
        r'<tr[^>]*>(.*?)</tr>',
        r'<li[^>]*class="[^"]*(?:seller|offer|merchant)[^"]*"[^>]*>(.*?)</li>',
        r'<div[^>]*class="[^"]*(?:seller|offer|merchant)[^"]*"[^>]*>(.*?)</div>',
    ]
    seen = set()
    for pat in row_patterns:
        for m in re.finditer(pat, html or "", re.I | re.S):
            block = m.group(1)
            price_m = re.search(r'([\d\.]+,\d{2})\s*TL', block)
            if not price_m:
                continue
            price = _safe_float(price_m.group(1) + " TL")
            if price is None:
                continue
            # seller name: first meaningful anchor/img alt/text
            seller_name = ""
            am = re.search(r'<a[^>]*>(.*?)</a>', block, re.I | re.S)
            if am:
                seller_name = re.sub(r'<[^>]+>', '', am.group(1)).strip()
            if not seller_name:
                im = re.search(r'alt="([^"]+)"', block, re.I)
                if im:
                    seller_name = im.group(1).strip()
            seller_name = re.sub(r'\s+', ' ', seller_name)[:200]
            href_m = re.search(r'href="([^"]+)"', block, re.I)
            url = urljoin("https://www.akakce.com", href_m.group(1).strip()) if href_m else ""
            k = (seller_name, price, url)
            if k in seen:
                continue
            seen.add(k)
            if seller_name or price:
                offers.append({"seller_name": seller_name, "price": price, "currency": "TRY", "url": url[:1000], "source": "html"})
        if offers:
            break
    return offers


def parse_akakce_product(html: str) -> dict:
    html = html or ""
    name = ""
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    if m:
        name = re.sub(r"<[^>]+>", "", m.group(1)).strip()
    if not name:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        if m:
            name = re.sub(r"\s*\|.*$", "", m.group(1)).strip()

    offers = _extract_jsonld_offers(html)
    if not offers:
        offers = _extract_html_offers(html)

    price = None
    for o in offers:
        p = o.get("price")
        if p is not None and (price is None or p < price):
            price = p
    if price is None:
        for pat in [r"En Ucuz\s*([\d\.]+,\d{2})\s*TL", r"([\d\.]+,\d{2})\s*TL"]:
            m = re.search(pat, html)
            if m:
                price = _safe_float(m.group(1) + " TL")
                break

    store_count = None
    m = re.search(r"(\d+)\s*satıcı", html, re.I)
    if m:
        store_count = int(m.group(1))
    if store_count is None and offers:
        seller_names = {o.get("seller_name") for o in offers if o.get("seller_name")}
        if seller_names:
            store_count = len(seller_names)

    stock = None
    m = re.search(r"Stokta\s*(\d+)\+?\s*adet", html, re.I)
    if m:
        stock = int(m.group(1))

    delivery_days = None
    m = re.search(r"(\d+)\s*iş günü", html, re.I)
    if m:
        delivery_days = int(m.group(1))

    lower_price_signal = None
    m = re.search(r"Bu ürün son (\d+) (?:gün|ay) içinde daha düşük fiyat gördü", html, re.I)
    if m:
        lower_price_signal = m.group(0)

    return {
        "name": name,
        "cheapest_price": price,
        "store_count": store_count,
        "stock": stock,
        "delivery_days": delivery_days,
        "lower_price_signal": lower_price_signal,
        "offers": offers,
    }


def fetch_akakce_product(url: str) -> dict | None:
    """Akakçe ürün sayfasını çeker ve parse eder (best-effort)."""
    try:
        r = httpx.get(url, timeout=20, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
        if r.status_code != 200:
            return None
        out = parse_akakce_product(r.text)
        out["url"] = url
        return out
    except Exception:
        return None


def persist_akakce_offers(db, product_id: str, akakce_data: dict, match_key: str | None = None) -> dict:
    """Akakçe tekliflerini price_observations ve cross_platform_matches'e yazar."""
    if not db or not akakce_data:
        return {"observations": 0, "matches": 0}
    offers = akakce_data.get("offers") or []
    obs = matches = 0
    match_key = str(match_key or akakce_data.get("barcode") or akakce_data.get("model") or product_id or "").strip()
    for o in offers:
        price = o.get("price")
        seller = str(o.get("seller_name") or "Akakçe Satıcısı").strip()
        url = str(o.get("url") or akakce_data.get("url") or "").strip()
        payload = {
            "seller_key": seller.lower()[:120],
            "seller_name": seller[:200],
            "price": price,
            "basket_price": price,
            "shipping_cost": 0,
            "coupon_code": "",
            "coupon_discount": 0,
            "net_total": price,
            "sponsored": 0,
            "stock_qty": akakce_data.get("stock"),
            "campaign_name": "",
            "source": "akakce",
        }
        try:
            if hasattr(db, "save_price_observation"):
                ok = db.save_price_observation(str(product_id), payload)
                if ok:
                    obs += 1
        except Exception:
            pass
        try:
            if match_key and hasattr(db, "save_cross_match"):
                ok = db.save_cross_match(str(product_id), {
                    "match_key": match_key[:200],
                    "marketplace": "akakce_seller",
                    "url": url[:1000],
                    "net_price": price,
                    "seller_name": seller[:200],
                })
                if ok:
                    matches += 1
        except Exception:
            pass
    return {"observations": obs, "matches": matches, "total_offers": len(offers)}