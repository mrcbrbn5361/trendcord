"""Akakçe uyumluluk katmanı (best-effort, public HTML).

Akakçe ürün sayfaları JavaScript ağırlıklı olduğundan tam parse garanti edilmez;
bu modül kategori/ürün adı ve en ucuz fiyat gibi temel alanları regex ile çıkarır.
"""
import re
from urllib.parse import urlparse

import httpx


def parse_akakce_product(html):
    html = html or ""
    name = ""
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    if m:
        name = re.sub(r"<[^>]+>", "", m.group(1)).strip()
    if not name:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        if m:
            name = re.sub(r"\s*\|.*$", "", m.group(1)).strip()

    price = None
    for pat in [r"En Ucuz\s*([\d\.]+,\d{2})\s*TL", r"([\d\.]+,\d{2})\s*TL"]:
        m = re.search(pat, html)
        if m:
            from scraper import safe_float
            price = safe_float(m.group(1) + " TL")
            break

    store_count = None
    m = re.search(r"(\d+)\s*satıcı", html, re.I)
    if m:
        store_count = int(m.group(1))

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
    }


def fetch_akakce_product(url: str):
    """Akakçe ürün sayfasını çeker ve parse eder (best-effort)."""
    try:
        r = httpx.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
        if r.status_code != 200:
            return None
        out = parse_akakce_product(r.text)
        out["url"] = url
        return out
    except Exception:
        return None