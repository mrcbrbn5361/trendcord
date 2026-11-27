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