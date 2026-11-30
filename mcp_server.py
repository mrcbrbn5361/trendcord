"""Trendcord MCP server - bağımlılıksız Streamable HTTP (JSON-RPC 2.0).

İstemci örneği:
  { "mcpServers": { "trendcord": { "url": "https://trendcord.miracdeveloper.com.tr/mcp",
    "headers": { "Authorization": "Bearer <TOKEN>" } } } }
"""
import contextvars
import hashlib
import json
import re
import time
from services.akakce import fetch_akakce_product
from services.transparency import das_from_db, timing_from_db
from services.sellers import risk_from_db
from services.reviews import review_from_db
from services.cart import simulate_cart
from services.pricing import parse_pack_size, unit_price
from services.cross_platform import compare_matches

_current_user = contextvars.ContextVar("trendcord_mcp_user", default=None)
_db = None
_bot = None
_scraper = None


def set_instances(db, bot, scraper=None):
    global _db, _bot, _scraper
    _db = db
    _bot = bot
    _scraper = scraper


def current_user_id() -> str:
    uid = _current_user.get()
    if not uid:
        raise RuntimeError("MCP authentication required")
    return str(uid)


def verify_bearer(raw: str) -> str:
    if not raw or len(raw) < 20 or len(raw) > 128 or not re.match(r"^[A-Za-z0-9_-]+$", raw):
        raise PermissionError("invalid_token")
    th = hashlib.sha256(raw.encode()).hexdigest()
    from web.api_mobile import _token_db
    with _token_db() as c:
        row = c.execute(
            "SELECT user_id, expires_at, revoked FROM api_tokens WHERE token_hash=?", (th,)
        ).fetchone()
        if not row:
            raise PermissionError("invalid_token")
        uid, expires_at, revoked = row
        if revoked or time.time() > float(expires_at):
            raise PermissionError("expired_token")
    return str(uid)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
_live_cache = {}
_LIVE_TTL = 300


