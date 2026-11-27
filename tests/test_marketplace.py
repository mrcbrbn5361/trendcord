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

def test_hepsi_adapter_registered():
    from services.marketplace import get_adapter
    a = get_adapter("hepsiburada")
    assert a.name == "hepsiburada"
    o = a.normalize({"price": 57998.80, "stock": "20 adetten az", "url": "https://x"})
    assert o.price == 57998.80
    assert o.marketplace == "hepsiburada"

def test_hepsi_adapter_registered():
    from services.marketplace import get_adapter
    a = get_adapter("hepsiburada")
    assert a.name == "hepsiburada"
    o = a.normalize({"price": 57998.8, "stock": "20 adetten az", "url": "https://x"})
    assert o.price == 57998.8
    assert o.marketplace == "hepsiburada"

def test_generic_adapter_normalize():
    from services.marketplace import get_adapter
    a = get_adapter("generic")
    o = a.normalize({"price": 123.45, "url": "https://x"})
    assert o.marketplace == "generic"
    assert o.price == 123.45

def test_search_all_dedups():
    from services import marketplace
    class A:
        name = "trendyol"
        def search(self, query, limit=5):
            return [{"url": "https://x/1", "name": "P1", "price": 100}]
    class B:
        name = "akakce"
        def search(self, query, limit=5):
            return [{"url": "https://x/1", "name": "P1", "price": 100}, {"url": "https://x/2", "name": "P2", "price": 200}]
    orig = marketplace.ADAPTERS
    marketplace.ADAPTERS = {"trendyol": A(), "akakce": B()}
    try:
        rows = marketplace.search_all("q", limit=5)
    finally:
        marketplace.ADAPTERS = orig
    assert len(rows) == 2
    assert rows[0]["marketplace"] == "trendyol"
    assert rows[1]["marketplace"] == "akakce"
