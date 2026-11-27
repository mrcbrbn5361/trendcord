"""Pazaryeri adaptörleri (Akakçe-benzeri çoklu mağaza karşılaştırması).

Akakçe herkese açık bir API sunmaz; veri her site için HTML/JSON parse ile alınır.
Bu modül, her pazaryeri için aynı arayüzü sağlar ve Trendcord'un şeffaflık
skorlarını (DAS, net sepet, birim fiyat, satıcı riski) tüm kaynaklara uygular.
"""
from __future__ import annotations

import re
import httpx

from dataclasses import dataclass
from typing import List, Dict, Any, Optional


@dataclass
class Offer:
    marketplace: str
    seller_name: str
    price: float
    shipping_cost: float = 0.0
    coupon_discount: float = 0.0
    net_total: float = 0.0
    url: str = ""
    image_url: str = ""
    stock_qty: Optional[int] = None
    delivery_days: Optional[int] = None
    seller_score: Optional[float] = None

    def __post_init__(self):
        self.net_total = self.net_total or (self.price + self.shipping_cost - self.coupon_discount)


class MarketplaceAdapter:
    name: str = "base"

    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def fetch_product(self, url: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def normalize(self, raw: Dict[str, Any]) -> Offer:
        raise NotImplementedError


class TrendyolAdapter(MarketplaceAdapter):
    name = "trendyol"

    def search(self, query, limit=10):
        try:
            from scraper import TrendyolScraper
            rows = TrendyolScraper().search_trendyol(query, limit=limit) or []
            return [{"url": r.get("url"), "name": r.get("name"), "price": r.get("current_price")} for r in rows]
        except Exception:
            return []

    def fetch_product(self, url):
        try:
            from scraper import TrendyolScraper
            return TrendyolScraper().scrape_product(url)
        except Exception:
            return None

    def normalize(self, raw):
        return Offer(
            marketplace=self.name,
            seller_name=(raw.get("offers") or [{}])[0].get("seller_name", ""),
            price=float(raw.get("current_price") or 0),
            url=raw.get("url", ""),
        )


class AkakceAdapter(MarketplaceAdapter):
    name = "akakce"

    def search(self, query, limit=10):
        try:
            import httpx, re
            from urllib.parse import quote
            r = httpx.get(f"https://www.akakce.com/arama/?q={quote(str(query))}", timeout=20,
                          headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
            if r.status_code != 200:
                return []
            out = []
            for m in re.finditer(r'href="(/[^"]*-fiyati,[^"]+\.html)"', r.text):
                slug = m.group(1).split("/")[-1].replace("-", " ").replace(".html", "")
                out.append({"url": "https://www.akakce.com" + m.group(1), "name": slug[:100]})
                if len(out) >= limit:
                    break
            return out
        except Exception:
            return []

    def fetch_product(self, url):
        try:
            from services.akakce import fetch_akakce_product
            return fetch_akakce_product(url)
        except Exception:
            return None

    def normalize(self, raw):
        return Offer(
            marketplace=self.name,
            seller_name="akakce",
            price=float(raw.get("cheapest_price") or 0),
            url=raw.get("url", ""),
            stock_qty=raw.get("stock"),
            delivery_days=raw.get("delivery_days"),
        )


class HepsiburadaAdapter(MarketplaceAdapter):
    name = "hepsiburada"

    def fetch_product(self, url):
        try:
            r = httpx.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
            if r.status_code != 200:
                return None
            html = r.text
            name = ""
            m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
            if m:
                name = re.sub(r"<[^>]+>", "", m.group(1)).strip()
            price = None
            m = re.search(r"([\d\.]+,\d{2})\s*TL", html)
            if m:
                from scraper import safe_float
                price = safe_float(m.group(1) + " TL")
            stock = None
            m = re.search(r"Stok Adedi</div><div[^>]*><span>([^<]{1,40})</span>", html, re.I)
            if m:
                stock = m.group(1).strip() if m else None
            return {"name": name, "price": price, "stock": stock, "url": url}
        except Exception:
            return None

    def search(self, query, limit=10):
        try:
            r = httpx.get("https://www.hepsiburada.com/ara", params={"q": query}, timeout=20,
                          headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
            if r.status_code != 200:
                return []
            out = []
            for m in re.finditer(r'href="(/[^"]*-pm-[A-Za-z0-9]+)"', r.text):
                url = "https://www.hepsiburada.com" + m.group(1)
                out.append({"url": url})
                if len(out) >= limit:
                    break
            return out
        except Exception:
            return []

    def normalize(self, raw):
        return Offer(
            marketplace=self.name,
            seller_name="hepsiburada",
            price=float(raw.get("price") or 0),
            url=raw.get("url", ""),
            stock_qty=raw.get("stock"),
        )


class GenericAdapter(MarketplaceAdapter):
    name = "generic"

    def fetch_product(self, url):
        try:
            import httpx
            from bs4 import BeautifulSoup
            r = httpx.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
            if r.status_code != 200:
                return None
            soup = BeautifulSoup(r.text, "html.parser")
            name = ""
            for sel in ["meta[property='og:title']", "meta[name='title']", "h1"]:
                el = soup.select_one(sel)
                if el:
                    name = (el.get("content") if el.name == "meta" else el.get_text(" ", strip=True)) or ""
                    if name:
                        break
            if not name and soup.title:
                name = soup.title.string or ""
            price = None
            # JSON-LD
            for s in soup.select("script[type='application/ld+json']"):
                try:
                    import json
                    d = json.loads(s.get_text(strip=True))
                    offers = d.get("offers") if isinstance(d, dict) else None
                    if isinstance(offers, dict):
                        price = offers.get("price") or offers.get("lowPrice")
                    elif isinstance(offers, list) and offers:
                        price = offers[0].get("price")
                except Exception:
                    pass
                if price:
                    break
            if price is None:
                m = __import__("re").search(r"([\d\.]+,\d{2})\s*TL", r.text)
                if m:
                    from scraper import safe_float
                    price = safe_float(m.group(1) + " TL")
            image = ""
            m = soup.select_one("meta[property='og:image']")
            if m:
                image = m.get("content", "")
            return {"name": name.strip()[:200], "price": price, "image_url": image, "url": url}
        except Exception:
            return None

    def normalize(self, raw):
        return Offer(
            marketplace=self.name,
            seller_name="generic",
            price=float(raw.get("price") or 0),
            url=raw.get("url", ""),
            image_url=raw.get("image_url", ""),
        )

ADAPTERS = {
    "trendyol": TrendyolAdapter(),
    "akakce": AkakceAdapter(),
    "hepsiburada": HepsiburadaAdapter(),
    "generic": GenericAdapter(),
}



def search_all(query, limit=5):
    """Tum adaptörlerde arama yapar ve sonuclari birlestirir."""
    out = []
    seen = set()
    for name, adapter in ADAPTERS.items():
        try:
            for item in (adapter.search(query, limit=limit) or []):
                key = item.get("url") or item.get("name")
                if not key or key in seen:
                    continue
                seen.add(key)
                item.setdefault("marketplace", name)
                out.append(item)
        except Exception:
            continue
    return out[: limit * 4]

def get_adapter(name: str) -> MarketplaceAdapter:
    if name not in ADAPTERS:
        raise ValueError(f"Bilinmeyen pazaryeri: {name}")
    return ADAPTERS[name]


def cross_marketplace_compare(product_id: str, db) -> list:
    """Barkod/model eslesmesiyle tum pazaryerlerindeki net fiyatlari karsilastirir."""
    from services.cross_platform import compare_matches
    if not db or not product_id:
        return []
    p = db.get_product(product_id)
    if not p:
        return []
    key = p.get("barcode") or p.get("category") or product_id
    matches = db.get_cross_matches(key) if hasattr(db, "get_cross_matches") else []
    return compare_matches(matches, p.get("current_price"))