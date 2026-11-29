"""Site-ozel arama sonucu kartlari (ad, fiyat, gorsel, url).

Hedef siteleri yormamak icin HTML sadece services.fetcher uzerinden alinir
(domain throttle + 120sn cache). Bu modul sadece parse eder, ag istegi yapmaz.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scraper import safe_float


PRICE_RE = re.compile(r"(\d[\d\s.,]*)\s*(?:TL|₺)", re.I)


def parse_price(value: Any) -> float | None:
    """Turkce fiyat formatlarini guvenli float'a cevirir."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).replace("\xa0", " ").upper()
    s = s.replace("TL", " ").replace("₺", " ").replace("SEPETTE", " ")
    s = re.sub(r"[^\d.,]", "", s)
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        parts = s.split(",")
        if len(parts) > 2:
            s = "".join(parts[:-1]) + "." + parts[-1]
        elif len(parts) == 2 and len(parts[1]) <= 2:
            s = parts[0] + "." + parts[1]
        else:
            s = s.replace(",", "")
    elif "." in s:
        parts = s.split(".")
        if len(parts) == 2 and len(parts[1]) == 3:
            s = s.replace(".", "")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if v > 0 else None


def _first_price(text: str) -> float | None:
    m = PRICE_RE.search(text or "")
    if not m:
        return None
    return parse_price(m.group(1))


def _clean_name(text: str) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = re.sub(r"^\d+[.,]\d+\s+", "", s)
    s = re.sub(r"\s*(?:Sepete Ekle|Kargo Bedava|Hızlı Bakış|En çok Satan|\d+\.\s*ürün).*$", "", s, flags=re.I)
    return s[:160]


def _walk(obj: Any) -> Iterable[dict]:
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def parse_jsonld(soup: BeautifulSoup) -> List[dict]:
    """JSON-LD ItemList / Product kartlarini cikarir."""
    out: List[dict] = []
    for el in soup.select('script[type="application/ld+json"]'):
        raw = el.string or el.get_text() or ""
        try:
            data = json.loads(raw)
        except Exception:
            continue
        for node in _walk(data):
            typ = str(node.get("@type") or "")
            if "Product" not in typ and "ListItem" not in typ:
                continue
            item = node.get("item") if "ListItem" in typ else node
            if not isinstance(item, dict):
                continue
            name = _clean_name(item.get("name") or "")
            url = str(item.get("url") or "")
            image = item.get("image") or ""
            if isinstance(image, list):
                image = image[0] if image else ""
            if isinstance(image, dict):
                image = image.get("url") or ""
            offer = item.get("offers") or {}
            if isinstance(offer, list):
                offer = offer[0] if offer else {}
            price = parse_price(offer.get("price") if isinstance(offer, dict) else None)
            price = price or parse_price(item.get("price"))
            if name and url and price:
                out.append({"url": url, "name": name, "price": price, "image_url": str(image)[:500]})
    return out


def _finalize(rows: List[dict], base: str, limit: int) -> List[dict]:
    seen = set()
    out = []
    for r in rows:
        url = r.get("url") or ""
        if url and not url.startswith("http"):
            url = urljoin(base, url)
        name = _clean_name(r.get("name") or "")
        price = parse_price(r.get("price"))
        if not url or not name or not price:
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "name": name, "price": price, "image_url": str(r.get("image_url") or "")[:500]})
        if len(out) >= limit:
            break
    return out


