"""Pazaryeri adaptörleri testleri (ag yok)."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services.marketplace import get_adapter, Offer, cross_marketplace_compare


def test_adapter_registry_and_normalize():
    ty = get_adapter("trendyol")
    ak = get_adapter("akakce")
    assert ty.name == "trendyol"
    assert ak.name == "akakce"
    o = ak.normalize({"cheapest_price": 38219.02, "stock": 100, "delivery_days": 2, "url": "https://x"})
    assert o.net_total == 38219.02
    assert o.stock_qty == 100
    assert o.delivery_days == 2


def test_cross_marketplace_compare_empty():
    class DummyDB:
        def get_product(self, pid):
            return {"product_id": pid, "current_price": 100}
        def get_cross_matches(self, key):
            return []
    rows = cross_marketplace_compare("P1", DummyDB())
    assert len(rows) == 1 and rows[0]["best"] is True