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
