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
    """Sadece Trendcord'un ORIJINAL kanonik taksonomisi.

    8 sitenin birlesik kategori agaci (site_category_tree.json) veri olarak durur;
 navbar ve /kategoriler arayuzune Eklenmez. Kullanici istedigi icin arayuzde
 sadece sitenin kendi kategorileri gosterilir.
    """
    data_dir = Path(__file__).resolve().parent / "data"
    path = data_dir / "site_category_registry.json"
    if not path.exists():
        path = data_dir / "site_taxonomy.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def api_store_categories() -> list:
    """Basarili API'leri olan magazalarin kanonik kategorileri (duz liste)."""
    site_cats = _registry().get("site_categories", {})
    return [
        {"name": site, "label": STORE_LABELS.get(site, site.title()),
         "categories": list(site_cats.get(site, []))}
        for site in API_STORES
    ]


JUNK_SUBS = {"sanal grup", "diğer", "diger", "tümü", "tumu", "tüm ürünler", "tüm kategoriler"}

# Navbar'da sadece sitenin ORIJINAL 8 kategorisi (kisa etiketlerle).
OFFICIAL_NAV_ORDER = [
    "Telefon & Aksesuar", "Moda", "Kozmetik", "Market",
    "Çocuk & Bebek", "Ev & Yaşam", "Yapı & Bahçe", "Spor & Outdoor",
]
SHORT_LABELS = {
    "Telefon & Aksesuar": "Telefon",
    "Çocuk & Bebek": "Bebek",
    "Spor & Outdoor": "Spor",
}

