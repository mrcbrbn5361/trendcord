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
