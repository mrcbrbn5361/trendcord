"""Fiyat istihbarati veri katmani testleri."""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from database import Database


def test_search_snapshot_and_trends():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    os.remove(path)
    db = Database(db_name=path)
    db.save_search_snapshot("ps5", [
        {"product_id": "1", "name": "PS5", "current_price": 50000.0, "url": "https://x/p-1"},
        {"product_id": "2", "name": "PS5 Slim", "current_price": 55000.0, "url": "https://x/p-2"},
    ])
    db.save_search_snapshot("ps5", [
        {"product_id": "1", "name": "PS5", "current_price": 45000.0, "url": "https://x/p-1"},
    ])
    trending = db.get_trending_products(10)
    assert trending and trending[0]["product_id"] == "1"
    assert trending[0]["searches"] == 2
    drops = db.get_price_drops(10)
    assert drops and drops[0]["product_id"] == "1"
    assert drops[0]["drop_pct"] == 10.0
    stats = db.get_market_stats()
    assert stats["snapshots"] == 3
    assert stats["products"] == 2
    db.close()
    os.remove(path)

def test_webhooks_and_api_keys():
    import tempfile, os
    from database import Database
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd); os.remove(path)
    db = Database(db_name=path)
    wid = db.add_webhook("123", "https://example.com/hook", "price_change")
    assert wid
    hooks = db.list_webhooks("123")
    assert hooks and hooks[0]["url"].startswith("https://")
    assert db.get_webhooks_for_event("price_change")
    assert db.delete_webhook(wid, "123")
    assert not db.get_webhooks_for_event("price_change")
    key = db.create_public_api_key("Test", "123")
    assert key and len(key) > 20
    assert db.verify_public_api_key(key)["owner_id"] == "123"
    assert db.verify_public_api_key("short") is None
    db.close(); os.remove(path)

def test_query_brand_index():
    import tempfile, os
    from database import Database
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd); os.remove(path)
    db = Database(db_name=path)
    db.save_search_snapshot("ps5", [
        {"product_id": "1", "name": "Sony PS5", "current_price": 50000.0},
    ])
    db.save_search_snapshot("iphone", [
        {"product_id": "2", "name": "Apple iPhone", "current_price": 40000.0},
    ])
    q = db.get_query_stats()
    assert q and q[0]["query"] in ("ps5", "iphone")
    brands = db.get_brand_stats()
    assert {"Sony", "Apple"} <= {b["brand"] for b in brands}
    idx = db.get_price_index()
    assert idx and "day" in idx[0] and "avg_price" in idx[0]
    db.close(); os.remove(path)
