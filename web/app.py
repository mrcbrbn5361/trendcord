import os
import sqlite3
import json
import hmac
import base64
import hashlib
import re
import asyncio
import time
import functools
import httpx
import logging
import mimetypes
from pathlib import Path
from urllib.parse import parse_qsl, quote
from fastapi import FastAPI, Request, Form, Query, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse, Response, FileResponse, JSONResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware
from web.auth import get_access_token, get_user_info, get_login_url, get_user_guilds, generate_state
from web.sessions import ServerSessionMiddleware
from web.api_mobile import router as mobile_router, RateLimitMiddleware, register_api_error_handler
import mcp_server
from services.transparency import das_from_db, timing_from_db
from services.cart import simulate_cart
from services.cross_platform import compare_matches
from services.pricing import parse_pack_size, unit_price
from services.category_feed import (category_overview, fetch_category_products,
                                    deal_score, api_store_categories,
                                    nav_categories, official_categories,
                                    more_categories)
from services.site_profiles import detect_category
import command_descriptions
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

logger = logging.getLogger("trendcord.web")

# Register MIME types that Python's mimetypes may not know
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/manifest+json", ".webmanifest")

app = FastAPI()

# --- MCP (Streamable HTTP) ---
@app.middleware("http")
async def _mcp_auth(request: Request, call_next):
    if request.url.path.startswith("/mcp") and request.method == "POST" and request.url.path != "/mcp/token":
        auth = request.headers.get("authorization", "")
        raw = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        try:
            uid = mcp_server.verify_bearer(raw)
        except PermissionError as e:
            return JSONResponse(
                {"jsonrpc": "2.0", "error": {"code": -32001, "message": str(e)}, "id": None},
                status_code=401,
            )
        token = mcp_server._current_user.set(uid)
        try:
            return await call_next(request)
        finally:
            mcp_server._current_user.reset(token)
    return await call_next(request)


# --- MCP JSON-RPC (Streamable HTTP) ---
@app.post("/mcp")
async def mcp_post(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse_error"}}, status_code=400)
    resp = mcp_server.handle(payload)
    return JSONResponse(resp, media_type="application/json")


@app.post("/mcp/token")
async def mcp_token_create(request: Request):
    """Giris yapmis kullanicinin MCP/API token uretmesi (web arayuzu)."""
    user = request.session.get("user")
    if not user:
        return JSONResponse({"error": "login_required"}, status_code=401)
    uid = str(user.get("id", "") or "")
    if not uid.isdigit():
        return JSONResponse({"error": "invalid_user"}, status_code=400)

    try:
        body = await request.json()
    except Exception:
        body = {}
    days = body.get("days", 30)
    try:
        days = int(days)
    except Exception:
        days = 30
    days = max(1, min(days, 90))

    from web.api_mobile import _token_db
    import secrets, hashlib, time
    # Basit rate limit: ayni kullanici son 1 saatte en fazla 3 token uretebilir.
    with _token_db() as c:
        recent = c.execute(
            "SELECT COUNT(*) FROM api_tokens WHERE user_id=? AND created_at>?",
            (uid, time.time() - 3600),
        ).fetchone()[0]
    if recent >= 3:
        return JSONResponse({"error": "rate_limited"}, status_code=429)

    raw = secrets.token_urlsafe(40)
    th = hashlib.sha256(raw.encode()).hexdigest()
    now = time.time()
    ttl = days * 86400
    with _token_db() as c:
        c.execute(
            "INSERT INTO api_tokens (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (th, uid, now, now + ttl),
        )
    return JSONResponse({"token": raw, "expires_in": ttl, "days": days})


@app.get("/mcp", response_class=HTMLResponse)
async def mcp_get(request: Request):
    ctx = template_context(request, {"tools": mcp_server.tools_list(), "noindex": True})
    return templates.TemplateResponse("mcp.html", ctx)


# --- Health / readiness endpoint (monitoring, load balancers, uptime checks) ---
@app.get("/health")
async def health():
    return {"status": "ok", "service": "trendcord"}

# --- Basit Prometheus-uyumlu metrikler ---
_request_count = {"total": 0}


@app.middleware("http")
async def _metrics_counter(request: Request, call_next):
    _request_count["total"] += 1
    return await call_next(request)


@app.get("/metrics")
async def metrics():
    import os
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "trendyol_tracker.sqlite")
    db_size = os.path.getsize(db_path) if os.path.exists(db_path) else 0
    lines = [
        "# HELP trendcord_http_requests_total Total HTTP requests",
        "# TYPE trendcord_http_requests_total counter",
        f"trendcord_http_requests_total {_request_count['total']}",
        "# HELP trendcord_db_size_bytes SQLite DB size in bytes",
        "# TYPE trendcord_db_size_bytes gauge",
        f"trendcord_db_size_bytes {db_size}",
    ]
    return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

# Mobil API router + rate limit middleware (sadece /api/* yollari)
app.include_router(mobile_router)
app.add_middleware(RateLimitMiddleware)
register_api_error_handler(app)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "web" / "static"

# --- Static Files (catch-all route, not ASGI mount, to avoid uvicorn/threading issues) ---
@app.get("/static/{filepath:path}")
async def static_files(filepath: str):
    # Path traversal korumasi: istek static dizinin DISINA cikamaz
    # (/static/../../.env ile bot tokeni okunabiliyordu).
    try:
        file_path = (STATIC_DIR / filepath).resolve()
        file_path.relative_to(STATIC_DIR.resolve())
    except (ValueError, OSError):
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse("Not Found", status_code=404)
    if not file_path.is_file():
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse("Not Found", status_code=404)
    media_type, _ = mimetypes.guess_type(str(file_path))
    return FileResponse(str(file_path), media_type=media_type)

# --- LLM crawler files (served at domain root per llms.txt convention) ---
@app.get("/llms.txt")
async def llms_txt():
    file_path = STATIC_DIR / "llms.txt"
    if not file_path.is_file():
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse("Not Found", status_code=404)
    return FileResponse(str(file_path), media_type="text/plain")

@app.get("/llms-full.txt")
async def llms_full_txt():
    file_path = STATIC_DIR / "llms-full.txt"
    if not file_path.is_file():
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse("Not Found", status_code=404)
    return FileResponse(str(file_path), media_type="text/plain")

# --- Security Headers Middleware ---
CSP = "; ".join([
    "default-src 'self'",
    "base-uri 'self'",
    "object-src 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
    # Tum betikler harici dosyada; JSON-LD ve application/json veri bloklari
    # CSP tarafindan calistirilabilir sayilmaz, bu yuzden ek izin gerekmez.
    # EngelsizForum WCAG 2.1 AAA erisilebilirlik widget'i harici kaynaktan
    # yuklenir (async/defer, sayfa performansini bloklamaz).
    # NOT: widget adresi www.engelsizforum.com'a YONLENIYOR (308). CSP
    # yalnizca apenam (engelsizforum.com) izin verirse yonlenen istek
    # bloklanir ve butun hic gorunmez; bu yuzden ikisi de acik.
    "script-src 'self' 'unsafe-inline' https://engelsizforum.com https://www.engelsizforum.com https://static.cloudflareinsights.com",
    "frame-src 'self' https://engelsizforum.com https://www.engelsizforum.com",
    # Tailwind/inline CSS ve sinif ici stil nitelikleri icin 'unsafe-inline'
    # (zorunlu: utility-first CSS, her sayfada ayri derlenmis tek dosya).
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    # Discord avatarlari + Trendyol urun gorselleri. Urun gorselleri
    # scraper ile disaridan gelir (og:image / __INITIAL_STATE__.images),
    # bu yuzden kaynak sunucu zorunlu olarak harici.
    # 8 magazanin urun gorselleri dis CDN'lerde; hepsi acikca izinli.
    "img-src 'self' data: https://cdn.discordapp.com https://cdn.dsmcdn.com "
    "https://*.trendyol.com https://*.ciceksepeti.com https://*.pttavm.com "
    "https://*.hepsiburada.net https://*.vatanbilgisayar.com "
    "https://*.mmsrg.com https://*.mncdn.com https://*.akamaized.net",
    "font-src 'self' https://fonts.gstatic.com",
    "connect-src 'self' https://engelsizforum.com https://www.engelsizforum.com",
    # NOT: `upgrade-insecure-requests` yalnizca HTTPS yanitlarda eklenir
    # (asagida); HTTP uzerinden calisan yerel sunucuda tum relative
    # kaynaklari https'e zorlar ve gelistirmeyi bozardi.
])

PERMISSIONS_POLICY = ", ".join([
    "accelerometer=()", "autoplay=()", "camera=()", "display-capture=()",
    "encrypted-media=()", "fullscreen=(self)", "geolocation=()", "gyroscope=()",
    "magnetometer=()", "microphone=()", "midi=()", "payment=()",
    "picture-in-picture=()", "publickey-credentials-get=(self)", "unload=(self)",
    "screen-wake-lock=()", "sync-xhr=()", "usb=()", "xr-spatial-tracking=()",
])


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "strict-origin-when-cross-origin"
        h["Permissions-Policy"] = PERMISSIONS_POLICY
        if request.url.scheme == "https":
            # `upgrade-insecure-requests`, onundeki direktiften (manifest-src)
            # `; ` ayirici ile ayrilmali; aksi halde `'self'upgrade-...` tek
            # gecersiz kaynihuge birlesiyor ve Chrome "manifest-src invalid
            # source" uyarisi uretiyor (Lighthouse errors-in-console).
            h["Content-Security-Policy"] = CSP + "; upgrade-insecure-requests;"
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        else:
            # Yerel HTTP gelistirmesinde relative kaynaklari https'e zorlama
            h["Content-Security-Policy"] = CSP
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["X-DNS-Prefetch-Control"] = "off"
        return response

app.add_middleware(SecurityHeadersMiddleware)

# --- SEO Middleware: Trailing slash redirect ---
class SEOFixMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        host = request.url.hostname
        # WWW → non-WWW redirect
        if host and host.startswith("www."):
            new_url = str(request.url).replace("www.", "", 1)
            return RedirectResponse(url=new_url, status_code=301)
        # Trailing slash redirect: /path/ → /path (except root)
        if len(path) > 1 and path.endswith("/"):
            new_path = path.rstrip("/")
            new_url = str(request.url).replace(path, new_path, 1)
            return RedirectResponse(url=new_url, status_code=301)
        response = await call_next(request)
        return response

app.add_middleware(SEOFixMiddleware)

templates = Jinja2Templates(directory=str(BASE_DIR / "web" / "templates"))


# --- CSRF (durumsuz: oturum kimliginden turetir, ek depolama gerektirmez) ---
def _csrf_secret() -> bytes:
    raw = os.getenv("SECRET_KEY")
    if not raw:
        raise RuntimeError("SECRET_KEY ortam degiskeni tanimli degil")
    return raw.encode("utf-8")


def _session_id(session) -> str:
    """Oturum nesnesinden (veya bos degerden) oturum kimligini okur."""
    if session is None:
        return ""
    try:
        return session.session_id or ""
    except Exception:
        return ""


def csrf_token(request: Request) -> str:
    """Oturum kimligine bagli deterministik CSRF belirteci."""
    session = request.scope.get("session") if hasattr(request, "scope") else None
    if session is None:
        session = getattr(request, "session", None)
    sid = _session_id(session)
    mac = hmac.new(_csrf_secret(), sid.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")


def verify_csrf(session, token) -> bool:
    expected = base64.urlsafe_b64encode(
        hmac.new(_csrf_secret(), _session_id(session).encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii").rstrip("=")
    return hmac.compare_digest(expected, token if isinstance(token, str) else "")




class CSRFMiddleware:
    """Durum degistiren isteklerde CSRF belirtecini dogrular.

    Saf ASGI olarak yazildi: govde tamponlanir ve `receive` yeniden uretilir,
    boylece downstream'daki `await request.form()` cagrilari govdeyi yine
    okuyabilir. (BaseHTTPMiddleware govdeyi tuketip asagi akisi bos birakilma
    riski tasir.)
    """

    SAFE_METHODS = frozenset(("GET", "HEAD", "OPTIONS", "TRACE"))
    # Mobil API cookie degil, `Authorization: Bearer <token>` ile dogrulanir
    # (bkz. web/api_mobile.py:get_current_user). Cookie tabanli oturum
    # kullanmadigi icin tarayici kaynakli CSRF tehlikesi bulunmaz.
    EXEMPT_PREFIXES = ("/api/", "/mcp")

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope.get("type") != "http"
            or scope.get("method", "GET") in self.SAFE_METHODS
            or path.startswith(self.EXEMPT_PREFIXES)
        ):
            await self.app(scope, receive, send)
            return

        # --- govdeyi tam olarak oku ---
        body = b""
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            if not message.get("more_body", False):
                break

        # --- belirteci cikar ---
        ctype = ""
        for key, value in scope.get("headers", []):
            if key == b"content-type":
                ctype = value.decode("latin-1").lower()
                break
        supplied = None
        if ctype.startswith("application/x-www-form-urlencoded"):
            supplied = dict(parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True)).get("csrf_token")
        elif ctype.startswith("multipart/form-data"):
            # multipart: ayirici cizgiden sonraki ilk bolumu kontrol et
            raw_token = re.search(rb'name="csrf_token"\r?\n\r?\n([A-Za-z0-9_\-=]+)', body)
            supplied = raw_token.group(1).decode() if raw_token else None
        else:
            for key, value in scope.get("headers", []):
                if key == b"x-csrf-token":
                    supplied = value.decode("latin-1")
                    break

        if not verify_csrf(scope.get("session"), supplied):
            logger.warning("CSRF reddedildi: %s %s", scope.get("method"), scope.get("path"))
            await self._reject(send)
            return

        # --- govdeyi downstream icin bir kez daha sun ---
        # Onemli: tamponlanan govde bittikten sonra UYDURMA "http.disconnect"
        # gonderilmez. Alttaki BaseHTTPMiddleware katmanlari (SecurityHeaders,
        # RateLimit, ...) receive() ile istemci kesilmesini izler; sahte bir
        # disconnect onlari "istemci gitti" sanip yaniti hic uretmeden
        # bagliyor ve "No response returned" ile 500 donuyordu. Gercek
        # receive'a iletmek ASGI sozlesmesine uygun davranistir.
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _reject(self, send):
        payload = CSRF_ERROR_HTML.encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": 403,
            "headers": [
                (b"content-type", b"text/html; charset=utf-8"),
                (b"content-length", str(len(payload)).encode("latin-1")),
                (b"cache-control", b"no-store"),
            ],
        })
        await send({"type": "http.response.body", "body": payload})


