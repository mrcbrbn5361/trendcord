"""Pazaryeri adaptörleri (Akakçe-benzeri çoklu mağaza karşılaştırması).

Akakçe herkese açık bir API sunmaz; veri her site için HTML/JSON parse ile alınır.
Bu modül, her pazaryeri için aynı arayüzü sağlar ve Trendcord'un şeffaflık
skorlarını (DAS, net sepet, birim fiyat, satıcı riski) tüm kaynaklara uygular.
"""
from __future__ import annotations

import re
import httpx
from services.search_cards import parse_cards
from services.site_profiles import detect_category, sites_for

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
    image_url: str = ""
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
    label = "Trendyol"

    def search(self, query, limit=10):
        from urllib.parse import quote_plus, urljoin

        # 1) Reverse-api-engineer ile cikarilan public arama API'si (oncelikli).
        # SSR HTML parse'a gore daha temiz ve hizli; yine throttle+120sn cache.
        try:
            from services import trendyol_api
            from services.fetcher import _throttle, _cache_get, _cache_set
            key = "trendyol_api:" + str(query).strip().lower()
            cached = _cache_get(key)
            rows = (cached or {}).get("rows")
            if not rows:
                _throttle("https://apigw.trendyol.com/")
                result = trendyol_api.search_products(
                    str(query), page=1, page_size=max(int(limit), 12)
                )
                rows = [p.to_dict() for p in (result.products or []) if p.name]
                if rows:
                    _cache_set(key, {"rows": rows})
            out = [{
                "url": r.get("product_url") or "",
                "name": r.get("name") or "",
                "price": r.get("price"),
                "image_url": r.get("image_url") or "",
                "marketplace": "trendyol",
                "rating": r.get("rating"),
                "rating_count": r.get("rating_count", 0),
                "free_cargo": r.get("free_cargo", False),
            } for r in rows if r.get("name")]
            if out:
                return out[:limit]
        except Exception:
            pass

        # 2) SSR HTML parse (API erisilemezse)
        try:
            from services.fetcher import fetch_html
            res = fetch_html(f"https://www.trendyol.com/sr?q={quote_plus(str(query))}", timeout=20, allow_playwright=False)
            html = res.get("html") or ""
            rows = parse_cards(html, "trendyol", "https://www.trendyol.com", limit=limit)
            if rows:
                return rows
        except Exception:
            pass
        # 3) Eski scraper fallback
        try:
            from scraper import TrendyolScraper
            rows = TrendyolScraper().search_trendyol(query, limit=limit) or []
            out = [{"url": r.get("url"), "name": r.get("name"),
                    "price": r.get("current_price"),
                    "image_url": r.get("image_url") or ""} for r in rows]
            if out:
                return out
        except Exception:
            pass
        return []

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
    label = "Akakçe"

    def search(self, query, limit=10):
        from services.fetcher import fetch_html
        from urllib.parse import quote
        try:
            res = fetch_html(f"https://www.akakce.com/arama/?q={quote(str(query))}", timeout=20, allow_playwright=True)
            if int(res.get("status") or 0) >= 400:
                return []
            return parse_cards(res.get("html") or "", "akakce", "https://www.akakce.com", limit=limit)
        except Exception:
            return []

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


class HepsiburadaAdapter(MarketplaceAdapter):
    name = "hepsiburada"
    label = "Hepsiburada"

    def fetch_product(self, url):
        try:
            r = httpx.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
            if r.status_code != 200:
                return None
            html = r.text
            name = ""
            m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
            if m:
                name = re.sub(r"<[^>]+>", "", m.group(1)).strip()
            price = None
            m = re.search(r"([\d\.]+,\d{2})\s*TL", html)
            if m:
                from scraper import safe_float
                price = safe_float(m.group(1) + " TL")
            stock = None
            m = re.search(r"Stok Adedi</div><div[^>]*><span>([^<]{1,40})</span>", html, re.I)
            if m:
                stock = m.group(1).strip() if m else None
            return {"name": name, "price": price, "stock": stock, "url": url}
        except Exception:
            return None

    def search(self, query, limit=10):
        # reverse-api-engineer ile cikarilan arama veri katmani (oncelikli).
        try:
            from services import hepsiburada_api
            from services.fetcher import _throttle, _cache_get, _cache_set
            key = "hepsiburada_api:" + str(query).strip().lower()
            cached = _cache_get(key)
            rows = (cached or {}).get("rows")
            if not rows:
                _throttle("https://www.hepsiburada.com/")
                products = hepsiburada_api.HepsiburadaClient().search_products(str(query)) or []
                rows = [p.to_dict() for p in products if getattr(p, "name", None)]
                _cache_set(key, {"rows": rows})
            out = [{
                "url": r.get("product_url") or "",
                "name": r.get("name") or "",
                "price": r.get("price"),
                "original_price": r.get("original_price"),
                "image_url": r.get("image_url") or "",
                "marketplace": "hepsiburada",
                "rating": r.get("rating"),
                "rating_count": r.get("review_count"),
                "merchant": r.get("merchant") or "",
            } for r in rows if r.get("name")]
            if out:
                return out[:limit]
        except Exception:
            pass
        # Eski HTML fallback
        from services.fetcher import fetch_html
        try:
            res = fetch_html("https://www.hepsiburada.com/ara", params={"q": query}, timeout=20, allow_playwright=False)
            if int(res.get("status") or 0) >= 400:
                return []
            return parse_cards(res.get("html") or "", "hepsiburada", "https://www.hepsiburada.com", limit=limit)
        except Exception:
            return []

    def normalize(self, raw):
        return Offer(
            marketplace=self.name,
            seller_name="hepsiburada",
            price=float(raw.get("price") or 0),
            url=raw.get("url", ""),
            stock_qty=raw.get("stock"),
        )