def parse_cards(html: str, site: str, base: str, limit: int = 10) -> List[dict]:
    """Verilen site icin arama kartlarini parse eder."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    rows = parse_jsonld(soup)
    if len(rows) >= limit:
        return _finalize(rows, base, limit)

    sel: List[str] = []
    name_sel = price_sel = img_sel = link_sel = ""
    if site == "trendyol":
        sel = ["[class*=product-card]"]
        name_sel, price_sel, img_sel, link_sel = "img", "[class*=price]", "img", "a[href]"
    elif site == "akakce":
        sel = ['a[href*="-fiyati,"]']
        name_sel, price_sel, img_sel, link_sel = "", ".pt_v8", "img", ""
    elif site == "amazon_tr":
        sel = ["div[data-asin]"]
        name_sel, price_sel, img_sel, link_sel = "h2", ".a-offscreen", "img.s-image", 'a[href*="/dp/"]'
    elif site == "pazarama":
        sel = ['[data-testid="listing-product-card-grid"]']
        name_sel, price_sel, img_sel, link_sel = "a[title]", "", "img", "a[href]"
    elif site == "ciceksepeti":
        sel = ["a[data-cs-product-box]"]
        name_sel, price_sel, img_sel, link_sel = '[data-cs-pb-name]', '[data-cs-pb-price-wrapper]', 'img[data-cs-pb-image]', ""
    elif site == "vatan":
        sel = ["a.product-list-link"]
        name_sel, price_sel, img_sel, link_sel = "", "", "img[alt]", ""
    elif site == "migros":
        sel = ["fe-product-card"]
        name_sel, price_sel, img_sel, link_sel = "img[alt]", "", "img", "a.product-link"
    elif site == "carrefoursa":
        sel = [".product-card"]
        name_sel, price_sel, img_sel, link_sel = "h3.item-name", '[itemprop="price"]', "img", "a.product-return"
    elif site == "boyner":
        sel = ["[class*=verticalProduct]"]
        name_sel, price_sel, img_sel, link_sel = "img[alt]", "", "img", "a[href]"
    elif site == "defacto":
        sel = [".product-card[data-documents]"]
    elif site == "koctas":
        sel = ["li.prd"]
        name_sel, price_sel, img_sel, link_sel = 'a[href*="/p/"]', ".prd-price-last", "img[alt]", 'a[href*="/p/"]'
    elif site == "evkur":
        sel = [".product"]
        name_sel, price_sel, img_sel, link_sel = "a.name", "", "img[alt]", "a.name"
    elif site == "ebebek":
        sel = [".product-item"]
        name_sel, price_sel, img_sel, link_sel = "h2", ".product-item__price", "img", "a.product-item-anchor[href]"
    elif site == "gratis":
        sel = ["fe-product-card", "[class*=product-card]"]

    if sel:
        cards: List[Any] = []
        for s in sel:
            cards = soup.select(s)
            if cards:
                break
        for el in cards[: max(limit * 4, 20)]:
            # defacto: JSON icinde fiyat/varlik
            if site == "defacto":
                try:
                    d = json.loads(el.get("data-documents") or "{}")
                except Exception:
                    d = {}
                name = _clean_name(d.get("Name") or "")
                price = parse_price(d.get("DiscountedPrice") or d.get("Price"))
                a = el.find("a", href=True)
                href = a.get("href") if a else ""
                if href and not href.startswith("http"):
                    href = urljoin(base, href)
                img = el.find("img")
                image = ""
                if img:
                    image = img.get("src") or img.get("data-src") or ""
                if not image and d.get("PictureName"):
                    image = "https://dfcdn.defacto.com.tr/catalogItem/" + str(d["PictureName"])
                if name and price and href and "javascript:" not in href:
                    rows.append({"url": href, "name": name, "price": price, "image_url": image})
                continue

            name_el = el.select_one(name_sel) if name_sel else None
            price_el = el.select_one(price_sel) if price_sel else None
            img_el = el.select_one(img_sel) if img_sel else None
            link_el = el.select_one(link_sel) if link_sel else (el if el.name == "a" else el.find("a", href=True))

            name = ""
            if name_el:
                name = name_el.get("alt") or name_el.get("title") or name_el.get_text(" ", strip=True)
            if not name and img_el:
                name = img_el.get("alt") or img_el.get("title") or ""
            if not name and el.get("title"):
                name = el.get("title")
            if not name:
                name = el.get_text(" ", strip=True)[:120]

            price = None
            if price_el:
                price = parse_price(price_el.get("content")) or parse_price(price_el.get_text(" ", strip=True))
            if not price:
                price = _first_price(el.get_text(" ", strip=True))

            image = ""
            if img_el:
                image = img_el.get("src") or img_el.get("data-src") or ""
                if not image:
                    srcset = img_el.get("srcset") or ""
                    if srcset:
                        image = srcset.split(",")[0].strip().split(" ")[0]
            href = ""
            if getattr(el, "name", "") == "a" and el.has_attr("href"):
                href = el.get("href") or ""
            if not href and link_el and getattr(link_el, "has_attr", lambda _k: False)("href"):
                href = link_el.get("href") or ""
            if not href:
                a = el.find("a", href=True)
                href = a.get("href") if a else ""
            if site == "amazon_tr" and "sponsored-ads" in href:
                a2 = el.select_one('a[href*="/dp/"]')
                href = a2.get("href") if a2 else ""
            if name and price and href:
                rows.append({"url": href, "name": name, "price": price, "image_url": image})

    return _finalize(rows, base, limit)


def parse_migros_api(data: dict, limit: int = 10) -> List[dict]:
    """Migros public search API response (network captured via Playwright)."""
    items = ((data.get("data") or {}).get("searchInfo") or {}).get("storeProductInfos") or []
    out = []
    for x in items:
        name = _clean_name(x.get("name") or "")
        # Migros API fiyati kurus cinsinden dondurur (20495 = 204,95 TL)
        price = parse_price(x.get("shownPrice") or x.get("regularPrice"))
        if price and price > 1000:
            price = price / 100.0
        pretty = x.get("prettyName") or ""
        url = "https://www.migros.com.tr/" + str(pretty).lstrip("/") if pretty else ""
        images = x.get("images") or []
        image = ""
        if images and isinstance(images[0], dict):
            urls = images[0].get("urls") or {}
            image = urls.get("PRODUCT_DETAIL") or urls.get("PRODUCT_LIST") or ""
        if name and price and url:
            out.append({"url": url, "name": name, "price": price, "image_url": image})
            if len(out) >= limit:
                break
    return out
