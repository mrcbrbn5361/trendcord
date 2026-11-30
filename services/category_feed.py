"""Kategori bazli canli urun akisi + firsat tespiti.

Kaynak: services/site_profiles.py taksonomisi ve marketplace.search_all.
Site yormamak icin arama basina tek istek/category, throttle fetcher'da.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Any
from urllib.parse import quote_plus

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


@lru_cache(maxsize=1)
def _registry() -> dict:
    data_dir = Path(__file__).resolve().parent / "data"
    path = data_dir / "site_category_registry.json"
    if not path.exists():
        path = data_dir / "site_taxonomy.json"
    try:
        reg = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        reg = {}

    # Tam kategori agaci (8 sitenin API + REA/REA DOM birlesimi) varsa
    # site kategori haritasini ve alt kategori listelerini onunla zenginlestir.
    tree_path = data_dir / "site_category_tree.json"
    if tree_path.exists():
        try:
            tree = json.loads(tree_path.read_text(encoding="utf-8"))
            site_cats = {k: list(v) for k, v in (reg.get("site_categories") or {}).items()}
            subs = {k: list(v) for k, v in (reg.get("canonical_subcategories") or {}).items()}
            tree_subs = {}
            for node in tree.get("canonical_categories", []):
                name = node.get("name")
                if not name:
                    continue
                children = [c.get("name") for c in node.get("subcategories", []) if c.get("name")]
                if children:
                    tree_subs[name] = children
                for site in node.get("sites", []):
                    site_cats.setdefault(site, [])
                    if name not in site_cats[site]:
                        site_cats[site].append(name)
            reg["site_categories"] = site_cats
            # Navbar icin kisa/c temiz liste; tam agac ayri tutulur.
            reg["canonical_subcategories"] = subs
            reg["_tree_subcategories"] = tree_subs
        except Exception:
            pass
    return reg


def api_store_categories() -> list:
    """Basarili API'leri olan magazalarin kanonik kategorileri (duz liste)."""
    site_cats = _registry().get("site_categories", {})
    return [
        {"name": site, "label": STORE_LABELS.get(site, site.title()),
         "categories": list(site_cats.get(site, []))}
        for site in API_STORES
    ]


JUNK_SUBS = {"sanal grup", "diğer", "diger", "tümü", "tumu", "tüm ürünler", "tüm kategoriler"}

# Kanonik taksonomide alt kategorisi olmayan 3 temsilci kategori icin temiz liste.
SHORT_LABELS = {
    "Telefon & Aksesuar": "Telefon",
    "Bilgisayar & Tablet": "Bilgisayar",
    "Çiçek & Hediye": "Çiçek",
    "Ses & Görüntü": "Ses",
    "Oyun & Konsol": "Oyun",
}

CURATED_SUBS = {
    "Elektronik": ["Bilgisayar & Tablet", "Telefon & Aksesuar", "Beyaz Eşya",
                   "Ses & Görüntü", "Oyun & Konsol", "Küçük Ev Aletleri"],
    "Çiçek & Hediye": ["Çiçek", "Çiçek Buketleri", "Hediye", "Hediye Kartı"],
    "Oyun & Konsol": ["Playstation 5", "Xbox Series X", "Nintendo Switch", "Oyun", "Konsol"],
}


def _category_item(cat: str, subs_map: dict, store_count: int = 0, limit: int = 12) -> dict:
    base = "/kategoriler/" + quote_plus(cat)
    cleaned = []
    for s in (CURATED_SUBS.get(cat) or subs_map.get(cat, [])):
        s = str(s).replace("&amp;", "&").strip()
        if not s or s.lower() in JUNK_SUBS:
            continue
        if s.lower() == cat.lower():
            continue
        if s in cleaned:
            continue
        cleaned.append(s)
        if len(cleaned) >= limit:
            break
    return {
        "name": cat.replace("&amp;", "&"),
        "short": SHORT_LABELS.get(cat, cat.replace("&amp;", "&")),
        "url": base,
        "store_count": store_count,
        "subcategories": [
            {"name": s, "url": base + "?alt=" + quote_plus(s)} for s in cleaned
        ],
    }


def _all_api_categories() -> dict:
    """8 API'li sitenin tum kategorileri ve alt kategori haritasi."""
    reg = _registry()
    site_cats = reg.get("site_categories", {})
    subs_map = reg.get("canonical_subcategories", {}) or load_taxonomy().get("canonical_subcategories", {})
    counts: Dict[str, int] = {}
    for site in API_STORES:
        for cat in site_cats.get(site, []):
            counts[cat] = counts.get(cat, 0) + 1
    return {"counts": counts, "subs": subs_map}


@lru_cache(maxsize=1)
def nav_categories() -> list:
    """Navbar: her magazadan bir temsilci kategori (8 adet) + alt kategori paneli."""
    data = _all_api_categories()
    out = []
    for site in API_STORES:
        cat = STORE_PRIMARY_CATEGORY.get(site)
        if not cat:
            continue
        # Ayni kategori iki magazaya denk gelirse tekrar etmeyelim.
        if any(x["name"] == cat for x in out):
            continue
        out.append(_category_item(cat, data["subs"], data["counts"].get(cat, 0)))
    return out[:8]


@lru_cache(maxsize=1)
def more_categories() -> list:
    """Navbar'a girmeyen diger canli kategoriler (Daha menusu icin)."""
    data = _all_api_categories()
    reps = {c["name"] for c in nav_categories()}
    return [
        _category_item(cat, data["subs"], n)
        for cat, n in sorted(data["counts"].items(), key=lambda x: (-x[1], x[0]))
        if cat not in reps
    ]


@lru_cache(maxsize=1)
def official_categories() -> list:
    """Trendcord'un resmi kanonik kategorileri (Daha menusu icin)."""
    return category_overview()["categories"]


STORE_LABELS = {
    "trendyol": "Trendyol", "hepsiburada": "Hepsiburada", "n11": "N11",
    "ciceksepeti": "ÇiçekSepeti", "pttavm": "PTT AVM", "vatan": "Vatan Bilgisayar",
    "mediamarkt": "MediaMarkt", "teknosa": "Teknosa",
}

# Navbar: her magazadan bir temsilci ana kategori (tekrar etmeyen).
STORE_PRIMARY_CATEGORY = {
    "trendyol": "Moda",
    "hepsiburada": "Elektronik",
    "n11": "Telefon & Aksesuar",
    "ciceksepeti": "Çiçek & Hediye",
    "pttavm": "Beyaz Eşya",
    "vatan": "Bilgisayar & Tablet",
    "mediamarkt": "Ses & Görüntü",
    "teknosa": "Oyun & Konsol",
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