class GenericAdapter(MarketplaceAdapter):
    name = "generic"
    label = "Diğer Mağaza (URL)"

    def fetch_product(self, url):
        try:
            from bs4 import BeautifulSoup
            from services.fetcher import fetch_html
            res = fetch_html(url, timeout=20, allow_playwright=True)
            html = res.get("html") or ""
            if int(res.get("status") or 0) >= 400 or not html:
                return None
            soup = BeautifulSoup(html, "html.parser")
            name = ""
            for sel in ["meta[property='og:title']", "meta[name='title']", "h1"]:
                el = soup.select_one(sel)
                if el:
                    name = (el.get("content") if el.name == "meta" else el.get_text(" ", strip=True)) or ""
                    if name:
                        break
            if not name and soup.title:
                name = soup.title.string or ""
            price = None
            # JSON-LD
            for s in soup.select("script[type='application/ld+json']"):
                try:
                    import json
                    d = json.loads(s.get_text(strip=True))
                    offers = d.get("offers") if isinstance(d, dict) else None
                    if isinstance(offers, dict):
                        price = offers.get("price") or offers.get("lowPrice")
                    elif isinstance(offers, list) and offers:
                        price = offers[0].get("price")
                except Exception:
                    pass
                if price:
                    break
            if price is None:
                m = __import__("re").search(r"([\d\.]+,\d{2})\s*TL", html)
                if m:
                    from scraper import safe_float
                    price = safe_float(m.group(1) + " TL")
            image = ""
            m = soup.select_one("meta[property='og:image']")
            if m:
                image = m.get("content", "")
            return {"name": name.strip()[:200], "price": price, "image_url": image, "url": url}
        except Exception:
            return None

    def normalize(self, raw):
        return Offer(
            marketplace=self.name,
            seller_name="generic",
            price=float(raw.get("price") or 0),
            url=raw.get("url", ""),
            image_url=raw.get("image_url", ""),
        )

