"""Akakce uyumluluk parser testleri."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from services.akakce import parse_akakce_product


def test_parse_akakce():
    html = '''
    <html><head><title>Roborock Qrevo 2 Pro Fiyatları | En Ucuzu Akakçe</title></head>
    <body><h1>Roborock Qrevo 2 Pro</h1>
      <p>81 satıcı içinde kargo dahil en ucuz fiyat seçeneği</p>
      <span>38.219,02 TL</span>
    </body></html>
    '''
    out = parse_akakce_product(html)
    assert out["name"] == "Roborock Qrevo 2 Pro"
    assert out["cheapest_price"] == 38219.02
    assert out["store_count"] == 81