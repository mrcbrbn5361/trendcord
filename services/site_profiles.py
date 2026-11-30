"""Site kategori profilleri.

Kaynak: 29.11.2026 tarihinde ana sayfa nav/sitemap/statik HTML'den cikarildi.
Dosya: services/data/site_categories.json (arac ciktisi). Bu modul kategori
siniflandirmasi ve sorgu yonlendirmesi icin kullanilir. Site yormamak icin
kategori bazli arama, sadece ilgili sitelere yapilir.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

DATA = Path(__file__).resolve().parent / "data" / "site_categories.json"

# Kanonik kategoriler ve tetikleyici anahtar kelimeler
CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "teknoloji": ["telefon", "iphone", "samsung", "laptop", "bilgisayar", "kulaklık", "tablet", "tv", "-teknoloji", "electronics", "cep telefonu"],
    "moda": ["kadın", "erkek", "giyim", "ayakkabı", "çanta", "elbise", "pantolon", "ceket", "moda", "fashion"],
    "kozmetik": ["ruj", "makyaj", "cilt", "parfüm", "şampuan", "kozmetik", "güzellik", "beauty"],
    "market": ["süt", "ekmek", "yumurta", "meyve", "sebze", "et", "market", "gıda", "kahve", "çay"],
    "bebek": ["bebek", "çocuk", "bebek arabası", "bez", "oyuncak", "emzirme", "baby"],
    "ev_yasam": ["mobilya", "koltuk", "yatak", "ev", "yaşam", "mutfak", "perde", "halı", "home"],
    "yapi": ["matkap", "boya", "karo", "inşaat", "bahçe", "yapı", "tekzen", "koçtaş"],
    "spor": ["spor", "koşu", "fitness", "bisiklet", "outdoor"],
    "kitap": ["kitap", "roman", "yayın"],
    "diger": [],
}

# Site -> desteklenen kanonik kategoriler (nav/sitemap gozleminden)
SITE_CATEGORIES: Dict[str, List[str]] = {
    "trendyol": ["teknoloji", "moda", "kozmetik", "market", "bebek", "ev_yasam", "spor"],
    "akakce": ["teknoloji", "moda", "kozmetik", "market", "bebek", "ev_yasam", "spor", "kitap"],
    "n11": ["teknoloji", "moda", "kozmetik", "market", "bebek", "ev_yasam", "spor"],
    "pazarama": ["teknoloji", "moda", "kozmetik", "market", "bebek", "ev_yasam", "yapi"],
    "ciceksepeti": ["market", "ev_yasam", "moda", "kozmetik"],
    "pttavm": ["teknoloji", "moda", "market", "ev_yasam", "bebek"],
    "teknosa": ["teknoloji", "ev_yasam"],
    "vatan": ["teknoloji", "ev_yasam"],
    "mediamarkt": ["teknoloji", "ev_yasam", "kozmetik"],
    "migros": ["market"],
    "carrefoursa": ["market"],
    "boyner": ["moda", "kozmetik", "spor", "bebek", "ev_yasam"],
    "defacto": ["moda", "spor", "bebek"],
    "koctas": ["yapi", "ev_yasam"],
    "evkur": ["teknoloji", "ev_yasam", "moda"],
    "ebebek": ["bebek", "moda", "kitap"],
    "gratis": ["kozmetik"],
    "hepsiburada": ["teknoloji", "moda", "kozmetik", "market", "bebek", "ev_yasam"],
    "amazon_tr": ["teknoloji", "moda", "kozmetik", "market", "bebek", "ev_yasam", "kitap"],
}


def detect_category(query: str) -> str:
    q = (query or "").lower()
    best = "diger"
    best_hits = 0
    for cat, words in CATEGORY_KEYWORDS.items():
        hits = sum(1 for w in words if w in q)
        if hits > best_hits:
            best, best_hits = cat, hits
    return best


def sites_for(category: str) -> List[str]:
    if category == "diger":
        return list(SITE_CATEGORIES.keys())
    # Kanonik kategori adlari (site_taxonomy.json) ile eslestir
    tax = load_taxonomy()
    by_site = tax.get("site_categories", {})
    if by_site:
        hits = [s for s, cats in by_site.items() if category in cats]
        if hits:
            return hits
    return [s for s, cats in SITE_CATEGORIES.items() if category in cats]


def load_observed() -> dict:
    if DATA.exists():
        try:
            return json.loads(DATA.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


TAXONOMY_FILE = Path(__file__).resolve().parent / "data" / "site_taxonomy.json"

def load_taxonomy() -> dict:
    if TAXONOMY_FILE.exists():
        try:
            return json.loads(TAXONOMY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def taxonomy_for_site(site: str) -> tuple[list, dict]:
    tax = load_taxonomy()
    cats = tax.get("site_categories", {}).get(site, [])
    subs = tax.get("site_subcategories", {}).get(site, {})
    return cats, subs


def canonical_subcategories(category: str) -> list:
    tax = load_taxonomy()
    return tax.get("canonical_subcategories", {}).get(category, [])
