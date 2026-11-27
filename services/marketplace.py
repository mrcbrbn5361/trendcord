"""Pazaryeri adaptörleri (Akakçe-benzeri çoklu mağaza karşılaştırması).

Akakçe herkese açık bir API sunmaz; veri her site için HTML/JSON parse ile alınır.
Bu modül, her pazaryeri için aynı arayüzü sağlar ve Trendcord'un şeffaflık
skorlarını (DAS, net sepet, birim fiyat, satıcı riski) tüm kaynaklara uygular.
"""
from __future__ import annotations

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


ADAPTERS = {
    "trendyol": TrendyolAdapter(),
    "akakce": AkakceAdapter(),
}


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