CSRF_ERROR_HTML = (
    "<!doctype html><html lang='tr'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>Guvenlik hatasi - Trendcord</title></head>"
    "<body style=\"font-family:system-ui,sans-serif;max-width:32rem;margin:15vh auto;padding:0 1.5rem\">"
    "<h1 style=\"font-size:1.5rem\">Guvenlik hatasi</h1>"
    "<p>Oturum dogrulamasi basarisiz oldu. Sayfayi yenileyip tekrar deneyin.</p>"
    "<p><a href='/'>Ana sayfaya don</a></p></body></html>"
)

templates.env.globals["csrf_token"] = csrf_token

def _tl(value):
    try:
        return f"{float(value):,.0f}".replace(",", ".")
    except (TypeError, ValueError):
        return "-"

templates.env.filters["tl"] = _tl
app.add_middleware(CSRFMiddleware)

app.add_middleware(ServerSessionMiddleware,
    max_age=604800,
    cookie_name="session",
    cookie_httponly=True,
    # Uretimde Cloudflare tuneli uzerinden her zaman HTTPS; guvenli cerez
    # varsayilan. Yerel HTTP gelistirmede COOKIE_SECURE=0 ile kapatilir.
    cookie_secure=os.getenv("COOKIE_SECURE", "1") != "0",
    cookie_samesite="lax",
    # Statik varliklarda oturum uretilmez; aksi halde her CSS/JS/font
    # isteginde Set-Cookie gonderilir ve Cloudflare bu dosyalari kenarda
    # cache'leyemez (cf-cache-status: BYPASS).
    exclude_prefixes=("/static/",),
)

# --- Origin Sikiştirma ---
# Cloudflare ucte Brotli uyguluyor; origin sikiştirmesi CF -> VDS ayaklarindaki
# bant genisligini azaltir ve CF oncesi dogrudan erisimde de hiz kazandirir.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)

app.add_middleware(ProxyHeadersMiddleware,
    trusted_hosts=["trendcord.miracdeveloper.com.tr", "*.miracdeveloper.com.tr"]
)

# --- Cache policy: statik varliklar edge'de, dinamik HTML hicbir yerde ---
#
# Neden HTML cache'lenmiyor? Her anonim GET bir `session` cookie'si yolluyor ve
# CSRF belirteci bu oturum kimliginden HMAC ile turetiyor. Edge'de cache'lenen
# bir HTML, bir sonraki ziyaretciye baska bir kullanicinin belirtecini tasir;
# hem belirtec hem de `Set-Cookie` uyusmazligi CSRF korumasini bosluga cevirir.
# Bu yuzden dinamik HTML `private, no-cache, must-revalidate` ile kilitlenir:
# `private` paylasimli onbelleklerde saklanmasini yasaklar, `no-cache` ise
# saklansa bile kullanmadan once origin'e dogrulanmasini emreder. `no-store`
# bilerek secilmedi: Chrome `no-store` gordugu icin sayfayi back/forward cache
# disinda birakir. API yanitlari `no-store` kalir (belge degil, hicbir sekilde
# onbelleklenmemeli). Kazanc, degistirilmeyen statik varliklardan gelir
# (CSS/JS/font); onlar `immutable` ve Cloudflare tarafından kenarda cache'lenir.
STATIC_IMMUTABLE_SUFFIXES = (".woff2", ".woff", ".ttf", ".ico", ".svg", ".webp", ".avif")


class CacheHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path

        if path.startswith("/static/"):
            # immutable yalnizca surumlu/suresiz kaynaklarda guvenli: isim degisince
            # URL degisir (orn. tailwind.min.css?v=9, app.js?v=2).
            immutable = (
                ".min." in path
                or path.endswith(STATIC_IMMUTABLE_SUFFIXES)
                or ("v=" in request.url.query)
            )
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable" if immutable else "public, max-age=86400"
            )
        elif path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        else:
            # Dinamik HTML: oturum + CSRF belirteci iceriyor, paylasimli bir
            # onbellekte tutulamaz.
            #   private  -> Cloudflare/proxy saklamaz
            #   no-cache -> saklansa bile kullanmadan once origin'e dogrulanir
            # NOT: `no-store` bilerek kullanilmadi; Chrome `no-store` gordugu
            # icin sayfayi back/forward cache (bfcache) disinda birakir ve
            # geri tusu gezinmesi yavaslar. `no-cache` ayni guvenligi verir
            # ama bfcache'i korur.
            response.headers["Cache-Control"] = "private, no-cache, must-revalidate"
            vary = response.headers.get("Vary", "")
            parts = [p.strip() for p in vary.split(",") if p.strip()]
            for needed in ("Cookie", "Accept-Encoding"):
                if needed.lower() not in [p.lower() for p in parts]:
                    parts.append(needed)
            response.headers["Vary"] = ", ".join(parts)
        return response

app.add_middleware(CacheHeadersMiddleware)



bot_instance = None
db_instance = None

def set_instances(bot, db):
    global bot_instance, db_instance
    bot_instance = bot
    db_instance = db
    mcp_server.set_instances(db, bot, getattr(bot, "scraper", None))

def _ensure_db():
    global db_instance
    if not db_instance:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from database import Database
        db_instance = Database()

_ensure_db()

OWNER_ID = os.getenv("OWNER_ID", "")
CLIENT_ID = os.getenv("CLIENT_ID", "")


def build_invite_url(client_id: str) -> str:
    """Bot davet linki — en AZ yetkiyle (Administrator DEGIL).

    `permissions=8` (Administrator) sunucunun tamamini bota veriyordu.
    Gereken izinler provisioner/client/data.BOT_INVITE_PERMISSIONS
    listesinden hesaplanir.
    """
    from provisioner.client.data import RECOMMENDED_PERMISSIONS
    return (f"https://discord.com/api/oauth2/authorize?client_id={client_id}"
            f"&permissions={RECOMMENDED_PERMISSIONS}"
            f"&scope=bot%20applications.commands")


BOT_INVITE_URL = build_invite_url(CLIENT_ID)
SUPPORT_SERVER = os.getenv("SUPPORT_SERVER", "https://discord.gg/XwyPpCbMA8")

@app.exception_handler(404)
async def not_found(request: Request, exc):
    path = request.url.path
    if path.startswith("/static/") or path.startswith("/.well-known/"):
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse("Not Found", status_code=404)
    return templates.TemplateResponse("404.html", template_context(request, {"noindex": True}), status_code=404)

@app.get("/.well-known/maintenance")
async def maintenance_page(request: Request):
    return templates.TemplateResponse("maintenance.html", template_context(request, {"noindex": True}))

def get_global_stats():
    """Tüm sayfalarda kullanılacak ortak sayısal verileri toplar."""
    stats = {"guild_count": 0, "product_count": 0, "price_checks": 0}
    if bot_instance:
        stats["guild_count"] = len(bot_instance.guilds)
    if db_instance:
        data = db_instance.get_stats()
        stats["product_count"] = data["product_count"]
        stats["price_checks"] = data["price_checks"]
    return stats

def canonical_for(request: Request) -> str:
    """SEO canonical URL: production domain + query'siz + slash-normalize path."""
    path = request.url.path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return f"https://trendcord.miracdeveloper.com.tr{path}"

def _safe_num(v):
    """DB'den gelen bozuk/sonsuz sayilari guvenli sayiya cevirir."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return f if 0 < f < 1_000_000_000 else 0.0


def clean_price_rows(rows, keys):
    """Tablo satirlarindaki fiyat alanlarini guvenli araliga ceker."""
    out = []
    for r in rows or []:
        item = dict(r)
        for k in keys:
            if k in item:
                item[k] = _safe_num(item[k])
        out.append(item)
    return out


def template_context(request: Request, extra: dict = None):
    """Tüm sayfalar için ortak template context'i oluşturur."""
    user_data = request.session.get("user") or {}
    ctx = {
        "request": request,
        "user": user_data or None,
        "stats": get_global_stats(),
        "is_owner": str(user_data.get("id", "")) == OWNER_ID,
        "bot_invite_url": BOT_INVITE_URL,
        "support_server": SUPPORT_SERVER,
        "canonical_url": canonical_for(request),
        "noindex": False,
        "nav_categories": nav_categories(),
        "official_categories": official_categories(),
        "more_categories": more_categories(),
    }
    if extra:
        ctx.update(extra)
    return ctx

def get_guild_name(gid):
    if not bot_instance: return str(gid)
    try:
        g = bot_instance.get_guild(int(gid))
        return g.name if g else str(gid)
    except (ValueError, TypeError):
        return str(gid)

def get_guild_icon_url(g):
    """Guild icon URL'sini güvenli bir şekilde oluşturur."""
    if not g or not g.icon:
        return None
    try:
        icon_key = g.icon.key if hasattr(g.icon, 'key') else str(g.icon)
        return f"https://cdn.discordapp.com/icons/{g.id}/{icon_key}.png"
    except Exception:
        return None

@app.get("/")
async def index(request: Request):
    ctx = template_context(request)
    try:
        from services.campaigns import all_campaigns
        ctx["campaigns"] = all_campaigns(limit=8)
    except Exception:
        ctx["campaigns"] = []
    return templates.TemplateResponse("index.html", ctx)

@app.get("/features")
async def features(request: Request):
    return templates.TemplateResponse("features.html", template_context(request))

@app.get("/how-it-works")
async def how_it_works(request: Request):
    return templates.TemplateResponse("how_it_works.html", template_context(request))

