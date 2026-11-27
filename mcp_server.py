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
                     sort: str = "relevance") -> list:
    """Trendyol + takip edilen ürünlerde arama. Filtre ve sıralama destekler."""
    limit = max(1, min(int(limit), 25))
    out = []

    # 1) Takip edilen ürünler
    if _db:
        tokens = [t for t in re.split(r"\s+", str(query).lower()) if t]
        for p in (_db.search_products(query) or []):
            price = float(p.get("current_price") or 0)
            if min_price and price < float(min_price):
                continue
            if max_price and price > float(max_price):
                continue
            name = str(p.get("name") or "").lower()
            score = sum(1 for t in tokens if t in name)
            out.append({
                "source": "tracked", "product_id": p.get("product_id"),
                "name": p.get("name"), "current_price": price,
                "image_url": p.get("image_url"), "url": p.get("url"),
                "relevance": score,
            })

    # 2) Canlı arama (önbellekli, best-effort)
    if live:
        ck = f"{query}:{limit}"
        cached = _live_cache.get(ck)
        if cached and time.time() - cached[0] < _LIVE_TTL:
            live_results = cached[1]
        else:
            live_results = []
            try:
                from search_provider import external_search
                live_results = external_search(query, limit) or []
            except Exception:
                pass
            if not live_results and _scraper:
                try:
                    live_results = _scraper.search_trendyol(query, limit=limit) or []
                except Exception:
                    live_results = []
            _live_cache[ck] = (time.time(), live_results)
            if live_results and _db:
                try:
                    _db.save_search_snapshot(query, live_results)
                except Exception:
                    pass
        for r in live_results:
            price = float(r.get("current_price") or 0)
            if min_price and price < float(min_price):
                continue
            if max_price and price > float(max_price):
                continue
            out.append({"source": r.get("source", "trendyol"), **r, "relevance": 0})

    if sort == "price_asc":
        out.sort(key=lambda x: float(x.get("current_price") or 0))
    elif sort == "price_desc":
        out.sort(key=lambda x: float(x.get("current_price") or 0), reverse=True)
    else:
        out.sort(key=lambda x: x.get("relevance", 0), reverse=True)
    return out[: limit * 2]


def _lookup_url(url: str) -> dict:
    """Ürün linkinden güncel ürün bilgilerini getirir (canlı)."""
    if not _scraper:
        return {"ok": False, "error": "scraper_unavailable"}
    if not _scraper.is_product_url(url):
        return {"ok": False, "error": "invalid_product_url"}
    data = _scraper.scrape_product(url)
    if not data:
        return {"ok": False, "error": "fetch_failed"}
    return {"ok": True, **data}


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

TOOLS = {
    "trendcord_akakce_lookup": {"fn": _akakce_lookup, "description": "Akakce urun sayfasindan en ucuz fiyat, magaza sayisi, stok ve gonderi suresi ceker.", "schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    "trendcord_coupon_sim": {"fn": _coupon_sim, "description": "Kargo bedava esigi icin net sepet ve takip listesinden urun onerisi simulasyonu.", "schema": {"type": "object", "properties": {"target": {"type": "number"}}, "required": ["target"]}},
    "trendcord_unit_price": {"fn": _unit_price, "description": "Urunun birim fiyatini (TL/kg, TL/adet) hesaplar.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_cross_platform": {"fn": _cross_platform, "description": "Barkod/model eslesmesiyle diger magaza fiyatlarini karsilastirir.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_transparency": {"fn": _transparency, "description": "Urunun indirim dogruluk skoru ve al/zamanla sinyalini dondurur.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_glitch_radar": {"fn": _glitch_radar, "description": "Acik hata fiyat olaylarini listeler.", "schema": {"type": "object", "properties": {}}},
    "trendcord_seller_risk": {"fn": _seller_risk, "description": "Satici risk skorunu dondurur.", "schema": {"type": "object", "properties": {"seller_key": {"type": "string"}}, "required": ["seller_key"]}},
    "trendcord_review_analysis": {"fn": _review_analysis, "description": "Urunun tahmini gercek puanini ve anomali skorunu dondurur.", "schema": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}},
    "trendcord_search_products": {"fn": _search_products, "description": "Trendyol/Hepsiburada/Akakçe ve takip edilen ürünlerde arama yapar. Fiyat aralığı (min_price / max_price) ve sıralama (relevance / price_asc / price_desc) seçenekleriyle sonuçları daraltabilirsiniz. Canlı arama 5 dakika önbelleğe alınır.", "schema": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 10}, "live": {"type": "boolean", "default": True}, "min_price": {"type": "number", "default": 0}, "max_price": {"type": "number", "default": 0}, "sort": {"type": "string", "enum": ["relevance", "price_asc", "price_desc"], "default": "relevance"}}, "required": ["query"]}},
    "trendcord_lookup_url": {"fn": _lookup_url, "description": "Trendyol ürün linkinden canlı ürün bilgisi getirir: ürün adı, güncel fiyat, sepet fiyatı, indirim oranı, kampanya, görsel ve ürün ID'si. En güvenilir arama yöntemidir.", "schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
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
            "serverInfo": {"name": "trendcord", "version": "2.0.0"},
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