def _search_products(query: str, limit: int = 10, live: bool = True,
                     min_price: float = 0, max_price: float = 0,
                     sort: str = "relevance", page: int = 1, store: str = "") -> dict:
    """8 canli magaza API'sinde arama (fiyat/filtre/sayfalama/alaka)."""
    limit = max(1, min(int(limit), 50))
    page = max(1, min(int(page or 1), 200))
    out = []

    # 1) Takip edilen urunler
    if _db:
        for p in (_db.search_products(query) or []):
            price = float(p.get("current_price") or 0)
            if min_price and price < float(min_price):
                continue
            if max_price and price > float(max_price):
                continue
            out.append({
                "source": "tracked", "product_id": p.get("product_id"),
                "name": p.get("name"), "current_price": price,
                "image_url": p.get("image_url"), "url": p.get("url"),
                "marketplace": "takip", "relevance_score": 1.0,
            })

    # 2) 8 magazanin canli API havuzu (120 sn cache)
    if live:
        ck = "mcp_live:" + str(query).lower().strip()
        cached = _live_cache.get(ck)
        rows = cached[1] if cached and time.time() - cached[0] < _LIVE_TTL else None
        if rows is None:
            try:
                from services.marketplace import search_all
                rows = search_all(str(query), limit=120) or []
            except Exception:
                rows = []
            _live_cache[ck] = (time.time(), rows)
        for r in rows:
            price = float(r.get("price") or r.get("current_price") or 0)
            if min_price and price < float(min_price):
                continue
            if max_price and price > float(max_price):
                continue
            out.append({
                "source": "live", "product_id": r.get("product_id") or "",
                "name": r.get("name"), "current_price": price,
                "original_price": r.get("original_price"),
                "image_url": r.get("image_url"), "url": r.get("url"),
                "marketplace": r.get("marketplace") or "",
                "rating": r.get("rating"), "review_count": r.get("review_count"),
                "offers": r.get("offers") or [], "store_count": r.get("store_count") or 1,
                "campaign_name": r.get("campaign_name") or "",
                "coupon": r.get("coupon") or "",
                "relevance_score": r.get("relevance_score", 0),
            })

    if store:
        wanted = store.strip().lower()
        out = [r for r in out if wanted in str(r.get("marketplace") or "").lower()
               or any(wanted in str((o or {}).get("marketplace") or "").lower()
                      for o in (r.get("offers") or []))]

    if sort == "price_asc":
        out.sort(key=lambda x: x.get("current_price") or 0)
    elif sort == "price_desc":
        out.sort(key=lambda x: -(x.get("current_price") or 0))
    elif sort == "rating":
        out.sort(key=lambda x: -(float(x.get("rating") or 0)))
    else:
        out.sort(key=lambda x: -(float(x.get("relevance_score") or 0)))

    total = len(out)
    pages = max(1, (total + limit - 1) // limit)
    page = min(page, pages)
    return {
        "query": query, "total": total, "page": page, "pages": pages,
        "per_page": limit, "active_stores": 8, "sort": sort,
        "results": out[(page - 1) * limit: page * limit],
    }


SITE_DOMAINS = {
    "trendyol.com": "trendyol", "hepsiburada.com": "hepsiburada",
    "n11.com": "n11", "ciceksepeti.com": "ciceksepeti",
    "pttavm.com": "pttavm", "vatanbilgisayar.com": "vatan",
    "mediamarkt.com.tr": "mediamarkt", "teknosa.com": "teknosa",
}
SITE_BASES = {v: "https://www." + k for k, v in SITE_DOMAINS.items()}


def _lookup_url(url: str) -> dict:
    """8 magazadan birinin urun linkinden canli urun bilgisi getirir."""
    from urllib.parse import urlparse
    host = (urlparse(str(url)).hostname or "").lower()
    site = None
    for domain, key in SITE_DOMAINS.items():
        if host == domain or host.endswith("." + domain):
            site = key
            break
    if not site:
        return {"ok": False, "error": "invalid_product_url",
                "supported": sorted(SITE_DOMAINS.keys())}

    try:
        from services.fetcher import fetch_html
        from services.search_cards import parse_jsonld
        from bs4 import BeautifulSoup
        res = fetch_html(str(url), timeout=20, allow_playwright=False)
        html = res.get("html") or ""
        cards = parse_jsonld(BeautifulSoup(html, "html.parser"))
        if cards:
            row = cards[0]
            row["marketplace"] = site
            row["product_id"] = ""
            return {"ok": True, **row}
    except Exception:
        pass

    # Trendyol icin mevcut scraper yedegi
    if site == "trendyol" and _scraper:
        try:
            data = _scraper.scrape_product(url)
            if data:
                return {"ok": True, **data, "marketplace": site}
        except Exception:
            pass
    return {"ok": False, "error": "fetch_failed", "site": site}


def _get_product(product_id: str) -> dict:
    """Takip edilen bir ürünün detayını döner."""
    if not _db:
        return {}
    return _db.get_product(product_id) or {}


def _compare_products(product_ids: str) -> dict:
    """Virgülle ayrılmış ürün ID'lerini fiyat/indirim açısından karşılaştırır."""
    if not _db:
        return {}
    items = []
    for pid in [x.strip() for x in str(product_ids).split(",") if x.strip()][:10]:
        p = _db.get_product(pid)
        if p:
            items.append({
                "product_id": p.get("product_id"), "name": p.get("name"),
                "current_price": p.get("current_price"),
                "original_price": p.get("original_price"),
                "discount_pct": p.get("discount_pct"),
            })
    return {
        "products": items,
        "cheapest": min(items, key=lambda x: x.get("current_price") or 0)["product_id"] if items else None,
        "max_discount": max(items, key=lambda x: x.get("discount_pct") or 0)["product_id"] if items else None,
    }


def _list_products(guild_id: str = "", limit: int = 50) -> list:
    uid = current_user_id()
    if not _db:
        return []
    if guild_id:
        return _db.get_all_products(guild_id=str(guild_id), limit=max(1, min(int(limit), 200)))
    return _db.get_all_products(user_id=uid, limit=max(1, min(int(limit), 200)))


def _add_product(url: str, guild_id: str, channel_id: str = "") -> dict:
    uid = current_user_id()
    if not _scraper or not _db:
        return {"ok": False, "error": "service_unavailable"}
    data = _scraper.scrape_product(url)
    if not data or not data.get("product_id"):
        return {"ok": False, "error": "scrape_failed"}
    ok = _db.add_product(data, guild_id, uid, channel_id or "0")
    return {"ok": bool(ok), "product_id": data["product_id"], "name": data.get("name")}


def _delete_product(product_id: str) -> dict:
    uid = current_user_id()
    if not _db:
        return {"ok": False}
    p = _db.get_product(product_id)
    if not p or str(p.get("user_id")) != uid:
        return {"ok": False, "error": "not_found_or_not_owner"}
    return {"ok": bool(_db.delete_product(product_id))}


def _refresh_price(product_id: str) -> dict:
    if not _db or not _scraper:
        return {"ok": False}
    p = _db.get_product(product_id)
    if not p:
        return {"ok": False, "error": "not_found"}
    data = _scraper.scrape_product(p["url"])
    if not data:
        return {"ok": False, "error": "scrape_failed"}
    _db.update_product_price(product_id, data)
    return {"ok": True, "price": data.get("current_price")}


def _price_history(product_id: str, limit: int = 20) -> list:
    return _db.get_product_price_history(product_id, limit=max(1, min(int(limit), 100))) if _db else []


def _create_alert(product_id: str, target_price: float, direction: str = "below", guild_id: str = "0", channel_id: str = "0") -> dict:
    uid = current_user_id()
    if not _db:
        return {"ok": False}
    if direction not in ("below", "above"):
        return {"ok": False, "error": "invalid_direction"}
    aid = _db.add_alert(product_id, uid, guild_id, channel_id, float(target_price), direction)
    return {"ok": bool(aid), "alert_id": aid}


def _list_alerts() -> list:
    return _db.get_user_alerts(current_user_id()) if _db else []


def _delete_alert(alert_id: int) -> dict:
    return {"ok": bool(_db.delete_alert(int(alert_id), current_user_id()))} if _db else {"ok": False}


def _fav_add(product_id: str) -> dict:
    return {"ok": bool(_db.add_favorite(current_user_id(), product_id))} if _db else {"ok": False}


def _fav_remove(product_id: str) -> dict:
    return {"ok": bool(_db.remove_favorite(current_user_id(), product_id))} if _db else {"ok": False}


def _fav_list() -> list:
    return _db.get_favorites(current_user_id()) if _db else []


def _stats() -> dict:
    return _db.get_system_stats() if _db else {}


def _market_stats() -> dict:
    """Anonim çoklu mağaza fiyat istihbaratı özeti."""
    if not _db:
        return {}
    out = _db.get_market_stats()
    out["trending"] = _db.get_trending_products(10)
    out["price_drops"] = _db.get_price_drops(10)
    return out



def _transparency(product_id: str):
    if not _db:
        return {}
    return {
        "discount_score": das_from_db(_db, product_id),
        "timing": timing_from_db(_db, product_id),
    }


def _glitch_radar():
    return _db.list_glitch_events(limit=20) if _db else []


def _seller_risk(seller_key: str):
    return risk_from_db(_db, seller_key) or {"note": "veri yok"}


def _review_analysis(product_id: str):
    return review_from_db(_db, product_id) or {"note": "veri yok"}


def _coupon_sim(target: float):
    if not _db:
        return {}
    rows = _db.get_all_products(limit=50) or []
    items = [{"product_id": r.get("product_id"), "name": r.get("name"),
              "price": r.get("current_price"), "shipping_cost": 0,
              "coupon_discount": 0, "sponsored": False} for r in rows]
    return simulate_cart(items, target)


def _unit_price(product_id: str):
    if not _db:
        return {}
    p = _db.get_product(product_id)
    if not p:
        return {"error": "not_found"}
    pack, unit = parse_pack_size(p.get("name"))
    if not pack:
        return {"error": "pack_size_unknown"}
    return {"pack": pack, "unit": unit, "unit_price": unit_price(p.get("current_price"), pack, unit)}


def _cross_platform(product_id: str):
    if not _db:
        return {}
    p = _db.get_product(product_id)
    if not p:
        return {"error": "not_found"}
    barcode = p.get("barcode") or ""
    return {"barcode": barcode, "matches": compare_matches(_db.get_cross_matches(barcode), p.get("current_price"))}


def _akakce_lookup(url: str):
    return fetch_akakce_product(url) or {"error": "fetch_failed"}

def _campaigns(site: str = "", limit: int = 50, coupons_only: bool = False) -> dict:
    """8 magazanin public kupon/kampanya/indirim gunleri."""
    from services.campaigns import all_campaigns, coupons
    rows = coupons(site or None) if coupons_only else all_campaigns(site or None, limit=max(1, min(int(limit), 200)))
    return {
        "count": len(rows),
        "coupon_count": len([c for c in rows if c.get("code")]),
        "sites": sorted(set(c.get("site") for c in rows)),
        "results": rows[:max(1, min(int(limit), 200))],
    }


def _categories() -> dict:
    """Trendcord'un 19 kanonik kategorisi ve alt kategorileri."""
    from services.category_feed import official_categories
    cats = official_categories()
    return {
        "count": len(cats),
        "categories": [
            {"name": c["name"], "subcategories": c.get("subcategories") or [],
             "site_count": c.get("site_count", 0)} for c in cats
        ],
    }


def _deals(category: str = "", limit: int = 10) -> dict:
    """Kategori bazli firsat/indirim ozeti (bot deal_digest mantigi)."""
    from services.category_feed import fetch_category_products, deal_score
    from services.category_feed import official_categories
    cats = [c["name"] for c in official_categories()]
    if category:
        cats = [c for c in cats if category.lower() in c.lower()] or cats[:1]
    out = []
    for cat in cats[:3]:
        try:
            rows = fetch_category_products(cat, limit=max(1, min(int(limit), 20)))
        except Exception:
            rows = []
        deals = []
        for r in rows:
            sc = deal_score(r)
            if sc >= 0.25:
                deals.append({
                    "name": r.get("name"), "price": r.get("price") or r.get("current_price"),
                    "original_price": r.get("original_price"), "deal_score": sc,
                    "marketplace": r.get("marketplace"), "url": r.get("url"),
                    "campaign_name": r.get("campaign_name"), "coupon": r.get("coupon"),
                })
        if deals:
            out.append({"category": cat, "deals": deals[:limit]})
    return {"groups": out, "total": sum(len(g["deals"]) for g in out)}


def _product_snapshot(url: str) -> dict:
    """Canli urun arayip ilgili snapshot kimligini (mkt_<hash>) dondurur."""
    import hashlib
    from services.marketplace import search_all
    q = str(url or "")
    rows = []
    if q.startswith("http"):
        found = _lookup_url(q)
        if found.get("ok"):
            name = found.get("name") or ""
            rows = search_all(name[:60], limit=10) or []
            rows = [r for r in rows if q.split("?")[0] in str(r.get("url") or "")]
    else:
        rows = search_all(q, limit=10) or []
    if not rows:
        return {"ok": False, "error": "not_found"}
    r = rows[0]
    snapshot_id = "mkt_" + hashlib.sha1(str(r.get("url") or q).encode()).hexdigest()[:16]
    return {"ok": True, "snapshot_id": snapshot_id,
            "product_url": r.get("url"), "name": r.get("name"),
            "price": r.get("price") or r.get("current_price")}


def _stores() -> dict:
    """Aktif 8 magaza ve tum kayitli adaptor ozetleri."""
    from services.marketplace import get_active_search_adapters, ADAPTERS
    active = get_active_search_adapters()
    return {
        "active_search": active,
        "active_count": len(active),
        "registered_count": len(ADAPTERS),
        "detail_url": "https://trendcord.miracdeveloper.com.tr/magazalar",
    }


TOOLS = {
    "trendcord_akakce_lookup": {"fn": _akakce_lookup, "description": "[LEGACY] Akakce urun sayfasindan en ucuz fiyat, magaza sayisi, stok ve gonderi suresi ceker.", "schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    "trendcord_coupon_sim": {"fn": _coupon_sim, "description": "Kargo bedava esigi icin net sepet ve takip listesinden urun onerisi simulasyonu.", "schema": {"type": "object", "properties": {"target": {"type": "number"}}, "required": ["target"]}},
    "trendcord_unit_price": {"fn": _unit_price, "description": "Urunun birim fiyatini (TL/kg, TL/adet) hesaplar.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_cross_platform": {"fn": _cross_platform, "description": "Barkod/model eslesmesiyle diger magaza fiyatlarini karsilastirir.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_transparency": {"fn": _transparency, "description": "Urunun indirim dogruluk skoru ve al/zamanla sinyalini dondurur.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_glitch_radar": {"fn": _glitch_radar, "description": "Acik hata fiyat olaylarini listeler.", "schema": {"type": "object", "properties": {}}},
    "trendcord_seller_risk": {"fn": _seller_risk, "description": "Satici risk skorunu dondurur.", "schema": {"type": "object", "properties": {"seller_key": {"type": "string"}}, "required": ["seller_key"]}},
    "trendcord_review_analysis": {"fn": _review_analysis, "description": "Urunun tahmini gercek puanini ve anomali skorunu dondurur.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_search_products": {"fn": _search_products, "description": "8 canli magaza API'sinde (Trendyol, Hepsiburada, N11, Ciceksepeti, PTTAVM, Vatan, MediaMarkt, Teknosa) ve takip edilen urunlerde arama yapar. min_price/max_price, store, sort (relevance/price_asc/price_desc/rating) ve page ile sonuclar daraltilir; kampanya, kupon, puan ve diger magaza teklifleri dahil edilir.", "schema": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 10}, "live": {"type": "boolean", "default": True}, "min_price": {"type": "number", "default": 0}, "max_price": {"type": "number", "default": 0}, "sort": {"type": "string", "enum": ["relevance", "price_asc", "price_desc", "rating"], "default": "relevance"}, "page": {"type": "integer", "default": 1}, "store": {"type": "string", "default": ""}}, "required": ["query"]}},
    "trendcord_lookup_url": {"fn": _lookup_url, "description": "8 desteklenen magazadan birinin urun linkinden ad, guncel fiyat, gorsel ve magaza bilgisini getirir.", "schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    "trendcord_get_product": {"fn": _get_product, "description": "Takip edilen bir ürünün kayıtlı detayını döner: ad, fiyat, orijinal fiyat, indirim, son kontrol zamanı, sunucu ve kullanıcı bilgileri.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_compare_products": {"fn": _compare_products, "description": "Virgülle ayrılmış ürün ID'lerini fiyat ve indirim oranına göre karşılaştırır; en ucuz ve en yüksek indirimli ürünü ayrıca belirtir.", "schema": {"type": "object", "properties": {"product_ids": {"type": "string", "description": "Virgülle ayrılmış ürün ID'leri"}}, "required": ["product_ids"]}},
    "trendcord_list_products": {"fn": _list_products, "description": "Takip edilen ürünleri listeler. guild_id verilirse o sunucunun ürünleri, verilmezse token sahibine ait ürünler döner; limit ile sonuç sayısı sınırlandırılabilir.", "schema": {"type": "object", "properties": {"guild_id": {"type": "string", "default": ""}, "limit": {"type": "integer", "default": 50}}}},
    "trendcord_add_product": {"fn": _add_product, "description": "Trendyol ürün linkini tarar ve takip listesine ekler. guild_id zorunludur, channel_id isteğe bağlıdır; eklenen ürünün ID'si ve adı döner.", "schema": {"type": "object", "properties": {"url": {"type": "string"}, "guild_id": {"type": "string"}, "channel_id": {"type": "string", "default": ""}}, "required": ["url", "guild_id"]}},
    "trendcord_delete_product": {"fn": _delete_product, "description": "Bir ürünün takibini kaldırır. Yalnızca token sahibine ait ürünler silinebilir; aksi halde yetki hatası döner.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_refresh_price": {"fn": _refresh_price, "description": "Ürünün fiyatını kaynağından hemen yeniden okur ve veritabanını günceller. Güncel fiyat döner.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_price_history": {"fn": _price_history, "description": "Ürünün kaydedilmiş fiyat geçmişini döner; fiyat değişimlerini zaman damgasıyla birlikte gösterir.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}, "limit": {"type": "integer", "default": 20}}, "required": ["product_id"]}},
    "trendcord_create_alert": {"fn": _create_alert, "description": "Belirtilen ürün için hedef fiyat ve yön (below/above) ile yeni bir fiyat alarmı oluşturur. Alarm tetiklendiğinde Discord bildirimi gönderilir.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}, "target_price": {"type": "number"}, "direction": {"type": "string", "enum": ["below", "above"], "default": "below"}, "guild_id": {"type": "string", "default": "0"}, "channel_id": {"type": "string", "default": "0"}}, "required": ["product_id", "target_price"]}},
    "trendcord_list_alerts": {"fn": _list_alerts, "description": "Token sahibinin aktif fiyat alarmlarını hedef fiyatları ve yönleriyle birlikte listeler.", "schema": {"type": "object", "properties": {}}},
    "trendcord_delete_alert": {"fn": _delete_alert, "description": "Token sahibine ait bir fiyat alarmını ID numarası ile kaldırır.", "schema": {"type": "object", "properties": {"alert_id": {"type": "integer"}}, "required": ["alert_id"]}},
    "trendcord_favorites_add": {"fn": _fav_add, "description": "Bir ürünü token sahibinin favorilerine ekler.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_favorites_remove": {"fn": _fav_remove, "description": "Bir ürünü token sahibinin favorilerinden kaldırır.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_favorites_list": {"fn": _fav_list, "description": "Token sahibinin favori ürünlerini fiyatlarıyla birlikte listeler.", "schema": {"type": "object", "properties": {}}},
    "trendcord_market_stats": {"fn": _market_stats, "description": "Anonim çoklu mağaza fiyat istihbaratı: arama popularitesi, fiyat araligi ve dususler.", "schema": {"type": "object", "properties": {}}},
    "trendcord_stats": {"fn": _stats, "description": "Trendcord'un genel istatistiklerini döner: toplam ürün, kullanıcı, fiyat kontrolü ve veritabanı boyutu.", "schema": {"type": "object", "properties": {}}},
    "trendcord_campaigns": {"fn": _campaigns, "description": "8 magazanin public kupon, kampanya ve indirim gunlerini listeler. site ile filtrelenir, coupons_only=true ise sadece kupon kodlari dondurulur.", "schema": {"type": "object", "properties": {"site": {"type": "string", "default": ""}, "limit": {"type": "integer", "default": 50}, "coupons_only": {"type": "boolean", "default": False}}}},
    "trendcord_categories": {"fn": _categories, "description": "Trendcord'un 19 kanonik ana kategorisini ve alt kategorilerini dondurur.", "schema": {"type": "object", "properties": {}}},
    "trendcord_deals": {"fn": _deals, "description": "Kategori bazli firsat/indirim ozetini bot deal_digest mantigiyla uretir; indirim/kupon skoru yuksek urunleri getirir.", "schema": {"type": "object", "properties": {"category": {"type": "string", "default": ""}, "limit": {"type": "integer", "default": 10}}}},
    "trendcord_product_snapshot": {"fn": _product_snapshot, "description": "Arama sorgusu veya urun URL'si icin mkt_<hash> snapshot kimligini ve temel urun bilgisini dondurur.", "schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    "trendcord_stores": {"fn": _stores, "description": "Aktif 8 arama magazasini ve kayitli adaptor sayisini dondurur.", "schema": {"type": "object", "properties": {}}},

}


def tools_list() -> list:
    return [
        {"name": name, "description": t["description"], "inputSchema": t["schema"]}
        for name, t in TOOLS.items()
    ]


def handle(payload: dict) -> dict:
    """JSON-RPC 2.0 isteğini işler, yanıt döner."""
    method = payload.get("method")
    rid = payload.get("id")

    def ok(result):
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def err(code, message):
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}

    if method == "initialize":
        return ok({
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "trendcord", "version": "3.0.0"},
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return ok({})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": tools_list()})
    if method == "tools/call":
        params = payload.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        t = TOOLS.get(name)
        if not t:
            return err(-32601, f"Unknown tool: {name}")
        try:
            result = t["fn"](**args)
            text = json.dumps(result, ensure_ascii=False, default=str)
            return ok({"content": [{"type": "text", "text": text}]})
        except Exception as e:
            return ok({"content": [{"type": "text", "text": f"ERROR: {e}"}], "isError": True})
    return err(-32601, "Method not found")