class SimpleMarketplaceAdapter(GenericAdapter):
    """JSON-LD/fiyat regex tabanlı hafif adaptör; domain bazlı kayıt için."""
    name = "simple"
    label = "Simple"
    search_url = ""
    search_param = "q"
    domains = ()

    def search(self, query, limit=10):
        if not self.search_url:
            return []
        try:
            from services.fetcher import fetch_html
            if "{query}" in self.search_url:
                from urllib.parse import quote_plus
                url = self.search_url.replace("{query}", quote_plus(str(query)))
                res = fetch_html(url, timeout=20, allow_playwright=True)
            else:
                res = fetch_html(self.search_url, params={self.search_param: query}, timeout=20, allow_playwright=True)
            html = res.get("html") or ""
            status = int(res.get("status") or 0)
            final_url = res.get("url") or self.search_url
            if status >= 400 or not html:
                return []
            from urllib.parse import urljoin, urlparse
            base = f"{urlparse(final_url).scheme}://{urlparse(final_url).netloc}"
            parsed = parse_cards(html, self.name, base, limit=limit)
            if parsed:
                return parsed
            out = []
            for m in re.finditer(r'href="([^"]+)"', html, re.I):
                href = m.group(1)
                hl = href.lower()
                if any(x in hl for x in ["/arama", "/search", "/kategori", "javascript:", "#", "yardim", "iletisim", "/blog", "/kampanya", "/hesabim", "/account", "/login", "/sepet", "/cart", "/favori", "/wishlist", "/karsilastir", "/uyelik", "/pages/", "/page/", "/icerik/", "/destek", "/musteri-hizmetleri","/collections/"]):
                    continue
                path_only = urlparse(href).path.lower() if '://' in href or href.startswith('/') else href.lower().split('?')[0]
                if any(path_only.endswith(ext) for ext in ['.jpg','.jpeg','.png','.webp','.gif','.svg','.css','.js','.ico','.woff','.woff2','.ttf']):
                    continue
                if 'cdn' in hl.split('/')[2] if len(hl.split('/'))>2 else False:
                    continue
                # kategori/landing ele
                if re.search(r"urunleri-k-|/k-[a-z0-9]+|category|kategori|/kampanya|/blog|/yardim|/iletisim", hl):
                    continue
                is_product = any(x in hl for x in ["-p-", "/pd/", "/p/", "/urun/", "/product/", "/dp/"])
                is_product = is_product or bool(re.search(r"-\d{5,}(?:[/?#]|$)", hl))
                is_product = is_product or bool(re.search(r"-kcm\d+", hl))
                is_product = is_product or bool(re.search(r"[?&](?:productid|pid|sku|id)=\d+", hl))
                is_product = is_product or (hl.endswith('.html') and '/' in hl.lstrip('/'))
                # slug tabanlı ürün: /kategori/uzun-urun-adi-slug
                if not is_product:
                    path = urlparse(href).path if '://' in href else href
                    segs = [x for x in path.split('/') if x]
                    last = segs[-1] if segs else ''
                    if len(segs) >= 2 and len(last) >= 25 and last.count('-') >= 3:
                        if not re.search(r'(kategori|category|blog|yardim|iletisim|kampanya|marka|liste)', hl):
                            is_product = True
                if not is_product:
                    continue
                # cok genel .html'leri ele
                if hl.endswith('.html') and '/' not in hl.lstrip('/'):
                    continue
                full = urljoin(base, href)
                if urlparse(full).netloc.endswith(urlparse(base).netloc.replace("www.", "")):
                    out.append({"url": full, "name": full.split("/")[-1][:100]})
                if len(out) >= limit * 3:
                    break
            seen=set(); uniq=[]
            for o in out:
                if o["url"] in seen: continue
                seen.add(o["url"]); uniq.append(o)
            # JS render gerekebilen sayfalarda: httpx sonucu boşsa Playwright dene
            if not uniq and res.get("method") == "httpx" and status == 200:
                try:
                    from services.fetcher import fetch_html_playwright
                    pw_html, pw_status, pw_url = fetch_html_playwright(final_url, timeout_ms=25000, wait_ms=2000)
                    if pw_html and len(pw_html) > len(html) * 0.5:
                        html2 = pw_html
                        base2 = f"{urlparse(pw_url or final_url).scheme}://{urlparse(pw_url or final_url).netloc}"
                        out2=[]
                        for m in re.finditer(r'href="([^"]+)"', html2, re.I):
                            href=m.group(1); hl=href.lower()
                            if any(x in hl for x in ["/arama","/search","/kategori","javascript:","#","yardim","iletisim","/blog","/kampanya","/hesabim","/account","/login","/sepet","/cart","/favori","/wishlist","/karsilastir","/uyelik","/pages/","/page/","/icerik/","/destek","/musteri-hizmetleri"]):
                                continue
                            po=urlparse(href).path.lower() if '://' in href or href.startswith('/') else href.lower().split('?')[0]
                            if any(po.endswith(ext) for ext in ['.jpg','.jpeg','.png','.webp','.gif','.svg','.css','.js','.ico','.woff','.woff2','.ttf']):
                                continue
                            if 'cdn' in hl.split('/')[2] if len(hl.split('/'))>2 else False:
                                continue
                            is_product = any(x in hl for x in ["-p-", "/pd/", "/p/", "/urun/", "/product/", "/dp/"])
                            is_product = is_product or bool(re.search(r"-\d{5,}(?:[/?#]|$)", hl))
                            is_product = is_product or bool(re.search(r"-kcm\d+", hl))
                            is_product = is_product or bool(re.search(r"[?&](?:productid|pid|sku|id)=\d+", hl))
                            is_product = is_product or (hl.endswith('.html') and '/' in hl.lstrip('/'))
                            if not is_product:
                                path2 = urlparse(href).path if '://' in href else href
                                segs=[x for x in path2.split('/') if x]
                                last=segs[-1] if segs else ''
                                if len(segs)>=2 and len(last)>=25 and last.count('-')>=3 and not re.search(r'(kategori|category|blog|yardim|iletisim|kampanya|marka|liste)',hl):
                                    is_product=True
                            if not is_product: continue
                            full=urljoin(base2, href)
                            if urlparse(full).netloc.endswith(urlparse(base2).netloc.replace("www.","")):
                                out2.append({"url":full,"name":full.split("/")[-1][:100]})
                            if len(out2)>=limit*3: break
                        for o in out2:
                            if o["url"] in seen: continue
                            seen.add(o["url"]); uniq.append(o)
                except Exception:
                    pass
            return uniq[:limit]
        except Exception:
            return []


