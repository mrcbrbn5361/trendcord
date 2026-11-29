"""Kategori bazli canli urun akisi + firsat tespiti.

Kaynak: services/site_profiles.py taksonomisi ve marketplace.search_all.
Site yormamak icin arama basina tek istek/category, throttle fetcher'da.
"""
from __future__ import annotations

from typing import Dict, List, Any

from services.marketplace import search_all
from services.site_profiles import load_taxonomy, detect_category, taxonomy_for_site


# Kanonik kategori -> temsili arama sorgulari (kategori bazli sonuc icin)
CATEGORY_QUERIES: Dict[str, List[str]] = {
    "Telefon & Aksesuar": ["iphone", "telefon kılıfı", "şarj kablosu"],
    "Bilgisayar & Tablet": ["laptop", "tablet"],
    "Elektronik": ["kulaklık", "akıllı saat"],
    "Moda": ["elbise", "tişört"],
    "Ayakkabı & Çanta": ["ayakkabı", "çanta"],
    "Çocuk & Bebek": ["bebek arabası", "çocuk giyim"],
    "Ev & Yaşam": ["koltuk", "airfryer"],
    "Market": ["süt", "kahve"],
    "Kozmetik": ["ruj", "parfüm"],
    "Spor & Outdoor": ["koşu ayakkabısı", "fitness"],
    "Yapı & Bahçe": ["matkap", "boya"],
    "Beyaz Eşya": ["çamaşır makinesi", "buzdolabı"],
    "Ses & Görüntü": ["tv", "kulaklık"],
    "Oyun & Konsol": ["ps5", "oyun"],
    "Kitap & Oyuncak": ["kitap", "oyuncak"],
    "Çiçek & Hediye": ["çiçek", "hediye"],
    "Temizlik": ["deterjan", "temizlik"],
    "Bebek Bakım": ["bez", "bebek şampuanı"],
    "Anne & Çocuk": ["anne bebek", "çocuk ürünleri"],
}


API_STORES = (
    "trendyol", "hepsiburada", "n11", "ciceksepeti",
    "pttavm", "vatan", "mediamarkt", "teknosa",
)


def api_store_categories() -> list:
    """Basarili API'leri olan magazalarin kanonik kategorileri (duz liste)."""
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parent / "data" / "site_category_registry.json"
    if not path.exists():
        path = Path(__file__).resolve().parent / "data" / "site_taxonomy.json"
    try:
        site_cats = json.loads(path.read_text(encoding="utf-8")).get("site_categories", {})
    except Exception:
        site_cats = {}
    return [
        {"name": site, "label": STORE_LABELS.get(site, site.title()),
         "categories": list(site_cats.get(site, []))}
        for site in API_STORES
    ]


STORE_LABELS = {
    "trendyol": "Trendyol", "hepsiburada": "Hepsiburada", "n11": "N11",
    "ciceksepeti": "ÇiçekSepeti", "pttavm": "PTT AVM", "vatan": "Vatan Bilgisayar",
    "mediamarkt": "MediaMarkt", "teknosa": "Teknosa",
}


def category_overview() -> dict:
    tax = load_taxonomy()
    cats = tax.get("canonical_categories", [])
    subs = tax.get("canonical_subcategories", {})
    return {
        "categories": [
            {"name": c, "subcategories": subs.get(c, []),
             "site_count": sum(1 for site, cl in tax.get("site_categories", {}).items() if c in cl)}
            for c in cats
        ]
    }


def fetch_category_products(category: str, subcategory: str = "", limit: int = 12) -> List[dict]:
    """Kategori/alt kategori icin canli urunleri getirir (unique + sirali)."""
    queries = list(CATEGORY_QUERIES.get(category, []))
    if subcategory:
        queries.insert(0, subcategory)
    if not queries:
        queries = [category.lower()]
    rows = []
    seen = set()
    for q in queries:
        detected = detect_category(q)
        # Kategoriyi zaten biliyoruz: detect nedeniyle baska kategoriye kaymasin
        detected = category
        for item in (search_all(q, limit=limit, category=detected) or []):
            key = item.get("url") or item.get("name")
            if not key or key in seen:
                continue
            seen.add(key)
            rows.append(item)
        if len(rows) >= limit:
            break
    return rows[:limit]


def deal_score(item: dict) -> float:
    """Indirim/kupon skoru: fiyat dususu + kampanya varligi."""
    score = 0.0
    if item.get("original_price") and item.get("price"):
        try:
            diff = (float(item["original_price"]) - float(item["price"])) / float(item["original_price"])
            score += max(0.0, min(1.0, diff))
        except (TypeError, ValueError):
            pass
    if item.get("campaign_name") or item.get("basket_price") or item.get("coupon"):
        score += 0.25
    return round(score, 2)