# ---- Webhook yonetimi ----
@app.get("/webhooks", response_class=HTMLResponse)
async def webhooks_page(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")
    uid = str(user.get("id", ""))
    rows = db_instance.list_webhooks(uid) if db_instance else []
    ctx = template_context(request, {"hooks": rows, "noindex": True})
    return templates.TemplateResponse("webhooks.html", ctx)


@app.post("/webhooks/add")
async def webhooks_add(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")
    form = await request.form()
    url = (form.get("url") or "").strip()
    event = (form.get("event") or "price_change").strip()
    if db_instance and url.startswith("https://"):
        db_instance.add_webhook(user.get("id", ""), url, event)
    return RedirectResponse("/webhooks", status_code=303)


@app.post("/webhooks/delete/{wid}")
async def webhooks_delete(request: Request, wid: int):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")
    if db_instance:
        db_instance.delete_webhook(wid, user.get("id", ""))
    return RedirectResponse("/webhooks", status_code=303)


# ---- Acik API ----
def _require_public_key(request: Request):
    raw = request.headers.get("x-api-key", "")
    info = db_instance.verify_public_api_key(raw) if db_instance else None
    if not info:
        return None
    return info


@app.post("/api/public/key")
async def api_public_key_create(request: Request):
    user = request.session.get("user")
    if not user:
        return JSONResponse({"error": "login_required"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    name = (body.get("name") or "MCP istemcisi").strip()[:80]
    raw = db_instance.create_public_api_key(name, user.get("id", "")) if db_instance else None
    if not raw:
        return JSONResponse({"error": "create_failed"}, status_code=500)
    return JSONResponse({"api_key": raw, "name": name})


@app.get("/api/public/trending")
async def api_public_trending(request: Request, limit: int = Query(20)):
    if not _require_public_key(request):
        return JSONResponse({"error": "invalid_api_key"}, status_code=401)
    rows = db_instance.get_trending_products(limit) if db_instance else []
    return JSONResponse({"products": rows})


@app.get("/api/public/market")
async def api_public_market(request: Request):
    if not _require_public_key(request):
        return JSONResponse({"error": "invalid_api_key"}, status_code=401)
    return JSONResponse(db_instance.get_market_stats() if db_instance else {})


@app.get("/api/public/transparency/{product_id}")
async def api_public_transparency(request: Request, product_id: str):
    if not _require_public_key(request):
        return JSONResponse({"error": "invalid_api_key"}, status_code=401)
    return JSONResponse({
        "discount_score": das_from_db(db_instance, product_id) if db_instance else None,
        "timing": timing_from_db(db_instance, product_id) if db_instance else None,
    })


@app.post("/api/public/cart-sim")
async def api_public_cart_sim(request: Request):
    if not _require_public_key(request):
        return JSONResponse({"error": "invalid_api_key"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    target = body.get("target", 0)
    items = body.get("items") or []
    return JSONResponse(simulate_cart(items, target, preferred_product_ids=body.get("preferred_product_ids")))


@app.get("/api/public/glitch")
async def api_public_glitch(request: Request):
    if not _require_public_key(request):
        return JSONResponse({"error": "invalid_api_key"}, status_code=401)
    return JSONResponse({"events": db_instance.list_glitch_events(limit=20) if db_instance else []})


@app.get("/api/public/drops")
async def api_public_drops(request: Request, limit: int = Query(20)):
    if not _require_public_key(request):
        return JSONResponse({"error": "invalid_api_key"}, status_code=401)
    return JSONResponse({"drops": db_instance.get_price_drops(limit) if db_instance else []})


@app.get("/api-docs", response_class=HTMLResponse)
async def api_docs_page(request: Request):
    ctx = template_context(request, {"noindex": False, "active_page": "api-docs"})
    return templates.TemplateResponse("api-docs.html", ctx)


@app.get("/radar", response_class=HTMLResponse)
async def radar(request: Request):
    """Trendyol fiyat radari: en cok aranan urunler ve fiyat dususleri."""
    _ensure_db()
    trending = drops = stats = []
    if db_instance:
        trending = db_instance.get_trending_products(20) or []
        drops = db_instance.get_price_drops(20) or []
        stats = dict(db_instance.get_market_stats() or {})

        def _safe_price(v):
            try:
                f = float(v)
            except (TypeError, ValueError):
                return 0.0
            return f if 0 < f < 1_000_000_000 else 0.0

        ap = _safe_price(stats.get("avg_price"))
        stats["avg_price"] = f"{ap:,.0f} TL" if ap else "-"
        for item in trending:
            for key in ("min_price", "max_price"):
                v = _safe_price(item.get(key))
                item[key] = f"{v:,.0f}" if v else "-"
        for item in drops:
            for key in ("old_price", "new_price", "price"):
                if key in item:
                    v = _safe_price(item.get(key))
                    item[key] = f"{v:,.0f}" if v else "-"
    ctx = template_context(request, {
        "trending": trending, "drops": drops, "stats": stats,
        "noindex": False, "active_page": "radar",
    })
    return templates.TemplateResponse("radar.html", ctx)


@app.get("/endeks", response_class=HTMLResponse)
async def endeks(request: Request):
    """Fiyat Endeksi (TPI) - gunluk ortalama fiyat grafigi."""
    _ensure_db()
    idx = db_instance.get_price_index(14) if db_instance else []
    queries = db_instance.get_query_stats(10) if db_instance else []
    brands = db_instance.get_brand_stats(10) if db_instance else []
    ctx = template_context(request, {
        "index": idx, "queries": queries, "brands": brands,
        "index_json": [{"t": r["day"], "p": _safe_num(r["avg_price"])} for r in (idx or [])],
        "noindex": False, "active_page": "endeks",
    })
    return templates.TemplateResponse("endeks.html", ctx)


@app.get("/analiz", response_class=HTMLResponse)
async def analiz(request: Request):
    """Çoklu mağaza fiyat istihbaratı özeti."""
    _ensure_db()
    stats = dict(db_instance.get_market_stats() or {}) if db_instance else {}
    for k in ("avg_price", "min_price", "max_price", "total"):
        if k in stats:
            stats[k] = _safe_num(stats[k])
    trending = clean_price_rows(db_instance.get_trending_products(10) if db_instance else [],
                                ("min_price", "max_price", "current_price"))
    ctx = template_context(request, {
        "stats": stats, "trending": trending,
        "noindex": False, "active_page": "analiz",
    })
    return templates.TemplateResponse("analiz.html", ctx)


@app.get("/export/products.csv")
async def export_products_csv():
    """Trend verisini CSV olarak sunar (kisisel veri icermez)."""
    import csv, io
    if not db_instance:
        return Response("", media_type="text/csv")
    rows = db_instance.get_trending_products(500)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["product_id", "name", "searches", "min_price", "max_price", "last_seen", "url"])
    for r in rows:
        w.writerow([r.get("product_id", ""), r.get("name", ""), r.get("searches", 0),
                    r.get("min_price", ""), r.get("max_price", ""), r.get("last_seen", ""), r.get("url", "")])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8")


@app.get("/export/products.json")
async def export_products_json():
    """Trend verisini JSON olarak sunar (kisisel veri icermez)."""
    import json
    rows = db_instance.get_trending_products(500) if db_instance else []
    return JSONResponse(rows)


@app.get("/arbitraj", response_class=HTMLResponse)
async def arbitraj(request: Request):
    """Net sepet, birim fiyat ve coklu magaza karsilastirmasi."""
    _ensure_db()
    user = request.session.get("user")
    prefs = db_instance.get_cart_preferences(str(user.get("id", ""))) if (db_instance and user) else {"free_shipping_target": 0, "preferred_product_ids": []}
    products = db_instance.get_all_products(user_id=str(user.get("id", "")), limit=50) if (db_instance and user) else []
    items = [{"product_id": x.get("product_id"), "name": x.get("name"), "price": x.get("current_price"),
              "shipping_cost": 0, "coupon_discount": 0, "sponsored": False} for x in products]
    sim = simulate_cart(items, prefs.get("free_shipping_target", 0), preferred_product_ids=prefs.get("preferred_product_ids"))
    matches = []
    if products and db_instance:
        barcode = (db_instance.get_product(products[0].get("product_id")) or {}).get("barcode") or ""
        if barcode:
            matches = compare_matches(db_instance.get_cross_matches(barcode), products[0].get("current_price"))
    ctx = template_context(request, {"sim": sim, "matches": matches, "noindex": True, "active_page": "arbitraj"})
    return templates.TemplateResponse("arbitraj.html", ctx)


@app.get("/fark-atan", response_class=HTMLResponse)
async def fark_atan(request: Request):
    rows = db_instance.get_price_drops(60) if db_instance else []
    for r in rows:
        r["product_name"] = (db_instance.get_product(r["product_id"]) or {}).get("name", "Ürün") if db_instance else "Ürün"
    ctx = template_context(request, {
        "title": "Fark Atan Fiyatlar", "subtitle": "En büyük fiyat farklarını yakalayan ürünler.",
        "rows": rows, "columns": [("product_name", "Ürün"), ("drop_pct", "Düşüş %"), ("min_price", "En Düşük"), ("max_price", "En Yüksek")],
        "noindex": False, "active_page": "fark-atan",
    })
    return templates.TemplateResponse("liste.html", ctx)


@app.get("/en-ucuzlar", response_class=HTMLResponse)
async def en_ucuzlar(request: Request):
    rows = clean_price_rows(db_instance.get_lowest_180d(60) if db_instance else [],
                            ("min_price", "max_price", "price"))
    ctx = template_context(request, {
        "title": "6 Ayın En Ucuzları", "subtitle": "Son altı aydaki en düşük fiyatlar ve satıcı sayıları.",
        "rows": rows, "columns": [("name", "Ürün"), ("min_price", "En Düşük"), ("max_price", "En Yüksek"), ("samples", "Veri")],
        "noindex": False, "active_page": "en-ucuzlar",
    })
    return templates.TemplateResponse("liste.html", ctx)


@app.get("/yillik", response_class=HTMLResponse)
async def yillik(request: Request, aralik: str = Query("1y")):
    rows = clean_price_rows(db_instance.get_yearly_changes(aralik, 60) if db_instance else [],
                            ("min_price", "max_price", "price"))
    ctx = template_context(request, {
        "title": "Yıllık Fiyat Değişimleri", "subtitle": "Seçili aralıktaki fiyat değişimi.",
        "rows": rows, "aralik": aralik,
        "ranges": [("1y", "1 Yıl"), ("6m", "6 Ay"), ("1m", "1 Ay"), ("1w", "1 Hafta")],
        "columns": [("name", "Ürün"), ("min_price", "En Düşük"), ("max_price", "En Yüksek"), ("change_pct", "Değişim %")],
        "noindex": False, "active_page": "yillik",
    })
    return templates.TemplateResponse("liste.html", ctx)


@app.get("/kategoriler", response_class=HTMLResponse)
async def kategoriler(request: Request):
    from urllib.parse import quote_plus
    data = category_overview()
    for c in data["categories"]:
        c["url"] = "/kategoriler/" + quote_plus(c["name"])
    return templates.TemplateResponse("kategoriler.html", template_context(request, {
        "data": data, "noindex": False, "active_page": "kategoriler",
    }))


@app.get("/kategoriler/{category}", response_class=HTMLResponse)
async def kategori_detay(request: Request, category: str, alt: str = "",
                         store: str = "", sort: str = "", minp: str = "",
                         maxp: str = "", brand: str = "", rating: str = "",
                         coupon: str = "", campaign: str = "", free_ship: str = "",
                         used: str = "1"):
    from urllib.parse import quote_plus, urlencode
    from collections import Counter
    data = category_overview()
    current = next((c for c in data["categories"] if c["name"].lower() == category.lower()), None)
    if not current:
        return RedirectResponse("/kategoriler", status_code=302)
    products = []
    try:
        products = fetch_category_products(current["name"], alt, limit=24)
        for item in products:
            item["deal_score"] = deal_score(item)
    except Exception:
        products = []

    def _price(r):
        try: return float(r.get("price") or r.get("current_price") or 0)
        except (TypeError, ValueError): return 0.0

    def _brand(r):
        b = str(r.get("brand") or "").strip()
        return b if b else (str(r.get("name") or "").split()[0] if r.get("name") else "-")

    store_counts = Counter(str(r.get("marketplace") or "diger").lower() for r in products)
    brand_counts = Counter(_brand(r) for r in products)
    prices = [_price(r) for r in products if _price(r) > 0]

    store_vals = request.query_params.getlist("store")
    if store_vals:
        store = ",".join(store_vals)
    stores_sel = set(x.strip().lower() for part in str(store).split(",")
                     for x in part.split(",") if x.strip())
    filtered = []
    for r in products:
        pr = _price(r)
        if stores_sel and (str(r.get("marketplace") or "").lower() not in stores_sel
                and not any(str((o or {}).get("marketplace") or "").lower() in stores_sel
                            for o in (r.get("offers") or []))):
            continue
        if minp and pr < float(minp): continue
        if maxp and pr > float(maxp): continue
        if brand and _brand(r).lower() != str(brand).lower(): continue
        if rating and float(r.get("rating") or 0) < float(rating): continue
        if coupon and not (r.get("coupon") or "kupon" in str(r.get("campaign_name") or "").lower()): continue
        if campaign and not (r.get("campaign_name") or r.get("basket_price")): continue
        if free_ship and not (r.get("free_cargo") or "kargo bedava" in str(r.get("campaign_name") or "").lower()): continue
        if not used and any(w in str(r.get("name") or "").lower()
                           for w in ("ikinci el", "yenilenmis", "yenilenmiş", "outlet")):
            continue
        filtered.append(r)
    products = filtered
    if sort == "price_asc":
        products.sort(key=_price)
    elif sort == "price_desc":
        products.sort(key=lambda r: -_price(r))
    elif sort == "rating":
        products.sort(key=lambda r: -float(r.get("rating") or 0))
    else:
        products.sort(key=lambda r: (-(r.get("deal_score") or 0), float(r.get("price") or 0)))

    def furl(**overrides):
        params = {"category": current["name"]}
        if alt:
            params["alt"] = alt
        for key, val in (("subcat", subcat), ("store", store), ("sort", sort), ("minp", minp), ("maxp", maxp),
                         ("brand", brand), ("rating", rating), ("coupon", coupon),
                         ("campaign", campaign), ("free_ship", free_ship), ("used", used)):
            if val not in (None, "", 0, "0"):
                params[key] = val
        params.update({k: v for k, v in overrides.items() if v not in (None, "")})
        return "/kategoriler/" + quote_plus(current["name"]) + "?" + urlencode(params)

    return templates.TemplateResponse("kategori_detay.html", template_context(request, {
        "category": current, "products": products, "alt": alt,
        "stores": sorted(store_counts.items(), key=lambda x: -x[1]),
        "brands": sorted(brand_counts.items(), key=lambda x: -x[1])[:12],
        "price_min": int(min(prices)) if prices else 0,
        "price_max": int(max(prices)) if prices else 0,
        "filters": {"store": store, "sort": sort, "minp": minp, "maxp": maxp,
                    "brand": brand, "rating": rating, "coupon": coupon,
                    "campaign": campaign, "free_ship": free_ship, "used": used},
        "furl": furl,
        "noindex": False, "active_page": "kategoriler",
    }))


@app.get("/kategori/{category}", response_class=HTMLResponse)
async def kategori(request: Request, category: str):
    _ensure_db()
    products = []
    if db_instance:
        try:
            products = db_instance.get_all_products(limit=200) or []
            products = [x for x in products if (x.get("category") or "").lower() == str(category).lower()]
        except Exception:
            products = []
    ctx = template_context(request, {
        "category": category, "products": products, "noindex": True, "active_page": "kategori",
    })
    return templates.TemplateResponse("kategori.html", ctx)


@app.get("/birim-fiyatlar", response_class=HTMLResponse)
async def birim_fiyatlar(request: Request):
    rows = []
    if db_instance:
        for x in (db_instance.get_all_products(limit=300) or []):
            pack, unit = parse_pack_size(x.get("name"))
            if not pack:
                continue
            up = unit_price(x.get("current_price"), pack, unit)
            rows.append({
                "product_id": x.get("product_id"), "name": x.get("name"),
                "pack": f"{pack} {unit}", "unit_price": up[0] if up else None,
            })
        rows.sort(key=lambda r: r.get("unit_price") or 0)
    ctx = template_context(request, {
        "title": "Adetli Al Az Öde", "subtitle": "Paket fiyatına değil birim fiyatına bak.",
        "rows": rows[:60], "columns": [("name", "Ürün"), ("pack", "Paket"), ("unit_price", "Birim fiyat")],
        "noindex": False, "active_page": "birim-fiyatlar",
    })
    return templates.TemplateResponse("liste.html", ctx)


@app.get("/sepette", response_class=HTMLResponse)
async def sepette(request: Request):
    rows = db_instance.get_basket_discounts(60) if db_instance else []
    ctx = template_context(request, {
        "title": "Sepette İndirimle En Ucuz", "subtitle": "Kupon ve sepet indirimleriyle net fiyatlar.",
        "rows": rows, "columns": [("seller_name", "Satıcı"), ("coupon_discount", "Kupon"), ("net_total", "Net"), ("campaign_name", "Kampanya")],
        "noindex": False, "active_page": "sepette",
    })
    return templates.TemplateResponse("liste.html", ctx)


@app.get("/karsilastirma-listesi", response_class=HTMLResponse)
async def compare_list_page(request: Request):
    user = request.session.get("user")
    ids = []
    products = []
    if user and db_instance:
        ids = db_instance.get_compare_list(str(user.get("id", "")))
        for pid in ids[:50]:
            pr = db_instance.get_product(pid)
            if pr:
                products.append(pr)
    ctx = template_context(request, {
        "compare_ids": ids, "compare_products": products,
        "noindex": True, "active_page": "compare-list",
    })
    return templates.TemplateResponse("karsilastirma_listesi.html", ctx)


@app.post("/compare-list/add")
async def compare_list_add(request: Request):
    user = request.session.get("user")
    if not user:
        return JSONResponse({"error": "login_required"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    pid = str(body.get("product_id", "") or "")
    uid = str(user.get("id", ""))
    ids = db_instance.get_compare_list(uid) if db_instance else []
    if pid and pid not in ids:
        ids.append(pid)
        ids = ids[-20:]
    if db_instance:
        db_instance.save_compare_list(uid, ids)
    return JSONResponse({"ids": ids})


@app.post("/compare-list/remove")
async def compare_list_remove(request: Request):
    user = request.session.get("user")
    if not user:
        return JSONResponse({"error": "login_required"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    pid = str(body.get("product_id", "") or "")
    uid = str(user.get("id", ""))
    ids = db_instance.get_compare_list(uid) if db_instance else []
    ids = [x for x in ids if x != pid]
    if db_instance:
        db_instance.save_compare_list(uid, ids)
    return JSONResponse({"ids": ids})


@app.get("/brosurler", response_class=HTMLResponse)
async def brosurler(request: Request):
    rows = []
    if db_instance:
        try:
            db_instance.cursor.execute(
                "SELECT campaign_name, COUNT(*) AS cnt, MIN(price) AS min_price, MAX(price) AS max_price FROM search_snapshots WHERE campaign_name IS NOT NULL AND campaign_name != '' GROUP BY campaign_name ORDER BY cnt DESC LIMIT 50"
            )
            cols = [d[0] for d in db_instance.cursor.description]
            rows = [dict(zip(cols, r)) for r in db_instance.cursor.fetchall()]
        except Exception:
            rows = []
    ctx = template_context(request, {"title": "Broşürler ve Aktüel", "subtitle": "Tespit edilen kampanyalar ve ürün sayıları.", "rows": rows,
                                     "columns": [("campaign_name", "Kampanya"), ("cnt", "Ürün"), ("min_price", "En Düşük"), ("max_price", "En Yüksek")],
                                     "noindex": False, "active_page": "brosurler"})
    return templates.TemplateResponse("liste.html", ctx)


@app.get("/aktuel", response_class=HTMLResponse)
async def aktuel(request: Request):
    rows = []
    if db_instance:
        try:
            drops = db_instance.get_price_drops(30)
            for d in drops:
                d["product_name"] = (db_instance.get_product(d["product_id"]) or {}).get("name", "Ürün")
                d["campaign_name"] = "Fiyat düşüşü"
            rows = drops
        except Exception:
            rows = []
    ctx = template_context(request, {"title": "Aktüel Ürünler", "subtitle": "Yakalanan fiyat düşüşleri ve fırsatlar.", "rows": rows,
                                     "columns": [("product_name", "Ürün"), ("drop_pct", "Düşüş %"), ("min_price", "En Düşük"), ("max_price", "En Yüksek")],
                                     "noindex": False, "active_page": "aktuel"})
    return templates.TemplateResponse("liste.html", ctx)


@app.get("/magazalar", response_class=HTMLResponse)
async def magazalar(request: Request):
    from services.marketplace import ADAPTERS
    adapters = [{"name": k, "label": getattr(a, "label", k.replace("_", " ").title()), "active_search": (k in {"trendyol","akakce","hepsiburada","generic"} or getattr(a, "active_search", False)), "degraded": bool(getattr(a, "degraded", False)), "degraded_reason": str(getattr(a, "degraded_reason", "") or "")} for k, a in ADAPTERS.items()]
    akakce_stats = db_instance.get_marketplace_store_stats("akakce") if db_instance else {"total": 0, "active": 0, "last_seen_at": None}
    akakce_stores = db_instance.list_marketplace_stores(source="akakce", limit=1200, offset=0, active_only=True) if db_instance else []
    ctx = template_context(request, {
        "title": "Tüm Mağazalar", "subtitle": "Trendcord'un desteklediği pazaryerleri ve mağazalar.",
        "stores": adapters, "adapters": adapters,
        "akakce_stats": akakce_stats, "akakce_stores": akakce_stores,
        "noindex": False, "active_page": "magazalar",
    })
    return templates.TemplateResponse("magazalar.html", ctx)


@app.get("/api/marketplace/stores")
async def api_marketplace_stores(source: str = "akakce", limit: int = 2000, offset: int = 0):
    if not db_instance:
        return JSONResponse({"stores": [], "total": 0})
    stores = db_instance.list_marketplace_stores(source=source, limit=limit, offset=offset, active_only=True)
    total = db_instance.count_marketplace_stores(source=source, active_only=True)
    stats = db_instance.get_marketplace_store_stats(source=source)
    return JSONResponse({"source": source, "total": total, "stats": stats, "stores": stores})


@app.get("/api/marketplace/stores/stats")
async def api_marketplace_stores_stats(source: str = "akakce"):
    if not db_instance:
        return JSONResponse({"source": source, "total": 0, "active": 0, "last_seen_at": None})
    return JSONResponse(db_instance.get_marketplace_store_stats(source=source))


@app.get("/api/marketplace/search")
async def api_marketplace_search(q: str, limit: int = 5):
    from services.marketplace import search_all
    rows = search_all(q, limit=max(1, min(int(limit), 10)))
    return JSONResponse({"query": q, "count": len(rows), "results": rows})


@app.get("/api/campaigns")
async def api_campaigns(site: str = "", limit: int = 200):
    """8 magazanin public kampanya, kupon ve indirim gunleri."""
    from services.campaigns import all_campaigns, coupons
    rows = all_campaigns(site or None, limit=max(1, min(int(limit), 500)))
    return JSONResponse({
        "count": len(rows),
        "coupon_count": len([c for c in rows if c.get("code")]),
        "results": rows,
        "sources": ["reverse-api-engineer", "REA", "Playwright"],
    })


@app.post("/admin/stores/sync")
async def admin_stores_sync(request: Request):
    redirect = await owner_redirect(request)
    if redirect:
        return redirect
    from services.store_directory import sync_akakce_sellers
    result = sync_akakce_sellers(db_instance)
    return JSONResponse(result)


@app.post("/admin/stores/enrich")
async def admin_stores_enrich(request: Request, limit: int = 30, delay: float = 1.5):
    redirect = await owner_redirect(request)
    if redirect:
        return redirect
    limit = max(1, min(int(limit), 100))
    delay = max(0.5, min(float(delay), 5.0))
    from services.store_directory import enrich_store_websites
    result = enrich_store_websites(db_instance, source="akakce", limit=limit, delay=delay)
    return JSONResponse(result)


@app.get("/admin/scraper/health")
async def admin_scraper_health(request: Request, limit: int = 500):
    redirect = await owner_redirect(request)
    if redirect:
        return redirect
    limit = max(1, min(int(limit), 1000))
    rows = db_instance.list_scraper_health(limit=limit) if db_instance and hasattr(db_instance, "list_scraper_health") else []
    return JSONResponse({"count": len(rows), "items": rows})


@app.post("/admin/scraper/smoke")
async def admin_scraper_smoke(request: Request, limit: int = 20, delay: float = 1.5):
    redirect = await owner_redirect(request)
    if redirect:
        return redirect
    limit = max(1, min(int(limit), 50))
    delay = max(0.5, min(float(delay), 5.0))
    from services.scraper_smoke import smoke_adapters
    result = smoke_adapters(db_instance, limit=limit, delay=delay)
    return JSONResponse(result)


@app.get("/api/akakce/product")
async def api_akakce_product(url: str, product_id: str = "", persist: int = 0):
    """Akakçe ürün sayfasını parse eder; persist=1 ise teklifleri DB'ye yazar."""
    from services.akakce import fetch_akakce_product, persist_akakce_offers
    data = fetch_akakce_product(url)
    if not data:
        return JSONResponse({"error": "fetch_failed"}, status_code=404)
    result = {"ok": True, "product": data}
    if persist and db_instance and product_id:
        result["persist"] = persist_akakce_offers(db_instance, product_id, data)
    return JSONResponse(result)


@app.get("/glitch", response_class=HTMLResponse)
async def glitch_page(request: Request):
    """Hata fiyat olaylari (topluluk onayi bekleyenler)."""
    _ensure_db()
    events = db_instance.list_glitch_events(limit=30) if db_instance else []
    for ev in events:
        ev["product_name"] = (db_instance.get_product(ev["product_id"]) or {}).get("name", "Ürün") if db_instance else "Ürün"
    ctx = template_context(request, {"events": events, "noindex": True, "active_page": "glitch"})
    return templates.TemplateResponse("glitch.html", ctx)


@app.get("/arama", response_class=HTMLResponse)
async def arama(request: Request, q: str = Query(""), page: int = 1,
                store: str = "", sort: str = "", minp: str = "", maxp: str = "",
                brand: str = "", rating: str = "", coupon: str = "",
                campaign: str = "", free_ship: str = "", used: str = "1",
                cat: str = "", subcat: str = ""):
    """Herkese acik urun arama: 8 sitenin tamamindan canli urunler, sayfalı."""
    # Sayisal parametreler formdan bos string olarak gelebilir; güvenli parse.
    def _to_float(v, default=0.0):
        try:
            v = str(v).strip()
            return float(v) if v else default
        except (TypeError, ValueError):
            return default
    minp = _to_float(minp)
    maxp = _to_float(maxp)
    rating = _to_float(rating)
    coupon = 1 if str(coupon).strip() in ("1", "true", "on") else 0
    campaign = 1 if str(campaign).strip() in ("1", "true", "on") else 0
    free_ship = 1 if str(free_ship).strip() in ("1", "true", "on") else 0
    used = 0 if str(used).strip() in ("0", "false", "off") else 1
    page = max(1, min(int(page or 1), 200))
    _ensure_db()
    q = (q or "").strip()
    page = max(1, min(int(page or 1), 200))
    per_page = 24
    results = []
    tracked = []
    pool_key = "arama_pool:" + q.lower()
    from services.fetcher import _cache_get, _cache_set
    cached = _cache_get(pool_key) if q else None
    if cached and isinstance(cached.get("results"), list) and cached["results"]:
        results = list(cached["results"])
        tracked = list(cached.get("tracked") or [])
    elif q and db_instance:
        try:
            tracked = db_instance.search_products(query=q, limit=50) or []
        except Exception:
            tracked = []
        # Canli magaza aramasi: kategori tespit edilip sadece ilgili sitelere sorulur.
        try:
            from services.marketplace import search_all
            category = detect_category(q)
            live = search_all(q, limit=80, category=category) or []
        except Exception:
            live = []
        # Canli sonuclari takip edilen urunle eslestir: gorsel/kampanya/sepet fiyati
        import re as _re
        by_url = {}
        by_pid = {}
        for t in tracked:
            if t.get("url"):
                by_url[t["url"].strip()] = t
            if t.get("product_id"):
                by_pid[str(t["product_id"])] = t
        import hashlib as _hashlib
        seen = set()
        for item in live:
            url = (item.get("url") or "").strip()
            # Canli sonuca kararli kimlik: URL hash'i (products tablosuna yazilmaz)
            if url:
                pid = "mkt_" + _hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
                item["product_id"] = pid
                try:
                    db_instance.save_snapshot_product(
                        pid, q, item.get("name"),
                        item.get("price") or item.get("current_price"),
                        item.get("image_url"), url)
                except Exception:
                    pass
            t = by_url.get(url)
            if not t:
                m = _re.search(r"-p-(\d+)", url)
                if m:
                    t = by_pid.get(m.group(1))
            if t:
                for k in ("image_url", "current_price", "original_price", "basket_price", "campaign_name", "discount_pct"):
                    if not item.get(k) and t.get(k):
                        item[k] = t[k]
            key = url or item.get("name")
            if key and key not in seen:
                seen.add(key)
                results.append(item)
        for item in tracked:
            key = item.get("url") or item.get("product_id") or item.get("name")
            if key and key not in seen:
                seen.add(key)
                results.append(item)
    def _has_price(it):
        for k in ("current_price", "price", "basket_price"):
            try:
                if it.get(k) and float(it[k]) > 0:
                    return True
            except (TypeError, ValueError):
                pass
        return False
    results = [r for r in results if _has_price(r)]

    # Tum magazalarin urunleri sirayla (round-robin) karisik, hicbiri 3 ile sinirli degil.
    balanced = []
    by_market = {}
    for r in results:
        by_market.setdefault(r.get("marketplace") or "diger", []).append(r)
    max_len = max((len(v) for v in by_market.values()), default=0)
    for i in range(max_len):
        for _mk, items in by_market.items():
            if i < len(items):
                balanced.append(items[i])
    results = balanced or results
    if q and results:
        from services.relevance import apply as apply_relevance
        results = apply_relevance(q, results)
        _cache_set(pool_key, {"results": results[:300], "tracked": tracked[:50]})

    # ---- Akakce-tarzi detayli filtreler ----
    from collections import Counter
    from urllib.parse import urlencode

    def _price(r):
        for k in ("price", "current_price"):
            try:
                v = float(r.get(k) or 0)
                if v > 0:
                    return v
            except (TypeError, ValueError):
                pass
        return 0.0

    def _brand(r):
        b = str(r.get("brand") or "").strip()
        if b:
            return b
        name = str(r.get("name") or "").strip()
        return name.split()[0] if name else "-"

    def _mk(r):
        return str(r.get("marketplace") or "diger").lower()

    # Secenekler filtrelenmemis havuzdan uretilir (sayilar sabit kalir).
    store_counts = Counter(_mk(r) for r in results)
    brand_counts = Counter(_brand(r) for r in results)
    prices = [_price(r) for r in results if _price(r) > 0]

    from services.category_feed import classify_subcategories
    for r in results:
        r["subcats"] = classify_subcategories(r.get("name") or "")
    subcat_counts = Counter(sc for r in results for sc in r.get("subcats", []))

    from services.category_feed import classify_subcategories
    for r in results:
        r["subcats"] = classify_subcategories(r.get("name") or "")
    subcat_counts = Counter(sc for r in results for sc in r.get("subcats", []))
    price_min = int(min(prices)) if prices else 0
    price_max = int(max(prices)) if prices else 0

    _store_vals = request.query_params.getlist("store")
    if _store_vals:
        store = ",".join(_store_vals)
    stores_sel = set(x.strip().lower() for part in str(store).split(",")
                     for x in part.split(",") if x.strip())
    filtered = []
    for r in results:
        pr = _price(r)
        if stores_sel:
            mk = _mk(r)
            mks = {mk} | {str((o or {}).get("marketplace") or "").lower()
                          for o in (r.get("offers") or [])}
            if not (stores_sel & mks):
                continue
        if minp and pr < float(minp):
            continue
        if maxp and pr > float(maxp):
            continue
        if brand and _brand(r).lower() != str(brand).lower():
            continue
        if subcat:
            wanted = set(x.strip().lower() for x in str(subcat).split(",") if x.strip())
            if not (wanted & set(x.lower() for x in (r.get("subcats") or []))):
                continue
        if rating and float(r.get("rating") or 0) < float(rating):
            continue
        if coupon and not (r.get("coupon") or "kupon" in str(r.get("campaign_name") or "").lower()):
            continue
        if campaign and not (r.get("campaign_name") or r.get("basket_price")):
            continue
        if free_ship and not (r.get("free_cargo") or "kargo bedava" in str(r.get("campaign_name") or "").lower()):
            continue
        if not used and any(w in str(r.get("name") or "").lower()
                            for w in ("ikinci el", "yenilenmis", "yenilenmiş", "outlet")):
            continue
        filtered.append(r)
    results = filtered

    if sort == "price_asc":
        results.sort(key=_price)
    elif sort == "price_desc":
        results.sort(key=lambda r: -_price(r))
    elif sort == "rating":
        results.sort(key=lambda r: -float(r.get("rating") or 0))

    total = len(results)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    page_results = results[(page - 1) * per_page: page * per_page]

    def furl(**overrides):
        params = {"q": q}
        for key, val in (("subcat", subcat), ("store", store), ("sort", sort), ("minp", minp), ("maxp", maxp),
                         ("brand", brand), ("rating", rating), ("coupon", coupon),
                         ("campaign", campaign), ("free_ship", free_ship), ("used", used)):
            if val not in (None, "", 0, "0"):
                params[key] = val
        params.update({k: v for k, v in overrides.items() if v not in (None, "")})
        return "/arama?" + urlencode(params)

    pagination = {
        "page": page, "total_pages": total_pages, "total": total,
        "per_page": per_page, "has_prev": page > 1, "has_next": page < total_pages,
    }

    ctx = template_context(request, {
        "q": q,
        "results": page_results,
        "pagination": pagination,
        "stores": sorted(store_counts.items(), key=lambda x: -x[1]),
        "brands": sorted(brand_counts.items(), key=lambda x: -x[1])[:15],
        "subcategories": sorted(subcat_counts.items(), key=lambda x: -x[1])[:25],
        "price_min": price_min, "price_max": price_max,
        "filters": {"subcat": subcat, "cat": cat, "store": store, "sort": sort, "minp": minp, "maxp": maxp,
                    "brand": brand, "rating": rating, "coupon": coupon,
                    "campaign": campaign, "free_ship": free_ship, "used": used},
        "furl": furl,
        "tracked_count": len(tracked),
        "noindex": not bool(q),
        "active_page": "search",
    })
    return templates.TemplateResponse("arama.html", ctx)


@app.get("/stats")
async def stats_page(request: Request):
    return templates.TemplateResponse("stats.html", template_context(request))

@app.get("/privacy")
async def privacy(request: Request):
    return templates.TemplateResponse("privacy.html", template_context(request))

@app.get("/terms")
async def terms(request: Request):
    return templates.TemplateResponse("terms.html", template_context(request))

@app.get("/google3fb4e7897ecc29e4.html")
async def google_site_verification():
    """Google Search Console domain verification file (must be at root)."""
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        "google-site-verification: google3fb4e7897ecc29e4.html",
        media_type="text/html",
    )


@app.get("/robots.txt")
async def robots():
    content = "User-agent: *\nAllow: /\nDisallow: /admin/\nDisallow: /dashboard\nDisallow: /api/\nSitemap: https://trendcord.miracdeveloper.com.tr/sitemap.xml\n"
    return Response(content, media_type="text/plain")


@app.get("/sitemap.xml")
async def sitemap(request: Request):
    base_url = "https://trendcord.miracdeveloper.com.tr"
    from datetime import datetime
    now = datetime.now().strftime("%Y-%m-%d")
    urls = []

    def add(loc, lastmod=None, changefreq="weekly", priority="0.5"):
        urls.append((loc, lastmod or now, changefreq, priority))

    # Statik sayfalar
    add(f"{base_url}/", now, "weekly", "1.0")
    add(f"{base_url}/features", now, "monthly", "0.9")
    add(f"{base_url}/how-it-works", now, "monthly", "0.9")
    add(f"{base_url}/compare", now, "weekly", "0.7")
    add(f"{base_url}/stats", now, "daily", "0.7")
    add(f"{base_url}/servers", now, "daily", "0.8")
    add(f"{base_url}/users", now, "daily", "0.7")
    add(f"{base_url}/privacy", now, "yearly", "0.3")
    add(f"{base_url}/terms", now, "yearly", "0.3")
    add(f"{base_url}/komutlar", now, "monthly", "0.6")
    add(f"{base_url}/mcp", now, "monthly", "0.6")
    add(f"{base_url}/radar", now, "daily", "0.7")
    add(f"{base_url}/analiz", now, "daily", "0.6")
    add(f"{base_url}/api-docs", now, "monthly", "0.6")
    add(f"{base_url}/fark-atan", now, "daily", "0.7")
    add(f"{base_url}/en-ucuzlar", now, "daily", "0.7")
    add(f"{base_url}/yillik", now, "daily", "0.6")
    add(f"{base_url}/birim-fiyatlar", now, "daily", "0.6")
    add(f"{base_url}/sepette", now, "daily", "0.6")
    add(f"{base_url}/endeks", now, "daily", "0.7")

    # Dinamik: ürün detay sayfaları
    try:
        if db_instance:
            for p in db_instance.get_all_products()[:5000]:
                pid = p.get("product_id")
                if not pid:
                    continue
                lm = (p.get("last_checked") or "")[:10] or now
                add(f"{base_url}/product/{pid}", lm, "daily", "0.6")
    except Exception:
        pass

    # Dinamik: sunucu detay sayfaları
    try:
        guild_ids = []
        if bot_instance:
            guild_ids = [str(g.id) for g in bot_instance.guilds]
        elif db_instance:
            guild_ids = [g.get("guild_id") for g in (db_instance.get_all_guilds_from_db() or []) if g.get("guild_id")]
        for gid in guild_ids[:2000]:
            add(f"{base_url}/servers/{gid}", now, "daily", "0.6")
    except Exception:
        pass

    # Dinamik: kullanıcı profil sayfaları
    try:
        if db_instance:
            for u in (db_instance.get_all_users() or [])[:5000]:
                uid = u.get("user_id")
                if not uid:
                    continue
                lm = (u.get("last_login") or "")[:10] or now
                add(f"{base_url}/users/{uid}", lm, "weekly", "0.5")
    except Exception:
        pass

    items = "\n".join(
        f"""    <url>
        <loc>{loc}</loc>
        <lastmod>{lm}</lastmod>
        <changefreq>{cf}</changefreq>
        <priority>{pr}</priority>
    </url>""" for loc, lm, cf, pr in urls
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{items}
</urlset>"""
    return Response(content=xml, media_type="application/xml")

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, guild_id: str = Query(None), page: int = Query(1)):
    user = request.session.get("user")
    token = request.session.get("access_token")
    if not user or not token: return RedirectResponse("/login")
    
    uid = str(user['id'])
    is_owner = uid == OWNER_ID
    
    active_guilds = []
    current_guild = None
    try:
        user_guilds = await get_user_guilds(token)
        bot_guild_ids = {str(g.id) for g in bot_instance.guilds} if bot_instance else set()
        if is_owner:
            # Bot admin: tüm sunucuları göster
            for g in user_guilds:
                if str(g['id']) in bot_guild_ids:
                    g["icon_url"] = f"https://cdn.discordapp.com/icons/{g['id']}/{g['icon']}.png" if g.get("icon") else None
                    active_guilds.append(g)
                    if guild_id and str(g['id']) == str(guild_id): current_guild = g
        else:
            for g in user_guilds:
                if (int(g.get('permissions', 0)) & 0x8) == 0x8 or g.get('owner'):
                    if str(g['id']) in bot_guild_ids:
                        g["icon_url"] = f"https://cdn.discordapp.com/icons/{g['id']}/{g['icon']}.png" if g.get("icon") else None
                        active_guilds.append(g)
                        if guild_id and str(g['id']) == str(guild_id): current_guild = g
    except HTTPException as e:
        if e.status_code == 401:
            request.session.clear()
            return RedirectResponse("/login")
    except: pass

    PER_PAGE = 50
    page = max(1, int(page or 1))
    if is_owner:
        total_count = db_instance.count_products(guild_id=guild_id) if db_instance else 0
        products = db_instance.get_all_products(guild_id=guild_id, limit=PER_PAGE, offset=(page-1)*PER_PAGE) if db_instance else []
    else:
        if guild_id and db_instance:
            total_count = db_instance.count_products(guild_id=guild_id)
            products = db_instance.get_all_products(guild_id=guild_id, limit=PER_PAGE, offset=(page-1)*PER_PAGE)
        elif db_instance:
            total_count = db_instance.count_products(user_id=uid)
            products = db_instance.get_all_products(user_id=uid, limit=PER_PAGE, offset=(page-1)*PER_PAGE)
        else:
            total_count = 0
            products = []
    total_pages = max(1, (total_count + PER_PAGE - 1) // PER_PAGE)
    page = min(page, total_pages)

    # Discord API'den kullanıcı avatarlarını çek
    user_avatars = {}
    if bot_instance:
        unique_ids = list(set(p['user_id'] for p in products if p.get('user_id')))
        bot_token = os.getenv('DISCORD_TOKEN', '')
        headers = {"Authorization": f"Bot {bot_token}"}
        async with httpx.AsyncClient(timeout=5.0) as client:
            for uid_key in unique_ids[:50]:
                try:
                    resp = await client.get(f"https://discord.com/api/v10/users/{uid_key}", headers=headers)
                    if resp.status_code == 200:
                        udata = resp.json()
                        av = udata.get("avatar")
                        uid_int = int(uid_key)
                        if av:
                            ext = "gif" if av.startswith("a_") else "png"
                            user_avatars[uid_key] = f"https://cdn.discordapp.com/avatars/{uid_int}/{av}.{ext}"
                        else:
                            user_avatars[uid_key] = f"https://cdn.discordapp.com/embed/avatars/{(uid_int >> 22) % 6}.png"
                    else:
                        user_avatars[uid_key] = ""
                except Exception as e:
                    print(f"[AVATAR] httpx error ({uid_key}): {e}")
                    user_avatars[uid_key] = ""

    invite_url = build_invite_url(os.getenv('CLIENT_ID', ''))

    ctx = template_context(request, {
        "request": request, "user": user, "products": products,
        "guilds": active_guilds, "current_guild": current_guild, "invite_url": invite_url,
        "is_owner": is_owner, "get_guild_name": get_guild_name,
        "user_avatars": user_avatars, "noindex": True,
        "page": page, "total_pages": total_pages, "total_count": total_count,
        "per_page": PER_PAGE,
        "glitches": [
            {**g, "product_name": (db_instance.get_product(g["product_id"]) or {}).get("name", "Ürün")}
            for g in (db_instance.list_glitch_events(status="PENDING", limit=5) if db_instance else [])
        ],
    })
    return templates.TemplateResponse("dashboard.html", ctx)

@app.post("/product/add")
async def add_product(request: Request, url: str = Form(...), guild_id: str = Form(None)):
    user = request.session.get("user")
    if not user or not guild_id: return RedirectResponse("/dashboard", status_code=303)
    data = await asyncio.get_event_loop().run_in_executor(None, functools.partial(bot_instance.scraper.scrape_product, url))
    if data:
        target_channel = "0"
        try:
            g = bot_instance.get_guild(int(guild_id))
            target_channel = str(g.system_channel.id) if g.system_channel else str(next((c.id for c in g.text_channels if c.permissions_for(g.me).send_messages), "0"))
        except: pass
        db_instance.add_product(data, guild_id, user['id'], target_channel, username=user.get('username', ''), avatar_url=user.get('avatar_url', ''))
        return RedirectResponse(f"/dashboard?guild_id={guild_id}&added=1", status_code=303)
    return RedirectResponse(f"/dashboard?guild_id={guild_id}&error=1", status_code=303)

def _may_delete_product(session, pid: str) -> bool:
    """Urunu silmeye yetki var mi? (kendi urunu veya bot yoneticisi)"""
    user = session.get("user")
    if not user or not db_instance:
        return False
    uid = str(user.get("id", ""))
    if uid == OWNER_ID:
        return True
    p = db_instance.get_product(pid)
    if not p:
        return False
    if str(p.get("user_id")) == uid:
        return True
    gid = str(p.get("guild_id") or "")
    if not gid.isdigit() or bot_instance is None or not uid.isdigit():
        return False
    try:
        g = bot_instance.get_guild(int(gid))
    except Exception:
        return False
    if g is None:
        return False
    m = g.get_member(int(uid))
    p_ = m.guild_permissions if m else None
    return bool(p_ and (p_.manage_guild or p_.administrator))


_refresh_tasks: dict = {}
_refresh_last: dict = {}
REFRESH_COOLDOWN = int(os.getenv("REFRESH_COOLDOWN_SECONDS", "90") or 90)


def _schedule_refresh(guild_id=None) -> int:
    """Fiyat tazelemesi bot tarafinda baslatilir (tek istek = tek gorev).

    Donus: 1 baslatildi, -1 zaten calisiyor, 0 bot yok/limitli.
    """
    key = str(guild_id or "all")
    now = time.time()
    if key in _refresh_tasks and not _refresh_tasks[key].done():
        return -1  # zaten calisiyor
    if now - _refresh_last.get(key, 0) < REFRESH_COOLDOWN:
        return -1  # cok yakin zamanda baslatildi (spam korumasi)
    try:
        import main as botmain
    except Exception:
        return 0
    if botmain.bot is None or not botmain.bot.is_ready():
        return 0
    task = asyncio.create_task(botmain.force_refresh(guild_id=guild_id))
    _refresh_last[key] = now
    _refresh_tasks[key] = task
    task.add_done_callback(lambda t: _refresh_tasks.pop(key, None))
    return 1


@app.post("/dashboard/tazele")
async def dashboard_refresh(request: Request, guild_id: str = Form(None)):
    """Dashboard'daki 'Fiyatlari tazele' butonu."""
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login", status_code=303)
    uid = str(user.get("id", ""))
    state = _schedule_refresh(guild_id or None)
    target = f"/dashboard?guild_id={guild_id}&refreshing={state}" if guild_id \
        else f"/dashboard?refreshing={state}"
    return RedirectResponse(target, status_code=303)


@app.post("/product/delete/{pid}")
async def delete_product(request: Request, pid: str, guild_id: str = Form(None)):
    if _may_delete_product(request.session, pid):
        db_instance.delete_product(pid)
    else:
        return RedirectResponse(
            f"/dashboard?guild_id={guild_id or ''}&error=delete_forbidden", status_code=303)
    redirect_path = f"/dashboard?guild_id={guild_id}" if guild_id else "/dashboard"
    return RedirectResponse(redirect_path + "&deleted=1", status_code=303)


@app.post("/product/delete-bulk")
async def delete_products_bulk(request: Request,
                               pids: str = Form(""),
                               guild_id: str = Form(None)):
    """Secilen urunleri toplu siler. Donus: dashboard'a geri doner."""
    ids = [x for x in (pids or "").split(",") if x.strip()][:100]
    silinen = 0
    for pid in ids:
        if _may_delete_product(request.session, pid.strip()):
            if db_instance.delete_product(pid.strip()).get("product"):
                silinen += 1
    redirect_path = f"/dashboard?guild_id={guild_id}" if guild_id else "/dashboard"
    return RedirectResponse(f"{redirect_path}&deleted={silinen}", status_code=303)

@app.get("/product/{pid}", response_class=HTMLResponse)
async def product_detail(request: Request, pid: str):
    _ensure_db()
    product = db_instance.get_product(pid) if db_instance else None
    is_snapshot = False
    if not product and db_instance and pid.startswith("mkt_"):
        product = db_instance.get_snapshot_product(pid)
        is_snapshot = bool(product)
    if not product:
        return templates.TemplateResponse("404.html", template_context(request, {"noindex": True}), status_code=404)

    history_desc = (db_instance.get_snapshot_price_history(pid, limit=300) if is_snapshot
                    else db_instance.get_product_price_history(pid, limit=300)) or []
    chrono = list(reversed(history_desc))
    prices = [float(h["price"]) for h in chrono if h.get("price") is not None]

    stats = {"count": len(prices), "min": None, "max": None, "avg": None,
             "change_pct": None, "first_ts": None}
    if prices:
        stats["min"] = min(prices)
        stats["max"] = max(prices)
        stats["avg"] = round(sum(prices) / len(prices))
        first_p = prices[0]
        cur = float(product["current_price"] or first_p)
        if first_p > 0:
            stats["change_pct"] = round((cur - first_p) / first_p * 100, 1)
        stats["first_ts"] = (chrono[0].get("timestamp") or "")[:16]

    chart = [{"t": (h.get("timestamp") or "")[:16], "p": float(h["price"])}
             for h in chrono if h.get("price") is not None]
    chart_all = [{"t": (h.get("timestamp") or ""), "p": float(h["price"])}
                 for h in chrono if h.get("price") is not None]

    offers = []
    if db_instance and not is_snapshot:
        try:
            from services.pricing import net_cart
            offers = net_cart(db_instance.get_net_cart_offers(pid))
        except Exception:
            offers = []

    das = timing = unit = None
    if db_instance and not is_snapshot:
        try:
            das = das_from_db(db_instance, pid, product.get("current_price"))
            timing = timing_from_db(db_instance, pid)
            pack, unit_name = parse_pack_size(product.get("name"))
            if pack and unit_name:
                up = unit_price(product.get("current_price"), pack, unit_name)
                unit = {"pack": pack, "unit": unit_name, "price": up[0] if up else None}
        except Exception:
            pass

    reviews = []
    review_stats = {"count": 0, "avg": None}
    if db_instance:
        try:
            reviews = db_instance.get_product_reviews(pid, limit=50) or []
            review_stats = db_instance.get_product_review_stats(pid) or review_stats
        except Exception:
            pass

    ctx = template_context(request, {
        "product": product,
        "reviews": reviews,
        "review_stats": review_stats,
        "history": history_desc[:40],
        "stats": stats,
        "chart_json": json.dumps(chart, ensure_ascii=False),
        "chart_all_json": json.dumps(chart_all, ensure_ascii=False),
        "offers": offers,
        "das": das,
        "timing": timing,
        "unit": unit,
        "is_snapshot": is_snapshot,
        "get_guild_name": get_guild_name,
    })
    return templates.TemplateResponse("product_detail.html", ctx)

@app.post("/product/{pid}/review")
async def product_review_add(request: Request, pid: str):
    """Kullanici urune puan ve yorum birakir (login + CSRF zorunlu)."""
    user = request.session.get("user") or {}
    if not user:
        return RedirectResponse("/login", status_code=302)
    form = await request.form()
    rating_raw = str(form.get("rating") or "").strip()
    comment = str(form.get("comment") or "").strip()[:1000]
    try:
        rating = int(rating_raw)
    except ValueError:
        rating = 0
    if rating < 1 or rating > 5:
        return RedirectResponse(f"/product/{pid}?review_error=1", status_code=302)
    if db_instance:
        try:
            db_instance.add_product_review(
                pid,
                str(user.get("id") or user.get("user_id") or ""),
                str(user.get("username") or "Kullanıcı"),
                str(user.get("avatar_url") or ""),
                rating,
                comment,
            )
        except Exception:
            return RedirectResponse(f"/product/{pid}?review_error=1", status_code=302)
    return RedirectResponse(f"/product/{pid}?reviewed=1", status_code=302)


@app.get("/login")
async def login(request: Request):
    if request.session.get("user"):
        return RedirectResponse("/dashboard")
    # CSRF koruması için state parametresi üret ve session'a kaydet
    from web.auth import generate_state
    state = generate_state()
    request.session["oauth_state"] = state
    # Ara sayfa olmadan doğrudan Discord OAuth'a yönlendir
    request.session.save()
    return RedirectResponse(get_login_url(state), status_code=307)

@app.get("/callback")
async def callback(request: Request, code: str = None, state: str = None):
    if not code:
        logger.error("[AUTH] Callback error: No code received")
        return RedirectResponse("/login")
    # CSRF state doğrulaması
    # CSRF state doğrulaması — KAYIT YOKSA DA REDDET.
    # Önceden "saved_state yoksa doğrulamadan devam" vardı; bu, saldırganın
    # kendi OAuth kodunu kurbanın tarayıcısında açtırarak onu kendi
    # hesabına giriş yaptırmasına (login CSRF / hesap karıştırma) yol açıyordu.
    saved_state = request.session.pop("oauth_state", None)
    if not saved_state:
        logger.warning("[AUTH] CSRF state yok — reddedildi "
                       "(login CSRF denemesi olabilir)")
        return RedirectResponse("/login?error=state_missing")
    if not state or state != saved_state:
        logger.warning("[AUTH] CSRF state mismatch — reddedildi")
        return RedirectResponse("/login?error=state_mismatch")
    try:
        logger.info("[AUTH] Callback received (code uzunlugu=%d)", len(code or ""))
        token_data = await get_access_token(code)
        user_info = await get_user_info(token_data['access_token'])
        logger.info(f"[AUTH] User: {user_info.get('username')} ({user_info.get('id')})")
        avatar_ext = "gif" if user_info.get("avatar", "").startswith("a_") else "png"
        user_info["avatar_url"] = f"https://cdn.discordapp.com/avatars/{user_info['id']}/{user_info['avatar']}.{avatar_ext}" if user_info.get("avatar") else "https://cdn.discordapp.com/embed/avatars/0.png"

        # SESSION FIXATION KORUMASI: yetki yukseldigi icin oturum kimligini
        # yenile. Onceden ayni session_id ile devam ediliyordu; kimlik onceceden
        # biliniyorsa giristen sonra da bilinmeye devam ediyordu.
        regenerate = getattr(request.session, "regenerate", None)
        if callable(regenerate):
            regenerate()
        else:                                   # eski middleware (güvenlik amaçlı)
            request.session.clear()

        request.session.update({"user": user_info, "access_token": token_data['access_token']})
        # Kullanıcının sunucularını session'a kaydet (IDOR koruması için)
        try:
            user_guilds = await get_user_guilds(token_data['access_token'])
            request.session["user_guilds"] = user_guilds or []
        except Exception:
            request.session["user_guilds"] = []
        # Kullanıcıyı veritabanına kaydet
        if db_instance:
            db_instance.add_user(user_info['id'], user_info.get('username', ''), user_info.get('avatar_url', ''))
        logger.info("[AUTH] Oturum yenilendi, dashboard'a yönlendiriliyor")
        request.session.save()
        return RedirectResponse("/dashboard", status_code=303)
    except Exception as e:
        logger.error(f"[AUTH] Callback error: {e}")
        return RedirectResponse("/login?error=auth_failed")

@app.get("/mobile/oauth/discord/callback")
async def mobile_oauth_callback(request: Request, code: str = None, error: str = None):
    """Mobil uygulama OAuth kopru sayfasi.
    Discord'dan donen code'u yakalayip trendcord:// deep link ile uygulamaya aktarir."""
    if error or not code:
        html = """<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Trendcord</title></head>
<body style="font-family:sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;background:#141218;color:#e6e0e9;text-align:center">
<div><h2>Giriş iptal edildi</h2><p>Uygulamaya geri dönebilirsiniz.</p></div></body></html>"""
        return HTMLResponse(html)
    import json as _json
    safe_code = "".join(c for c in code if c.isalnum() or c in "-_")[:200]
    payload = _json.dumps({"code": safe_code})
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Trendcord - Giriş</title></head>
<body style="font-family:sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100vh;margin:0;background:#141218;color:#e6e0e9;text-align:center;padding:24px">
<div id="spinner" style="width:42px;height:42px;border:4px solid #ffb68a33;border-top-color:#ffb68a;border-radius:50%;animation:sp 1s linear infinite;margin-bottom:20px"></div>
<h2 style="margin:0 0 8px">Trendcord'a giriş yapılıyor...</h2>
<p style="color:#cac4d0">Uygulama açılmazsa aşağıdaki butona dokunun.</p>
<a id="appbtn" href="" style="display:none;background:#ffb68a;color:#442b00;font-weight:bold;padding:14px 32px;border-radius:999px;text-decoration:none;margin-top:16px">Uygulamaya Dön</a>
<script>
const payload = {payload};
const code = payload.code;
// Desteklenen deep link hedefleri: yeni scheme + mevcut Manus build schemi
const targets = [
  'trendcord://callback?code=' + code,
  'manusrendcordmobile://callback?code=' + code,
  // Android intent fallback: paketi hedefler, scheme dagilimi calismasa bile acar
  'intent://callback?code=' + code + '#Intent;scheme=manusrendcordmobile;package=com.app.trendcordmobile;end'
];
let i = 0;
function tryNext() {{
  if (i < targets.length) {{
    document.getElementById('appbtn').href = targets[i];
    location.href = targets[i++];
    setTimeout(tryNext, 1500);
  }} else {{
    document.getElementById('appbtn').style.display = 'inline-block';
    document.getElementById('spinner').style.display = 'none';
  }}
}}
setTimeout(tryNext, 300);
</script>
<style>@keyframes sp{{to{{transform:rotate(360deg)}}}}</style>
</body></html>"""
    return HTMLResponse(html)


@app.get("/servers")
async def servers_list(request: Request):
    """Botun bulunduğu tüm sunucuların listesi."""
    guilds_data = []
    total_members = 0
    total_products = 0
    active_users_set = set()

    counts_by_guild = db_instance.get_product_counts_by_guild() if db_instance else {}
    if bot_instance:
        for g in bot_instance.guilds:
            product_count = counts_by_guild.get(str(g.id), 0)
            total_products += product_count
            total_members += g.member_count
            icon_url = get_guild_icon_url(g)
            guilds_data.append({
                "id": g.id,
                "name": g.name,
                "member_count": g.member_count,
                "icon_url": icon_url,
                "product_count": product_count
            })
    if db_instance:
        for p in db_instance.get_all_products()[:5000]:
            if p.get('user_id'):
                active_users_set.add(p['user_id'])
    elif db_instance:
        db_guilds = db_instance.get_all_guilds_from_db()
        for g in db_guilds:
            gid = g['guild_id']
            product_count = g.get('product_count', 0)
            user_count = g.get('user_count', 0)
            total_products += product_count
            total_members += user_count
            active_users_set.update([str(user_count)])
            guilds_data.append({
                "id": gid,
                "name": f"Sunucu {gid}",
                "member_count": user_count,
                "icon_url": "",
                "product_count": product_count
            })

    ctx = template_context(request, {
        "servers": guilds_data,
        "total_members": total_members,
        "total_products": total_products,
        "active_users": len(active_users_set)
    })
    return templates.TemplateResponse("servers.html", ctx)


@app.get("/servers/{guild_id}")
async def server_detail(request: Request, guild_id: str):
    """Belirli bir sunucunun detay sayfası."""
    # Herkese açık istatistik sayfası - liste sayfası gibi giriş gerektirmez
    guild = None
    if bot_instance:
        guild = bot_instance.get_guild(int(guild_id))

    products = []
    user_avatars = {}
    if db_instance:
        products = db_instance.get_all_products(guild_id=guild_id)

    # Tüm sunucu üyelerini Discord API'den çek
    members_map = {}
    bot_token = os.getenv('DISCORD_TOKEN', '')
    if bot_token:
        headers = {"Authorization": f"Bot {bot_token}"}
        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                resp = await client.get(
                    f"https://discord.com/api/v10/guilds/{guild_id}/members?limit=1000",
                    headers=headers
                )
                if resp.status_code == 200:
                    guild_members = resp.json()
                    for m in guild_members:
                        if m.get('user', {}).get('bot'):
                            continue
                        uid = m['user']['id']
                        av = m['user'].get('avatar')
                        if av:
                            ext = "gif" if av.startswith("a_") else "png"
                            avatar_url = f"https://cdn.discordapp.com/avatars/{uid}/{av}.{ext}"
                        else:
                            avatar_url = f"https://cdn.discordapp.com/embed/avatars/{(int(uid) >> 22) % 6}.png"
                        members_map[uid] = {
                            "user_id": uid,
                            "username": m['user'].get('username', 'Bilinmeyen'),
                            "avatar_url": avatar_url,
                            "product_count": 0
                        }
                        user_avatars[uid] = avatar_url
                else:
                    logger.warning(f"[GUILD] Members fetch failed for {guild_id}: {resp.status_code}")
            except Exception as e:
                logger.warning(f"[GUILD] Members fetch error for {guild_id}: {e}")

    # Ürün sayılarını üyelerin üzerine ekle
    for p in products:
        uid = p.get('user_id')
        if uid:
            if uid in members_map:
                members_map[uid]["product_count"] += 1
            else:
                # Üyeler arasında yoksa bile ürün sahibini göster
                avatar_url = user_avatars.get(uid, '') or p.get('avatar_url', '')
                if not avatar_url:
                    avatar_url = f"https://cdn.discordapp.com/embed/avatars/{(int(uid) >> 22) % 6}.png"
                members_map[uid] = {
                    "user_id": uid,
                    "username": p.get('username', 'Bilinmeyen'),
                    "avatar_url": avatar_url,
                    "product_count": 1
                }

    icon_url = get_guild_icon_url(guild)

    guild_info = None
    if guild:
        guild_info = {
            "id": guild.id,
            "name": guild.name,
            "member_count": guild.member_count,
            "icon_url": icon_url
        }
    else:
        guild_info = {
            "id": guild_id,
            "name": f"Sunucu {guild_id}",
            "member_count": len(members_map),
            "icon_url": ""
        }

    ctx = template_context(request, {
        "guild": guild_info,
        "products": products,
        "members": list(members_map.values()),
        "unique_users": len(members_map),
        "user_avatars": user_avatars
    })
    return templates.TemplateResponse("server_detail.html", ctx)


@app.get("/users")
async def users_list(request: Request):
    """Tüm kayıtlı kullanıcıların listesi."""
    users_data = []
    total_products = 0
    total_savings = 0

    if db_instance:
        # Veritabanındaki tüm kullanıcıları al
        db_users = db_instance.get_all_users()
        users_map = {}
        for u in db_users:
            uid = u.get('user_id')
            if not uid:
                continue
            users_map[uid] = {
                "user_id": uid,
                "username": u.get('username', 'Bilinmeyen'),
                "avatar_url": u.get('avatar_url', ''),
                "product_count": 0,
                "guilds": set(),
                "savings": 0
            }

        # Ürün sayısını ve tasarrufu hesapla
        all_products = db_instance.get_all_products()
        for p in all_products:
            uid = p.get('user_id')
            if uid:
                if uid not in users_map:
                    # Ürün tablosunda ama users tablosunda olmayan kullanıcılar
                    users_map[uid] = {
                        "user_id": uid,
                        "username": p.get('username', 'Bilinmeyen'),
                        "avatar_url": p.get('avatar_url', ''),
                        "product_count": 0,
                        "guilds": set(),
                        "savings": 0
                    }
                users_map[uid]["product_count"] += 1
                gid = p.get('guild_id')
                if gid:
                    users_map[uid]["guilds"].add(gid)
                if p.get('original_price') and p.get('current_price'):
                    if p['original_price'] > p['current_price']:
                        users_map[uid]["savings"] += p['original_price'] - p['current_price']
                        total_savings += p['original_price'] - p['current_price']
                total_products += 1

        # Discord API'den güncel avatarları çek
        unique_ids = list(users_map.keys())
        if bot_instance and unique_ids:
            bot_token = os.getenv('DISCORD_TOKEN', '')
            headers = {"Authorization": f"Bot {bot_token}"}
            async with httpx.AsyncClient(timeout=5.0) as client:
                for uid_key in unique_ids[:50]:
                    try:
                        resp = await client.get(f"https://discord.com/api/v10/users/{uid_key}", headers=headers)
                        if resp.status_code == 200:
                            udata = resp.json()
                            av = udata.get("avatar")
                            uid_int = int(uid_key)
                            if av:
                                ext = "gif" if av.startswith("a_") else "png"
                                users_map[uid_key]["avatar_url"] = f"https://cdn.discordapp.com/avatars/{uid_int}/{av}.{ext}"
                            else:
                                users_map[uid_key]["avatar_url"] = f"https://cdn.discordapp.com/embed/avatars/{(uid_int >> 22) % 6}.png"
                            users_map[uid_key]["username"] = udata.get("username", users_map[uid_key]["username"])
                    except Exception as e:
                        logger.warning(f"[AVATAR] Fetch failed for {uid_key}: {e}")

        # Set'leri listeye çevir
        for uid in users_map:
            users_map[uid]["guilds"] = list(users_map[uid]["guilds"])
            users_map[uid]["guild_count"] = len(users_map[uid]["guilds"])
        users_data = sorted(users_map.values(), key=lambda x: x["product_count"], reverse=True)

    ctx = template_context(request, {
        "users": users_data,
        "total_users": len(users_data),
        "total_products": total_products,
        "total_savings": total_savings
    })
    return templates.TemplateResponse("users.html", ctx)


@app.get("/users/{user_id}")
async def user_detail(request: Request, user_id: str):
    """Kullanıcı detay sayfası."""
    # Herkese açık istatistik sayfası - liste sayfası gibi giriş gerektirmez
    products = []
    if db_instance:
        products = db_instance.get_all_products(user_id=user_id)

    user_data = {"username": "Bilinmeyen Kullanıcı", "avatar_url": ""}
    if bot_instance:
        bot_token = os.getenv('DISCORD_TOKEN', '')
        headers = {"Authorization": f"Bot {bot_token}"}
        async with httpx.AsyncClient(timeout=5.0) as client:
            try:
                resp = await client.get(
                    f"https://discord.com/api/v10/users/{user_id}",
                    headers=headers
                )
                if resp.status_code == 200:
                    udata = resp.json()
                    av = udata.get("avatar")
                    uid_int = int(user_id)
                    if av:
                        ext = "gif" if av.startswith("a_") else "png"
                        avatar_url = f"https://cdn.discordapp.com/avatars/{uid_int}/{av}.{ext}"
                    else:
                        avatar_url = f"https://cdn.discordapp.com/embed/avatars/{(uid_int >> 22) % 6}.png"
                    user_data = {
                        "username": udata.get("username", "Bilinmeyen Kullanıcı"),
                        "avatar_url": avatar_url
                    }
                else:
                    logger.warning(f"[USER] HTTP fetch failed for {user_id}: {resp.status_code}")
            except Exception as e:
                logger.warning(f"[USER] HTTP fetch error for {user_id}: {e}")

    if user_data["username"] == "Bilinmeyen Kullanıcı" and db_instance:
        db_user = db_instance.get_user(user_id)
        if db_user:
            user_data["username"] = db_user.get('username', 'Bilinmeyen Kullanıcı')
            user_data["avatar_url"] = db_user.get('avatar_url', '')

    if user_data["username"] == "Bilinmeyen Kullanıcı" and products:
        if products[0].get('username'):
            user_data["username"] = products[0]['username']
        if products[0].get('avatar_url'):
            user_data["avatar_url"] = products[0]['avatar_url']

    guilds = []
    seen_guilds = set()
    for p in products:
        gid = p.get('guild_id')
        if gid and gid not in seen_guilds:
            seen_guilds.add(gid)
            g = None
            if bot_instance:
                g = bot_instance.get_guild(int(gid))
            if g:
                icon_url = get_guild_icon_url(g)
                guilds.append({"id": g.id, "name": g.name, "icon_url": icon_url})

    total_savings = 0
    for p in products:
        if p.get('original_price') and p.get('current_price'):
            if p['original_price'] > p['current_price']:
                total_savings += p['original_price'] - p['current_price']

    def get_guild_name_local(gid):
        if not bot_instance: return str(gid)
        try:
            g = bot_instance.get_guild(int(gid))
            return g.name if g else str(gid)
        except:
            return str(gid)

    ctx = template_context(request, {
        "user_data": user_data,
        "products": products,
        "guilds": guilds,
        "total_savings": total_savings,
        "get_guild_name": get_guild_name_local
    })
    return templates.TemplateResponse("user_detail.html", ctx)


# ============================================================
# ADMIN PANELI ROUTES (Sadece Bot Owner)
# ============================================================

def is_owner(request: Request):
    """Bot owner kontrolü."""
    user = request.session.get("user")
    if not user or str(user['id']) != OWNER_ID:
        return False
    return True

async def owner_redirect(request: Request):
    """Owner değilse dashboard'a yönlendir."""
    if not is_owner(request):
        return RedirectResponse("/dashboard")
    return None

def is_authenticated(request: Request):
    """Kullanıcı giriş yapmış mı kontrol et."""
    return request.session.get("user") is not None

def is_user_authorized(request: Request, user_id: str):
    """IDOR koruması: Kullanıcı kendi verisine mi erişiyor, yoksa owner mı?"""
    if is_owner(request):
        return True
    user = request.session.get("user")
    if user and str(user.get("id", "")) == str(user_id):
        return True
    return False

def is_guild_authorized(request: Request, guild_id: str):
    """IDOR koruması: Kullanıcı bu sunucunun üyesi mi, yoksa owner mı?"""
    if is_owner(request):
        return True
    user_guilds = request.session.get("user_guilds", [])
    for g in user_guilds:
        if str(g.get("id", "")) == str(guild_id):
            return True
    return False

@app.get("/admin")
async def admin_dashboard(request: Request):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    sys_stats = db_instance.get_system_stats() if db_instance else {}
    guilds_data = []
    total_members = 0
    if bot_instance:
        for g in bot_instance.guilds:
            guilds_data.append({"id": g.id, "name": g.name, "member_count": g.member_count, "icon_url": get_guild_icon_url(g)})
            total_members += g.member_count
    
    recent_activity = db_instance.get_recent_activity(10) if db_instance else []
    
    ctx = template_context(request, {
        "is_owner": True, "active_page": "dashboard",
        "sys_stats": sys_stats, "guilds": guilds_data,
        "total_members": total_members, "recent_activity": recent_activity
    })
    return templates.TemplateResponse("admin.html", ctx)

@app.get("/admin/servers")
async def admin_servers(request: Request):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    guilds_data = []
    db_guilds = db_instance.get_all_guilds_from_db() if db_instance else {}
    db_guild_map = {g['guild_id']: g for g in db_guilds}
    
    if bot_instance:
        for g in bot_instance.guilds:
            db_info = db_guild_map.get(str(g.id), {})
            guilds_data.append({
                "id": g.id, "name": g.name, "member_count": g.member_count,
                "icon_url": get_guild_icon_url(g),
                "product_count": db_info.get('product_count', 0),
                "user_count": db_info.get('user_count', 0),
                "last_activity": db_info.get('last_activity', ''),
                "role_count": len(g.roles),
                "channel_count": len(g.text_channels) + len(g.voice_channels)
            })
    
    ctx = template_context(request, {
        "is_owner": True, "active_page": "servers",
        "servers": guilds_data,
        "total_members": sum(s['member_count'] for s in guilds_data),
        "total_products": sum(s['product_count'] for s in guilds_data)
    })
    return templates.TemplateResponse("admin_servers.html", ctx)

@app.get("/admin/servers/{guild_id}")
async def admin_server_detail(request: Request, guild_id: str):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    guild = bot_instance.get_guild(int(guild_id)) if bot_instance else None
    if not guild:
        return RedirectResponse("/admin/servers")
    
    members = []
    roles = [{"id": r.id, "name": r.name, "color_hex": f"{r.color.value:06x}" if r.color.value else "8b7264", "position": r.position, "member_count": len(r.members)} 
             for r in guild.roles if r.name != "@everyone"]
    channels = [{"id": c.id, "name": c.name, "type": str(c.type), "position": c.position}
                for c in guild.channels]

    products = db_instance.get_guild_products_detail(guild_id) if db_instance else []

    # POST /invite basarili oldugunda `?invite=<url>` ile yonlendirir.
    # Yalnizca beklenen Discord davet bicimini kabul et; boylece reflekte
    # edilen herhangi bir deger ekrana basilmaz.
    invite_link = ""
    raw_invite = request.query_params.get("invite", "")
    if raw_invite.startswith("https://discord.gg/") and re.fullmatch(
        r"https://discord\.gg/[A-Za-z0-9_-]{2,64}", raw_invite
    ):
        invite_link = raw_invite

    ctx = template_context(request, {
        "is_owner": True, "active_page": "servers",
        "invite_link": invite_link,
        "guild": {"id": guild.id, "name": guild.name, "member_count": guild.member_count,
                  "icon_url": get_guild_icon_url(guild), "owner_id": guild.owner_id},
        "members": members, "roles": roles, "channels": channels,
        "products": products,
        "get_guild_name": get_guild_name
    })
    return templates.TemplateResponse("admin_server_detail.html", ctx)


@app.post("/admin/servers/{guild_id}/invite")
async def admin_server_invite(request: Request, guild_id: str):
    """Discord daveti olusturur. Durum degistirdigi icin yalnizca POST.

    Sayfa goruntulemesi (GET) artik yan etki uretmez; bot her sayfa yenilemede
    gereksiz yere Discord API'sine istek atmaz.
    """
    redirect = await owner_redirect(request)
    if redirect: return redirect

    guild = bot_instance.get_guild(int(guild_id)) if bot_instance else None
    if not guild:
        return RedirectResponse("/admin/servers")

    bot_token = os.getenv("DISCORD_TOKEN", "")
    headers_a = {"Authorization": f"Bot {bot_token}"}
    invite_link = ""
    try:
        system_ch = guild.system_channel or next(
            (c for c in guild.text_channels if c.permissions_for(guild.me).create_instant_invite), None
        )
        if system_ch:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    f"https://discord.com/api/v10/channels/{system_ch.id}/invites",
                    headers=headers_a,
                    json={"max_age": 86400, "max_uses": 0, "reason": "Admin panel invite"},
                )
                if resp.status_code == 200:
                    code = resp.json().get("code", "")
                    if code:
                        invite_link = f"https://discord.gg/{code}"
    except Exception:
        logger.exception("Davet olusturulamadi (guild %s)", guild_id)

    return RedirectResponse(
        f"/admin/servers/{guild_id}" + (f"?invite={quote(invite_link)}" if invite_link else "?invite=error"),
        status_code=303,
    )

@app.get("/admin/users")
async def admin_users(request: Request):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    users_data = []
    if db_instance:
        db_users = db_instance.get_all_users()
        all_products = db_instance.get_all_products()
        user_product_map = {}
        for p in all_products:
            uid = p.get('user_id')
            if uid:
                if uid not in user_product_map:
                    user_product_map[uid] = {"count": 0, "guilds": set(), "savings": 0}
                user_product_map[uid]["count"] += 1
                if p.get('guild_id'):
                    user_product_map[uid]["guilds"].add(p['guild_id'])
                if p.get('original_price') and p.get('current_price') and p['original_price'] > p['current_price']:
                    user_product_map[uid]["savings"] += p['original_price'] - p['current_price']
        
        for u in db_users:
            uid = u.get('user_id', '')
            pdata = user_product_map.get(uid, {"count": 0, "guilds": set(), "savings": 0})
            users_data.append({
                "user_id": uid,
                "username": u.get('username', 'Bilinmeyen'),
                "avatar_url": u.get('avatar_url', ''),
                "last_login": u.get('last_login', ''),
                "product_count": pdata["count"],
                "guild_count": len(pdata["guilds"]),
                "savings": pdata["savings"]
            })
    
    ctx = template_context(request, {
        "is_owner": True, "active_page": "users",
        "admin_users": users_data
    })
    return templates.TemplateResponse("admin_users.html", ctx)

@app.get("/admin/products")
async def admin_products(request: Request):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    products = db_instance.get_all_products_admin() if db_instance else []
    
    ctx = template_context(request, {
        "is_owner": True, "active_page": "products",
        "products": products, "get_guild_name": get_guild_name
    })
    return templates.TemplateResponse("admin_products.html", ctx)

@app.get("/admin/products/{product_id}")
async def admin_product_detail(request: Request, product_id: str):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    products = db_instance.get_all_products() if db_instance else []
    product = None
    for p in products:
        if p.get('product_id') == product_id:
            product = p
            break
    
    if not product:
        return RedirectResponse("/admin/products")
    
    price_history = db_instance.get_product_price_history(product_id, 30) if db_instance else []
    
    ctx = template_context(request, {
        "is_owner": True, "active_page": "products",
        "product": product, "price_history": price_history,
        "get_guild_name": get_guild_name
    })
    return templates.TemplateResponse("admin_product_detail.html", ctx)

@app.get("/admin/logs")
async def admin_logs(request: Request):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    recent_activity = db_instance.get_recent_activity(50) if db_instance else []
    
    ctx = template_context(request, {
        "is_owner": True, "active_page": "logs",
        "activities": recent_activity, "get_guild_name": get_guild_name
    })
    return templates.TemplateResponse("admin_logs.html", ctx)

@app.get("/admin/backup")
async def admin_backup(request: Request):
    redirect = await owner_redirect(request)
    if redirect:
        return redirect
    import os, shutil
    from fastapi.responses import FileResponse
    db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "trendyol_tracker.sqlite")
    backup_path = os.path.join(os.path.dirname(db_path), "backup_download.sqlite")
    # simple copy (WAL checkpoint best-effort)
    try:
        if db_instance:
            db_instance.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    except Exception:
        pass
    shutil.copy2(db_path, backup_path)
    return FileResponse(backup_path, filename="trendcord_backup.sqlite")


@app.post("/admin/cleanup")
async def admin_cleanup(request: Request):
    redirect = await owner_redirect(request)
    if redirect:
        return redirect
    if db_instance:
        stale = db_instance.get_stale_products(minutes=45, limit=1000)
        db_instance.mark_products_stale([p["product_id"] for p in stale])
    return RedirectResponse("/admin/products", status_code=303)


@app.get("/admin/system")
async def admin_system(request: Request):
    redirect = await owner_redirect(request)
    if redirect: return redirect
    
    user = request.session.get("user")
    sys_stats = db_instance.get_system_stats() if db_instance else {}
    
    bot_status = "online"
    bot_latency = 0
    bot_uptime = 0
    if bot_instance:
        bot_latency = round(bot_instance.latency * 1000)
        if bot_instance.is_ready():
            import time
            bot_uptime = int(time.time() - bot_instance.start_time) if hasattr(bot_instance, 'start_time') else 0
    
    ctx = template_context(request, {
        "is_owner": True, "active_page": "system",
        "sys_stats": sys_stats, "bot_status": bot_status,
        "bot_latency": bot_latency, "bot_uptime": bot_uptime
    })
    return templates.TemplateResponse("admin_system.html", ctx)


# ===== FİYAT ALARMLARI =====
@app.get("/favorites", response_class=HTMLResponse)
async def favorites_page(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")
    user_id = user.get("id", "")
    favs = db_instance.get_favorites(user_id) if db_instance else []
    ctx = template_context(request, {"favorites": favs, "noindex": True})
    return templates.TemplateResponse("favorites.html", ctx)


@app.post("/favorite/add")
async def add_favorite(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")
    form = await request.form()
    product_id = form.get("product_id", "")
    user_id = user.get("id", "")
    if db_instance and product_id:
        db_instance.add_favorite(user_id, product_id)
    return RedirectResponse("/favorites", status_code=303)


@app.post("/favorite/delete/{product_id}")
async def delete_favorite(request: Request, product_id: str):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")
    user_id = user.get("id", "")
    if db_instance:
        db_instance.remove_favorite(user_id, product_id)
    return RedirectResponse("/favorites", status_code=303)


@app.get("/komutlar", response_class=HTMLResponse)
async def komutlar_page(request: Request):
    cmds = []
    if bot_instance:
        cmds = sorted(
            ({"name": c.name, "description": command_descriptions.get(c.name, (getattr(c, "description", None) or getattr(c, "help", None) or "").strip())} for c in bot_instance.commands),
            key=lambda x: x["name"],
        )
    ctx = template_context(request, {"commands": cmds, "noindex": True})
    return templates.TemplateResponse("komutlar.html", ctx)


@app.get("/alerts")
async def alerts_page(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")

    user_id = user.get("id", "")
    alerts_data = []
    if db_instance:
        alerts_data = db_instance.get_user_alerts(user_id)

    ctx = template_context(request, {"alerts": alerts_data, "noindex": True})
    return templates.TemplateResponse("alerts.html", ctx)


@app.post("/alert/add")
async def add_alert(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")

    form = await request.form()
    product_id = form.get("product_id", "")
    target_price = form.get("target_price", "0")
    direction = form.get("direction", "below")

    try:
        target_price = float(target_price)
    except:
        target_price = 0

    user_id = user.get("id", "")
    guild_id = form.get("guild_id", "0")
    channel_id = form.get("channel_id", "0")

    if db_instance:
        db_instance.add_alert(product_id, user_id, guild_id, channel_id, target_price, direction)

    return RedirectResponse("/alerts", status_code=303)


@app.post("/alert/delete/{alert_id}")
async def delete_alert(request: Request, alert_id: int):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")

    user_id = user.get("id", "")
    if db_instance:
        db_instance.delete_alert(alert_id, user_id)

    return RedirectResponse("/alerts", status_code=303)


# ===== ÜRÜN KARŞILAŞTIRMA =====
@app.get("/compare")
async def compare_page(request: Request):
    guild_id = request.query_params.get("guild_id", "")
    products = []
    guild_name = ""

    if guild_id and db_instance:
        products = db_instance.get_guild_compare(guild_id)
        if bot_instance:
            g = bot_instance.get_guild(int(guild_id))
            if g:
                guild_name = g.name

    guilds = []
    if bot_instance:
        for g in bot_instance.guilds:
            guilds.append({"id": g.id, "name": g.name})

    ctx = template_context(request, {
        "products": products,
        "guilds": guilds,
        "selected_guild": guild_id,
        "guild_name": guild_name
    })
    return templates.TemplateResponse("compare.html", ctx)


# ===== BİLDİRİM TERCİHLERİ =====
@app.get("/notifications")
async def notifications_page(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")

    user_id = user.get("id", "")
    guilds = []
    preferences = {}

    if bot_instance:
        for g in bot_instance.guilds:
            guilds.append({"id": g.id, "name": g.name})
            if db_instance:
                prefs = db_instance.get_user_preferences(user_id, str(g.id))
                if prefs:
                    preferences[str(g.id)] = prefs

    ctx = template_context(request, {
        "guilds": guilds,
        "preferences": preferences,
        "noindex": True
    })
    return templates.TemplateResponse("notifications.html", ctx)


@app.post("/notifications/save")
async def save_notifications(request: Request):
    user = request.session.get("user")
    if not user:
        return RedirectResponse("/login")

    form = await request.form()
    user_id = user.get("id", "")
    guild_id = form.get("guild_id", "")
    channel_id = form.get("channel_id", "")
    on_drop = 1 if form.get("notify_on_drop") else 0
    on_rise = 1 if form.get("notify_on_rise") else 0
    threshold = 5.0
    try:
        threshold = float(form.get("notify_threshold", "5.0"))
    except:
        pass

    if db_instance and guild_id:
        db_instance.set_user_preferences(user_id, guild_id,
            channel_id=channel_id, on_drop=on_drop, on_rise=on_rise, threshold=threshold)

    return RedirectResponse("/notifications", status_code=303)


# ===== SUNUCU İSTATİSTİKLERİ =====
@app.get("/servers/{guild_id}/stats")
async def guild_stats_page(request: Request, guild_id: str):
    if not is_authenticated(request):
        return RedirectResponse("/login")
    if not is_guild_authorized(request, guild_id):
        return RedirectResponse("/dashboard")
    
    guild = None
    if bot_instance:
        guild = bot_instance.get_guild(int(guild_id))

    if not guild:
        return RedirectResponse("/servers")

    stats = {}
    if db_instance:
        stats = db_instance.get_guild_stats(guild_id)

    products = stats.get('top_products', [])
    icon_url = get_guild_icon_url(guild)

    ctx = template_context(request, {
        "guild": {"id": guild.id, "name": guild.name, "member_count": guild.member_count, "icon_url": icon_url},
        "stats": stats,
        "products": products,
        "noindex": True
    })
    return templates.TemplateResponse("guild_stats.html", ctx)


@app.post("/logout")
async def logout(request: Request):
    """Oturumu kapatir. Durum degistirdigi icin yalnizca POST (CSRF korumali).

    Once GET idi; link onizleme / tarayici guvenlik tarayicilari oturumu
    kullanici istemeden kapatabiliyordu.
    """
    request.session.clear()
    ctx = template_context(request, {"noindex": True})
    return templates.TemplateResponse("logout.html", ctx)


# --- RFC 9110: GET'i destekleyen her kaynak HEAD'i de desteklemelidir ---
#
# FastAPI'nin APIRoute'u rotalara otomatik HEAD eklemez; bu yuzden HEAD
# istekleri 405 aliyordu (canli yanitta `allow: GET` ile dogrulandi).
# Boylece uptime monitörleri, Cloudflare on-katman onizlemeleri ve bazi
# crawler'lar sayfalari okuyamadan hata aliyor.
def _enable_head_on_get_routes(application) -> int:
    changed = 0
    for route in application.routes:
        methods = getattr(route, "methods", None)
        if methods and "GET" in methods and "HEAD" not in methods:
            route.methods = set(methods) | {"HEAD"}
            changed += 1
    return changed


app.state.head_routes_enabled = _enable_head_on_get_routes(app)