LABEL_OVERRIDES = {
    "amazon_tr": "Amazon TR", "pttavm": "PTTAVM", "lcw": "LC Waikiki", "hm": "H&M",
    "dr": "D&R", "bim": "BİM", "a101": "A101", "sok": "ŞOK", "mrdiy": "MR.DIY",
    "ebebek": "ebebek", "ciceksepeti": "ÇiçekSepeti", "koctas": "Koçtaş",
    "bauhaus": "Bauhaus", "teknosa": "Teknosa", "vatan": "Vatan Bilgisayar",
    "mediamarkt": "MediaMarkt", "carrefoursa": "CarrefourSA", "file_market": "File Market",
    "macrocenter": "Macro Center", "hakmar": "Hakmar Express", "mopas": "Mopaş",
    "cagri_market": "Çağrı Market", "happycenter": "Happy Center", "tekzen": "Tekzen",
    "praktiker": "Praktiker", "defacto": "DeFacto", "boyner": "Boyner", "koton": "Koton",
    "mavi": "Mavi", "flo": "FLO", "civil": "Civil", "decathlon": "Decathlon",
    "ikea": "IKEA", "vivense": "Vivense", "bellona": "Bellona", "gratis": "Gratis",
    "watsons": "Watsons", "rossmann": "Rossmann", "sephora": "Sephora",
    "kitapyurdu": "Kitapyurdu", "idefix": "İdefix", "petlebi": "Petlebi",
    "evkur": "Evkur", "vestel": "Vestel", "arcelik": "Arçelik", "n11": "N11",
    "pazarama": "Pazarama", "trendyol": "Trendyol", "akakce": "Akakçe",
    "hepsiburada": "Hepsiburada", "generic": "Diğer Mağaza (URL)",
    "toyzzshop": "Toyzz Shop", "lego": "LEGO", "eveshop": "Eve Shop",
    "yvesrocher": "Yves Rocher", "yatas": "Yataş", "kelebek": "Kelebek",
    "linens": "Linens", "chakra": "Chakra", "macka": "Maçka", "zara": "Zara",
    "mango": "Mango", "beymen": "Beymen", "vakko": "Vakko", "penti": "Penti",
    "massimodutti": "Massimo Dutti", "flormar": "Flormar", "dyo": "DYO",
    "nike": "Nike", "adidas": "Adidas", "puma": "Puma", "skechers": "Skechers",
    "superstep": "SuperStep", "intersport": "Intersport", "sportive": "Sportive",
}

def _nice_label(name: str) -> str:
    if name in LABEL_OVERRIDES:
        return LABEL_OVERRIDES[name]
    return name.replace('_', ' ').strip().title()


def _mk_simple(name, search_url="", search_param="q", domains=(), active_search=False, label=None, degraded=False, degraded_reason=""):
    cls = type(f"{name.title().replace('_','')}Adapter", (SimpleMarketplaceAdapter,), {})
    inst = cls()
    inst.name = name
    inst.label = label or _nice_label(name)
    inst.search_url = search_url
    inst.search_param = search_param
    inst.domains = tuple(domains)
    inst.active_search = bool(active_search)
    inst.degraded = bool(degraded)
    inst.degraded_reason = str(degraded_reason or "")
    return inst