# Orijinal taksonomide alt kategorisi tanimli olmayanlar icin kisa temiz liste.
CURATED_SUBS = {
    "Telefon & Aksesuar": ["Cep Telefonları", "Kılıflar", "Şarj Aletleri", "Kulaklıklar"],
    "Kozmetik": ["Parfüm", "Ruj", "Cilt Bakımı", "Saç Bakımı"],
    "Market": ["Süt & Kahvaltılık", "Atıştırmalık", "İçecek", "Temel Gıda"],
    "Çocuk & Bebek": ["Bebek Bezi", "Bebek Giyim", "Oyuncak", "Bebek Arabası"],
    "Ev & Yaşam": ["Koltuk", "Mobilya", "Ev Tekstili", "Mutfak Gereçleri"],
    "Yapı & Bahçe": ["Matkap", "Boya", "Bahçe", "El Aletleri"],
    "Spor & Outdoor": ["Koşu Ayakkabısı", "Fitness", "Outdoor", "Bisiklet"],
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
    """Navbar: sadece sitenin ORIJINAL 8 kategorisi + temiz alt kategori paneli."""
    tax = load_taxonomy()
    subs = tax.get("canonical_subcategories", {}) or _registry().get("canonical_subcategories", {})
    out = []
    for cat in OFFICIAL_NAV_ORDER:
        out.append(_category_item(cat, subs))
    return out


@lru_cache(maxsize=1)
def more_categories() -> list:
    """Orijinal taksonomide navbar'a girmeyen kategoriler (Daha menusu icin)."""
    reps = {c["name"] for c in nav_categories()}
    subs = {c["name"]: c.get("subcategories") or [] for c in official_categories()}
    return [_category_item(cat, subs) for cat in subs if cat not in reps]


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


# Alt kategori siniflandirmasi icin anahtar kelimeler.
SUBCAT_KEYWORDS: Dict[str, List[str]] = {
    "Cep Telefonları": ["cep telefon", "smartphone", "iphone", "galaxy", "redmi", "poco", "oppo", "huawei", "honor", "realme"],
    "Kılıflar": ["kılıf", "kilif", "case", "kapak", "back cover"],
    "Şarj Aletleri": ["şarj", "sarj", "charger", "adaptör", "adapter", "powerbank", "kablo"],
    "Kulaklıklar": ["kulaklık", "kulaklik", "earphone", "airpods", "earbuds", "headset"],
    "Dizüstü": ["laptop", "notebook", "dizüstü", "dizustu", "macbook"],
    "Tablet": ["tablet", "ipad"],
    "Bileşenler": ["ekran kartı", "ekran karti", "gpu", "ram", "ssd", "anakart", "işlemci", "cpu", "psu", "fan"],
    "Kadın": ["kadın", "kadin", "bayan", "women"],
    "Erkek": ["erkek", "men"],
    "Ayakkabı & Çanta": ["ayakkabı", "ayakkabi", "shoe", "sneaker", "çanta", "canta", "bag", "bavul", "valiz"],
    "Çocuk Giyim": ["çocuk giyim", "cocuk giyim", "kids clothing"],
    "Bebek Giyim": ["bebek giyim", "baby clothing", "yenidoğan"],
    "Oyuncak": ["oyuncak", "toy", "lego", "puzzle"],
    "Bebek Bakım": ["bebek bakım", "bebek bakim", "bebek şampuan", "bebek krem", "bebek bezi", "bez"],
    "Mobilya": ["mobilya", "koltuk", "masa", "sandalye", "yatak", "dolap", "gardırop"],
    "Mutfak": ["mutfak", "tencere", "tava", "çatal", "kaşık", "tabak", "blender", "airfryer", "fırın", "firin"],
    "Dekorasyon": ["dekorasyon", "perde", "halı", "hali", "vazo", "tablo", "ayna"],
    "Ev Aletleri": ["süpürge", "supurge", "ütü", "utu", "çamaşır", "camasir", "bulaşık", "bulasik", "klima", "vantilatör", "vantilator", "robot süpürge"],
    "Meyve & Sebze": ["meyve", "sebze", "domates", "patates", "elma", "portakal"],
    "Süt & Kahvaltılık": ["süt", "sut", "peynir", "yoğurt", "yogurt", "bal", "reçel", "recel", "bal", "kahvaltı", "kahvalti", "ekmek"],
    "Temel Gıda": ["un", "şeker", "seker", "tuz", "yağ", "yag", "pirinç", "pirinc", "makarna", "bulgur", "nohut", "mercimek"],
    "İçecek": ["içecek", "icecek", "su", "kola", "meyve suyu", "çay", "cay", "kahve", "gazoz", "ayran"],
    "Temizlik": ["temizlik", "deterjan", "sabun", "çamaşır", "camasir", "bulaşık", "bulasik", "çöp", "cop", "peçete", "pecete", "havlu"],
    "Makyaj": ["makyaj", "ruj", "far", "maskara", "fondöten", "fondoten", "allık", "allik", "eyeliner", "kalem"],
    "Cilt Bakımı": ["cilt", "bakım", "bakim", "krem", "nemlendirici", "serum", "tonik", "losyon", "güneş", "gunes"],
    "Parfüm": ["parfüm", "parfum", "edt", "edp", "deodorant", "kolonya"],
    "Kişisel Bakım": ["şampuan", "sampuan", "saç", "sac", "tıraş", "tiras", "diş", "dis", "ağız", "agiz", "deodorant", "vücut", "vucut"],
    "Koşu": ["koşu", "kosu", "running", "koşu ayakkabısı", "kosu ayakkabisi"],
    "Fitness": ["fitness", "spor", "protein", "dambıl", "dambıl", "dumbbell", "kondisyon"],
    "Outdoor": ["outdoor", "kamp", "çadır", "cadir", "trekking", "yürüyüş", "yuruyus"],
    "Boya": ["boya", "rulo", "fırça", "firca"],
    "İnşaat": ["inşaat", "insaat", "beton", "çimento", "cimento", "tuğla", "tugla", "karo"],
    "Bahçe": ["bahçe", "bahce", "çim", "cim", "bitki", "tohum", "tırmık", "tirmik"],
    "Aydınlatma": ["aydinlatma", "aydınlatma", "lamba", "ampul", "spot", "avize"],
    "Televizyon": ["televizyon", "tv", "led tv", "qled", "oled"],
    "Kulaklık": ["kulaklık", "kulaklik", "headphone", "earphone", "airpods", "earbuds"],
    "Ses Sistemleri": ["ses sistemi", "ses sistemleri", "soundbar", "hoparlör", "hoparlor", "amfi", "subwoofer"],
    "Çamaşır": ["çamaşır", "camasir", "buzdolabı", "buzdolabi", "bulaşık", "bulasik", "kurutma", "derin dondurucu", "klima"],
    "Buzdolabı": ["buzdolabı", "buzdolabi", "gardrop tipi", "alttan donduruculu", "xxl buzdolabı"],
    "Küçük Ev Aletleri": ["airfryer", "air fryer", "mikser", "blender", "ütü", "utu", "süpürge", "supurge", "tost", "kahve makinesi", "çay makinesi", "su ısıtıcı", "su isitici"],
    "Kitap": ["kitap", "roman", "yayın", "yayin", "dergi", "manga", "çizgi roman", "cizgi roman"],
    "Oyuncak": ["oyuncak", "toy", "lego", "puzzle", "bebek oyuncak", "oyun seti"],
}


def classify_subcategories(name: str) -> List[str]:
    """Urun adini kanonik alt kategorilere esler (birden fazla olabilir)."""
    low = str(name or "").lower()
    hits = []
    for sub, words in SUBCAT_KEYWORDS.items():
        if any(w in low for w in words):
            hits.append(sub)
    return hits
