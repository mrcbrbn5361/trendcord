"""Scraper fiyat/arama ayristirma testleri (canli ag yok)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import scraper
from scraper import TrendyolScraper, safe_float


def test_safe_float_turkish_formats():
    assert safe_float("53.899 TL") == 53899.0
    assert safe_float("1.199,90 TL") == 1199.9
    assert safe_float("394,90 TL") == 394.9
    assert safe_float("739 TL") == 739.0
    assert safe_float(1234.5) == 1234.5
    assert safe_float(None) is None


def test_search_trendyol_parser():
    html = '''
    <a class="product-card" id="1030895689" href="/sony/ps5-p-1030895689?boutiqueId=1">
      <img alt="Sony Playstation 5" src="https://cdn.dsmcdn.com/x.jpg">
      <div class="single-price">53.899 TL</div>
    </a>
    <a class="product-card" id="800623487" href="/sony/ps5-p-800623487">
      <img alt="PS5 Slim" src="https://cdn.dsmcdn.com/y.jpg">
      <div class="price-value">62.903 TL</div>
    </a>
    '''
    s = TrendyolScraper()
    s.fetch = lambda url, **kw: (html, 200, url)
    out = s.search_trendyol("playstation 5", limit=5)
    assert len(out) == 2
    assert out[0]["product_id"] == "1030895689"
    assert out[0]["current_price"] == 53899.0
    assert out[0]["name"] == "Sony Playstation 5"
    assert out[0]["url"].endswith("p-1030895689")
    assert out[1]["current_price"] == 62903.0