# (name, search_url, search_param, domains, active_search)
# active_search=True: search_all'a dahil (dusuk sayi tutulur). False: sadece on-demand fetch/URL.
SIMPLE_STORE_CONFIGS = [
    # Aktif arama (ilk 20) - yuksek hacimli pazaryerler
    ("n11", "https://www.n11.com/arama", "q", ("n11.com",), True),
    ("amazon_tr", "https://www.amazon.com.tr/s", "k", ("amazon.com.tr",), False, True, "Yakinda - 503 bot korumasi"),
    ("pazarama", "https://www.pazarama.com/arama", "q", ("pazarama.com",), True),
    ("ciceksepeti", "https://www.ciceksepeti.com/arama", "query", ("ciceksepeti.com",), True),
    ("pttavm", "https://www.pttavm.com/arama", "q", ("pttavm.com",), True),
    ("teknosa", "https://www.teknosa.com/arama/", "q", ("teknosa.com",), False, True, "Yakinda - bot korumasi (403)"),
    ("vatan", "https://www.vatanbilgisayar.com/arama/{query}/", "q", ("vatanbilgisayar.com",), True),
    ("mediamarkt", "https://www.mediamarkt.com.tr/tr/search.html", "query", ("mediamarkt.com.tr",), True),
    ("migros", "https://www.migros.com.tr/arama", "q", ("migros.com.tr",), True),
    ("carrefoursa", "https://www.carrefoursa.com/search/", "q", ("carrefoursa.com",), True),
    ("lcw", "https://www.lcw.com/arama", "q", ("lcw.com", "lcwaikiki.com"), False, False, "Cloudflare/403 bot korumasi"),
    ("boyner", "https://www.boyner.com.tr/search", "q", ("boyner.com.tr",), False, True, "Yakinda - JS skeleton"),
    ("defacto", "https://www.defacto.com.tr/arama", "q", ("defacto.com.tr",), True),
    ("koctas", "https://www.koctas.com.tr/search", "q", ("koctas.com.tr",), True),
    ("evkur", "https://www.evkur.com.tr/arama", "q", ("evkur.com.tr",), True),
    ("ebebek", "https://www.e-bebek.com/search", "text", ("e-bebek.com",), True),
    ("gratis", "https://www.gratis.com/search", "q", ("gratis.com",), False, True, "Yakinda - sonuc yok"),
    # On-demand / fallback (arama varsayilan kapali)
    ("incehesap", "https://www.incehesap.com/ara", "q", ("incehesap.com",), False, False, "Arama sonuclari JS/XHR; urun linki parse edilemiyor"),
    ("itopya", "https://www.itopya.com/Arama", "s", ("itopya.com",), False, False, "Arama endpointi 404/dinamik; site-ozel adapter gerekli"),
    ("gamegaraj", "https://www.gamegaraj.com/arama", "q", ("gamegaraj.com",), False),
    ("sinerji", "https://www.sinerji.gen.tr/arama", "q", ("sinerji.gen.tr","sinerji.com.tr"), False, False, "Arama sonucu urun link paterni uyumsuz"),
    ("a101", "https://www.a101.com.tr/arama/", "q", ("a101.com.tr",), False),
    ("bim", "", "q", ("bim.com.tr",), False),
    ("sok", "", "q", ("sokmarket.com.tr",), False),
    ("koton", "https://www.koton.com/tum-urunler", "q", ("koton.com",), False),
    ("mavi", "https://www.mavi.com/search", "q", ("mavi.com",), False),
    ("flo", "https://www.flo.com.tr/search", "q", ("flo.com.tr",), False),
    ("civil", "https://www.civilim.com/search", "q", ("civilim.com","civil.com.tr"), False),
    ("decathlon", "https://www.decathlon.com.tr/search", "Ntt", ("decathlon.com.tr",), False, False, "Cloudflare/403 bot korumasi"),
    ("ikea", "https://www.ikea.com.tr/arama", "q", ("ikea.com.tr",), False),
    ("bauhaus", "https://www.bauhaus.com.tr/search", "q", ("bauhaus.com.tr",), False),
    ("vivense", "https://www.vivense.com/arama", "q", ("vivense.com",), False),
    ("bellona", "https://www.bellona.com.tr/arama", "q", ("bellona.com.tr",), False),
    ("watsons", "https://www.watsons.com.tr/search", "text", ("watsons.com.tr",), False),
    ("rossmann", "https://www.rossmann.com.tr/arama", "q", ("rossmann.com.tr",), False),
    ("sephora", "https://www.sephora.com.tr/search", "q", ("sephora.com.tr",), False),
    ("trendyolmilla", "", "q", ("trendyol-milla.com",), False),
    ("civilbebek", "", "q", ("civil.com.tr",), False),
    ("toysrus", "", "q", ("toysrus.com.tr",), False),
    ("dr", "https://www.dr.com.tr/search", "q", ("dr.com.tr",), False),
    ("kitapyurdu", "https://www.kitapyurdu.com/index.php", "route=product/search&filter_name", ("kitapyurdu.com",), False),
    ("idefix", "https://www.idefix.com/search", "q", ("idefix.com",), False),
    ("petlebi", "https://www.petlebi.com/arama", "q", ("petlebi.com",), False),
    ("kopeksepeti", "", "q", ("kopeksepeti.com",), False),
    ("autodoc", "", "q", ("autodoc.com.tr",), False),
    ("vestel", "https://www.vestel.com.tr/arama", "q", ("vestel.com.tr",), False),
    ("arcelik", "https://www.arcelik.com.tr/arama", "q", ("arcelik.com.tr",), False),
    # Ek 49 kayit (100'e tamamlamak icin) - on-demand fetch/fallback
    ("network", "https://www.network.com.tr/search", "q", ("network.com.tr",), False),
    ("bershka", "https://www.bershka.com/tr/arama", "q", ("bershka.com",), False),
    ("pullbear", "https://www.pullandbear.com/tr/arama", "q", ("pullandbear.com",), False),
    ("stradivarius", "https://www.stradivarius.com/tr/arama", "q", ("stradivarius.com",), False),
    ("hm", "https://www2.hm.com/tr_tr/search-results.html", "q", ("hm.com",), False),
    ("adidas", "https://www.adidas.com.tr/search", "q", ("adidas.com.tr",), False),
    ("nike", "https://www.nike.com/tr/w", "q", ("nike.com",), False),
    ("puma", "https://tr.puma.com/arama", "q", ("puma.com",), False),
    ("skechers", "https://www.skechers.com.tr/arama", "q", ("skechers.com.tr",), False),
    ("colins", "https://www.colins.com.tr/arama", "q", ("colins.com.tr",), False),
    ("englishhome", "https://www.englishhome.com/arama", "q", ("englishhome.com",), False),
    ("madamecoco", "https://www.madamecoco.com/arama", "q", ("madamecoco.com",), False),
    ("karaca", "https://www.karaca.com/arama", "q", ("karaca.com",), False),
    ("bernardo", "https://www.bernardo.com.tr/arama", "q", ("bernardo.com.tr",), False),
    ("yatsan", "https://www.yatsan.com/arama", "q", ("yatsan.com",), False),
    ("istikbal", "https://www.istikbal.com.tr/arama", "q", ("istikbal.com.tr",), False),
    ("mondi", "https://www.mondi.com.tr/arama", "q", ("mondi.com.tr",), False),
    ("enzahome", "https://www.enzahome.com.tr/arama", "q", ("enzahome.com.tr",), False),
    ("dogtas", "https://www.dogtas.com/arama", "q", ("dogtas.com",), False),
    ("modalife", "https://www.modalife.com/arama", "q", ("modalife.com",), False),
    ("tepehome", "https://www.tepehome.com.tr/arama", "q", ("tepehome.com.tr",), False),
    ("mediamarkt_outlet", "", "q", ("mediamarkt.com.tr",), False),
    ("turkcellpasaj", "https://www.turkcell.com.tr/pasaj/arama", "q", ("turkcell.com.tr",), False),
    ("vodafonehersey", "https://hersey.vodafone.com.tr/arama", "q", ("vodafone.com.tr",), False),
    ("samsung_tr", "https://www.samsung.com/tr/search/", "searchvalue", ("samsung.com",), False),
    ("apple_tr", "", "q", ("apple.com",), False),
    ("xiaomi_tr", "", "q", ("mi.com",), False),
    ("hp_tr", "https://www.hp.com/tr-tr/shop/search.aspx", "q", ("hp.com",), False),
    ("lenovo_tr", "https://www.lenovo.com/tr/tr/search", "fq", ("lenovo.com",), False),
    ("monster", "https://www.monsternotebook.com.tr/arama", "q", ("monsternotebook.com.tr",), False),
    ("casper", "https://www.casper.com.tr/arama", "q", ("casper.com.tr",), False),
    ("canon_tr", "", "q", ("canon.com.tr",), False),
    ("epson_tr", "", "q", ("epson.com.tr",), False),
    ("dyson_tr", "", "q", ("dyson.com.tr",), False),
    ("philips_tr", "", "q", ("philips.com.tr",), False),
    ("bosch_tr", "", "q", ("bosch-home.com.tr",), False),
    ("profilo", "", "q", ("profilo.com",), False),
    ("fakir", "", "q", ("fakir.com.tr",), False),
    ("karaca_home", "https://www.karaca.com/arama", "q", ("karaca-home.com",), False),
    ("mudo", "https://www.mudo.com.tr/arama", "q", ("mudo.com.tr",), False),
    ("yargici", "https://www.yargici.com/arama", "q", ("yargici.com",), False),
    ("uspolo", "https://tr.uspoloassn.com/arama", "q", ("uspoloassn.com",), False),
    ("lacoste_tr", "https://www.lacoste.com.tr/arama", "q", ("lacoste.com.tr",), False),
    ("superstep", "https://www.superstep.com.tr/arama", "q", ("superstep.com.tr",), False),
    ("intersport", "https://www.intersport.com.tr/arama", "q", ("intersport.com.tr",), False),
    ("sportive", "https://www.sportive.com.tr/arama", "q", ("sportive.com.tr",), False),
    ("macrocenter", "https://www.macrocenter.com.tr/arama", "q", ("macrocenter.com.tr",), False),
    ("happycenter", "", "q", ("happycenter.com.tr",), False),
    ("filemarket", "", "q", ("file.com.tr",), False),

    ("file_market", "https://www.file.com.tr/arama", "q", ("file.com.tr",), False),
    ("hakmar", "https://www.hakmarexpress.com.tr/arama", "q", ("hakmarexpress.com.tr",), False),
    ("mopas", "https://www.mopas.com.tr/arama", "q", ("mopas.com.tr",), False),
    ("cagri_market", "https://www.cagri.com.tr/arama", "q", ("cagri.com.tr",), False),
    ("tekzen", "https://www.tekzen.com.tr/arama", "q", ("tekzen.com.tr",), False),
    ("praktiker", "https://www.praktiker.com.tr/arama", "q", ("praktiker.com.tr",), False),
    ("penti", "https://www.penti.com/arama", "q", ("penti.com",), False),
    ("zara", "https://www.zara.com/tr/tr/search", "searchTerm", ("zara.com",), False),
    ("massimodutti", "https://www.massimodutti.com/tr/arama", "q", ("massimodutti.com",), False),
    ("mango", "https://shop.mango.com/tr/tr/search", "q", ("mango.com",), False),
    ("beymen", "https://www.beymen.com/search", "q", ("beymen.com",), False),
    ("vakko", "https://www.vakko.com/search", "q", ("vakko.com",), False),
    ("toyzzshop", "https://www.toyzzshop.com.tr/arama", "q", ("toyzzshop.com.tr",), False),
    ("lego", "https://www.lego.com/tr-tr/search", "q", ("lego.com",), False),
    ("dyo", "", "q", ("dyo.com.tr",), False),
    ("eveshop", "https://www.eveshop.com.tr/arama", "q", ("eveshop.com.tr",), False),
    ("yvesrocher", "https://www.yvesrocher.com.tr/arama", "q", ("yvesrocher.com.tr",), False),
    ("flormar", "https://www.flormar.com/arama", "q", ("flormar.com",), False),
    ("mrdiy", "https://www.mrdiy.com/tr/search", "q", ("mrdiy.com",), False),
    ("yatas", "https://www.yatsan.com/arama", "q", ("yatsan.com",), False),
    ("kelebek", "https://www.kelebek.com/arama", "q", ("kelebek.com",), False),
    ("linens", "https://www.linens.com.tr/arama", "q", ("linens.com.tr",), False),
    ("chakra", "https://www.chakra.com.tr/arama", "q", ("chakra.com.tr",), False),
    ("macka", "", "q", ("macka.com.tr",), False),
]


