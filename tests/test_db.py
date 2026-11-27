"""Database birim testleri (pagination, count)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from database import Database


def test_pagination_and_count():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    os.remove(path)
    db = Database(db_name=path)
    for i in range(5):
        db.add_product({
            "product_id": f"p{i}",
            "name": f"Urun {i}",
            "url": "https://example.com",
            "current_price": 10 + i,
        }, "g1", "u1", "c1")
    assert db.count_products(guild_id="g1") == 5
    page1 = db.get_all_products(guild_id="g1", limit=2, offset=0)
    assert len(page1) == 2
    page2 = db.get_all_products(guild_id="g1", limit=2, offset=2)
    assert len(page2) == 2
    page3 = db.get_all_products(guild_id="g1", limit=2, offset=4)
    assert len(page3) == 1
    db.close()
    os.remove(path)


def test_get_product():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    os.remove(path)
    db = Database(db_name=path)
    db.add_product({"product_id": "x1", "name": "Test", "url": "https://example.com", "current_price": 5.0}, "g1", "u1", "c1")
    p = db.get_product("x1")
    assert p is not None
    assert p["name"] == "Test"
    db.close()
    os.remove(path)

def test_product_category():
    import tempfile, os
    from database import Database
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd); os.remove(path)
    db = Database(db_name=path)
    db.add_product({"product_id": "C1", "name": "Test", "url": "https://x", "current_price": 10, "category": "Elektronik"}, "g", "u", "c")
    p = db.get_product("C1")
    assert p["category"] == "Elektronik"
    db.update_product_category("C1", "Telefon")
    p = db.get_product("C1")
    assert p["category"] == "Telefon"
    db.close(); os.remove(path)
