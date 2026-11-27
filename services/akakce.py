"""Akakçe uyumluluk katmani (best-effort, public HTML).

Akakçe ürün sayfaları JavaScript ağırlıklı olduğundan tam parse garanti edilmez;
bu modül kategori/ürün adı ve en ucuz fiyat gibi temel alanları regex ile çıkarır.
"""
import re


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
    return {
        "name": name,
        "cheapest_price": price,
        "store_count": store_count,
    }