ADAPTERS = {
    "trendyol": TrendyolAdapter(),
    "akakce": AkakceAdapter(),
    "hepsiburada": HepsiburadaAdapter(),
}
ADAPTERS["hepsiburada"].degraded = False
ADAPTERS["hepsiburada"].degraded_reason = ""

for _cfg in SIMPLE_STORE_CONFIGS:
    _name, _url, _param, _domains, _active = _cfg[:5]
    _degraded = bool(_cfg[5]) if len(_cfg) > 5 else False
    _reason = str(_cfg[6]) if len(_cfg) > 6 else ""
    ADAPTERS[_name] = _mk_simple(_name, _url, _param, _domains, _active, degraded=_degraded, degraded_reason=_reason)
# Migros: public search API (Playwright ag yakalamasi ile tespit edildi)
def _migros_search(query, limit=10):
    try:
        import httpx
        from services.search_cards import parse_migros_api
        r = httpx.get("https://www.migros.com.tr/rest/search/screens/products",
                      params={"q": query}, timeout=20,
                      headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json",
                               "Referer": "https://www.migros.com.tr/arama?q=" + str(query)})
        if r.status_code == 200:
            rows = parse_migros_api(r.json(), limit=limit)
            if rows:
                return rows
    except Exception:
        pass
    a = ADAPTERS.get("migros")
    if a:
        return SimpleMarketplaceAdapter.search(a, query, limit=limit)
    return []

