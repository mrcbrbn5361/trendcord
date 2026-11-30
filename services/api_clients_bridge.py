"""reverse-api-engineer ile uretilen public API istemcileri icin ortak kopru.

Her site farkli bir arayuz sunar; bu modul hepsini ayni karta donusturur.
Throttle ve 120sn cache services.fetcher uzerinden uygulanir (site yormama).
"""
from __future__ import annotations

from typing import Any, Dict, List

from services.fetcher import _throttle, _cache_get, _cache_set


def _as_dict(p: Any) -> Dict[str, Any]:
    if hasattr(p, "to_dict"):
        return dict(p.to_dict())
    if hasattr(p, "__dict__"):
        return dict(vars(p))
    return dict(p)


def _pick(d: Dict[str, Any], *keys: str, default=None):
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return default


def _num(v):
    """Turkce fiyat metnini sayiya cevirir ('63.999 TL' -> 63999.0)."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace("TL", "").replace("₺", "").strip()
    s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _normalize(site: str, raw: List[Any]) -> List[Dict[str, Any]]:
    out = []
    for item in raw:
        d = _as_dict(item)
        name = _pick(d, "name", "title", default="")
        if not name:
            continue
        url = _pick(d, "product_url", "url", "link", default="")
        if url and str(url).startswith("/"):
            base = {
                "n11": "https://www.n11.com",
                "ciceksepeti": "https://www.ciceksepeti.com",
                "pttavm": "https://www.pttavm.com",
                "vatan": "https://www.vatanbilgisayar.com",
                "mediamarkt": "https://www.mediamarkt.com.tr",
                "teknosa": "https://www.teknosa.com",
            }.get(site, "")
            url = base + str(url)
        out.append({
            "url": str(url or ""),
            "name": str(name),
            "price": _num(_pick(d, "price", "price_value", "current_price", default=None)),
            "original_price": _num(_pick(d, "old_price", "original_price", "list_price", default=None)),
            "image_url": ("" if "teshir" in str(_pick(d, "image_url", "image", default="") or "").lower()
                          else str(_pick(d, "image_url", "image", default="") or "")),
            "marketplace": site,
            "product_id": str(_pick(d, "product_id", "id", "product_code", "ean", default="") or ""),
            "brand": str(_pick(d, "brand", default="") or ""),
            "rating": _pick(d, "rating", default=None),
            "review_count": _pick(d, "review_count", "rating_count", default=None),
            "seller": str(_pick(d, "seller", "merchant", default="") or ""),
        })
    return out


def _fetch(site: str, query: str, limit: int) -> List[Dict[str, Any]]:
    if site == "n11":
        from services import n11_api
        result = n11_api.N11Client().search(query, page=1)
        raw = getattr(result, "products", None)
        if raw is None:
            raw = (result.to_dict() or {}).get("products", [])
    elif site == "ciceksepeti":
        from services import ciceksepeti_api
        raw = ciceksepeti_api.search(query, page=1)
    elif site == "pttavm":
        from services import pttavm_api
        raw = pttavm_api.PttAvmClient().search_products(query, page=1, size=max(limit, 24))
    elif site == "vatan":
        from services import vatan_api
        raw = vatan_api.search_by_query(query, max_pages=1)
    elif site == "mediamarkt":
        from services import mediamarkt_api
        result = mediamarkt_api.MediaMarktClient().search(query, page=1)
        raw = getattr(result, "products", None)
        if raw is None:
            raw = (result.to_dict() or {}).get("products", [])
    elif site == "teknosa":
        from services import teknosa_api
        raw = teknosa_api.TeknosaClient().search(query, limit=max(limit, 12))
    else:
        return []
    rows = _normalize(site, list(raw or []))[:limit]
    try:
        from services.campaigns import attach_campaigns
        rows = attach_campaigns(site, rows)
    except Exception:
        pass
    return rows


def search_site(site: str, query: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Tek istek/domain, 120sn cache, hata durumunda bos liste."""
    key = f"rae_api:{site}:{str(query).strip().lower()}"
    cached = _cache_get(key)
    rows = (cached or {}).get("rows")
    if not rows:
        try:
            _throttle({
                "n11": "https://www.n11.com/",
                "ciceksepeti": "https://www.ciceksepeti.com/",
                "pttavm": "https://www.pttavm.com/",
                "vatan": "https://www.vatanbilgisayar.com/",
                "mediamarkt": "https://www.mediamarkt.com.tr/",
                "teknosa": "https://www.teknosa.com/",
            }.get(site, "https://example.com/"))
            rows = _fetch(site, query, limit)
            if rows:
                _cache_set(key, {"rows": rows})
        except Exception:
            return []
    return rows[:limit]
