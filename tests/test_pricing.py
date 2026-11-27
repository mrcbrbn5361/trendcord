"""Net sepet / birim fiyat / shrinkflation testleri."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services.pricing import net_cart, unit_price, shrinkflation


def test_net_cart_ranking_and_sponsored_label():
    offers = [
        {"seller_name": "A", "price": 100, "shipping_cost": 30, "coupon_discount": 0, "sponsored": True},
        {"seller_name": "B", "price": 110, "shipping_cost": 0, "coupon_discount": 20, "sponsored": False},
        {"seller_name": "C", "price": 90, "shipping_cost": 25, "coupon_discount": 5, "sponsored": False},
    ]
    out = net_cart(offers)
    assert [o["seller_name"] for o in out] == ["B", "C", "A"]
    assert out[0]["net_total"] == 90
    assert out[-1]["sponsored"] is True
    assert out[0]["rank"] == 1


def test_unit_price_and_shrinkflation():
    assert unit_price(100, 2, "kg") == (50.0, "kg")
    assert unit_price(100, 0) is None
    s = shrinkflation(1.0, 1.2, 60, 50)
    assert s["flagged"] is True
    assert s["shrink_pct"] > 16
    assert shrinkflation(1.2, 1.0, 50, 60)["flagged"] is False

def test_seller_risk_and_review():
    from services.sellers import seller_risk
    from services.reviews import real_rating
    r = seller_risk(1.0, 1.0, 1.0, 1.0, sample_size=50)
    assert r["risk_score"] >= 70
    assert r["level"] == "YUKSEK"
    low = seller_risk(0, 0, 0, 0, sample_size=3)
    assert low["risk_score"] < 40
    rv = real_rating(4.9, 38, 10, category_mean=4.0, duplicate_ratio=0.4, polarization=0.6)
    assert rv["real_rating"] < 4.9
    assert rv["anomaly_score"] > 0

def test_cart_sim_and_cross_platform():
    from services.cart import simulate_cart
    from services.cross_platform import compare_matches
    from services.pricing import parse_pack_size
    items = [
        {"product_id": "A", "name": "A", "price": 100, "shipping_cost": 0, "coupon_discount": 0},
        {"product_id": "B", "name": "B", "price": 80, "shipping_cost": 0, "coupon_discount": 0},
    ]
    sim = simulate_cart(items, 150, preferred_product_ids=["B"])
    assert sim["current_total"] == 180
    assert sim["free_shipping_reached"] is True
    assert parse_pack_size("Ürün 500 gr") == (0.5, "kg")
    rows = compare_matches([
        {"marketplace": "trendyol", "net_price": 100, "match_key": "x"},
        {"marketplace": "other", "net_price": 90, "match_key": "x"},
    ], own_net_price=100)
    assert rows[0]["marketplace"] == "other" and rows[0]["best"] is True