ADAPTERS["migros"].search = _migros_search

# reverse-api-engineer ile cikarilan API'ler: once API, sonra eski HTML/parse fallback.
def _make_rae_search(site, original):
    def _search(query, limit=10):
        try:
            from services.api_clients_bridge import search_site
            rows = search_site(site, query, limit=limit)
            if rows:
                return rows
        except Exception:
            pass
        return original(query, limit=limit) if original else []
    return _search


for _site in ("n11", "ciceksepeti", "pttavm", "vatan", "mediamarkt", "teknosa"):
    _adapter = ADAPTERS.get(_site)
    if _adapter is not None:
        ADAPTERS[_site].search = _make_rae_search(_site, _adapter.search)
        ADAPTERS[_site].degraded = False
        ADAPTERS[_site].degraded_reason = ""
        ADAPTERS[_site].active_search = True

ADAPTERS["generic"] = GenericAdapter()
ADAPTERS["generic"].degraded = True
ADAPTERS["generic"].degraded_reason = "Yakinda - genel fallback"

# Arama su an sadece API'si dogrulanmis 8 siteyle yapilir (digerleri kayitli kalir).
API_SEARCH_SITES = (
    "trendyol", "hepsiburada", "n11", "ciceksepeti",
    "pttavm", "vatan", "mediamarkt", "teknosa",
)
ACTIVE_SEARCH_ADAPTERS = list(API_SEARCH_SITES)


def get_active_search_adapters():
    """Aktif arama adaptörleri: API'leri calisan 8 site.

    Test/mock gibi ADAPTERS'in tamamen degistirildigi durumlarda tum
    kayitli adaptorlere duser; boylece registry bos kalmaz.
    """
    if all(name in ADAPTERS for name in API_SEARCH_SITES):
        return list(API_SEARCH_SITES)
    return list(ADAPTERS.keys())


def _is_real_product(item: Dict[str, Any]) -> bool:
    """Filtre sayfalarindan gelen slug/kategori/click artiklarini eler.

    Sadece gercek urun kartlari (pozitif fiyat + makul urun adi + urun URL'si)
    arama sonuclarina girer. Böylece "mockdata" görünümlü satirlar olusmaz.
    """
    if not isinstance(item, dict):
        return False
    url = str(item.get("url") or "")
    name = str(item.get("name") or "").strip()
    raw_price = item.get("price", item.get("current_price"))
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        return False
    if price <= 0 or not name or len(name) < 2:
        return False
    low = name.lower()
    bad_tokens = ("?_encoding", "click?", "?ie=", "&spc=", "ref_=", "has-promotion",
                  "waw_keyword", "fiyati,", "-fiyati", "?dib=", "node=")
    if any(t in low for t in bad_tokens):
        return False
    if re.search(r"(^|[-_,\s])\d{6,}$", low):
        return False
    low_url = url.lower()
    if not low_url or not low_url.startswith("http"):
        return False
    if re.search(r"/(genel|kesfet|content|kurumsal|b|sspa/click)/", low_url):
        return False
    if "sspa/click" in low_url or "?_encoding" in low_url or "ref_=nav" in low_url:
        return False
    return True


def _clean_name(name: str) -> str:
    """Slug tabanli urun adini okunabilir hale getirir."""
    name = re.sub(r"[?&].*$", "", str(name or "")).strip()
    name = re.sub(r"\.html$", "", name, flags=re.I)
    name = re.sub(r"[,\s]+\d{6,}$", "", name)
    name = name.replace("-", " ").replace("_", " ").replace("  ", " ").strip()
    if not name:
        return name
    return name[:1].upper() + name[1:]


def _norm_name(name: str) -> str:
    """Urun adini karsilastirma icin normalize eder (Turkce karakler + model/ebat)."""
    import unicodedata
    s = str(name or "").lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # ayni urunun farkli satici/variant adlarinda ortak kisim: marka + model + ebat
    tokens = [t for t in s.split() if not t.isdigit() or len(t) >= 3]
    return " ".join(tokens)[:80]


def _canonical_url(url: str) -> str:
    """Sorgu parametrelerini atar (ayni urun farkli utm/waw_keyword ile geliyor)."""
    from urllib.parse import urlsplit, urlunsplit
    try:
        u = urlsplit(str(url or ""))
        path = u.path.rstrip("/")
        return urlunsplit((u.scheme, u.netloc.lower(), path, "", ""))
    except Exception:
        return str(url or "")


def dedupe_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ayni urunun tekrar eden kartlarini birlestirir; en dusuk fiyati secer."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        key = _norm_name(item.get("name"))
        if not key:
            continue
        groups.setdefault(key, []).append(item)

    out = []
    for key, group in groups.items():
        # once URL'ye gore tekrar edenleri ele (ayni magaza, ayni urun)
        by_url = {}
        for item in group:
            u = _canonical_url(item.get("url"))
            cur = by_url.get(u)
            if not cur or float(item.get("price") or 0) < float(cur.get("price") or 0):
                by_url[u] = item
        group = list(by_url.values())
        # ayni magazada ayni ad varsa en ucuzu tut
        by_market = {}
        for item in group:
            mk = item.get("marketplace") or "?"
            cur = by_market.get(mk)
            if not cur or float(item.get("price") or 0) < float(cur.get("price") or 0):
                by_market[mk] = item
        group = list(by_market.values())
        # en dusuk fiyatli karti ana kart yap, diger magazalari teklif olarak ekle
        group.sort(key=lambda r: float(r.get("price") or 0))
        primary = dict(group[0])
        offers = []
        seen_mk = {primary.get("marketplace")}
        for other in group[1:]:
            mk = other.get("marketplace")
            if mk in seen_mk:
                continue
            seen_mk.add(mk)
            offers.append({
                "marketplace": mk,
                "price": float(other.get("price") or 0),
                "url": other.get("url"),
                "image_url": other.get("image_url"),
            })
        primary["offers"] = offers
        primary["store_count"] = 1 + len(offers)
        out.append(primary)
    out.sort(key=lambda r: (-(r.get("store_count") or 1), float(r.get("price") or 0)))
    return out


def search_all(query, limit=5, active_only=True, category=None):
    """Adaptörlerde arama yapar ve sonuclari birlestirir.

    active_only=True varsayılanı hedef siteleri yormamak için sadece aktif arama
    adaptörlerini kullanır. active_only=False verilirse tüm kayıtlı adaptörler denenir.
    """
    out = []
    seen = set()
    names = get_active_search_adapters() if active_only else list(ADAPTERS.keys())
    # Kategori filtresi sadece API'siz/eski adaptorler icin anlamliydi.
    # 8 API'li site hizli JSON dondurdugu icin hepsi sorgulanir ve parse edilir;
    # boylece "matkap"/"ruj" gibi sorgularda kategori yanlis tespit edilse de
    # sonuc bos kalmaz. (active_only=False ile tum siteler filtrelenebilir.)
    if category and not active_only:
        allowed = set(sites_for(category))
        names = [n for n in names if n in allowed]

    def _run(name):
        adapter = ADAPTERS.get(name)
        if not adapter:
            return name, []
        try:
            return name, (adapter.search(query, limit=limit) or [])
        except Exception:
            return name, []

    # Paralel calisma VM'de SEGV'ye yol actigi icin sirali calisir.
    # Her domain'e arama basina tek istek yapilir (fetcher throttle+cache).
    for name in names:
        name, rows = _run(name)
        # rows isteginde asagidaki dongu kullanilir
        for item in rows:
            if not _is_real_product(item):
                continue
            item["name"] = _clean_name(item.get("name"))
            key = item.get("url") or item.get("name")
            if not key or key in seen:
                continue
            seen.add(key)
            item.setdefault("marketplace", name)
            out.append(item)
    return dedupe_items(out)[:200]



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