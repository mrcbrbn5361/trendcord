"""Akakçe mağaza dizini senkronizasyonu ve mağaza kayıtları.

Bu modül Akakçe'nin herkese açık satıcı dizininden mağaza listesini çeker
ve Trendcord DB'sine idempotent olarak yazar. 1078 mağazaya tek tek özel
scraper yazmak yerine: dizin senkronu + GenericAdapter/fallback yaklaşımı.
"""
from __future__ import annotations

import json
import logging
import re
import time
from urllib.parse import urljoin

import httpx

logger = logging.getLogger("trendcord.store_directory")

AKAKCE_SELLERS_URL = "https://www.akakce.com/tum-saticilar/"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _slug_from_href(href: str) -> str:
    m = re.search(r"/magaza/([^/?#]+)\.html", href or "")
    if m:
        return m.group(1).strip().lower()
    # fallback: last path segment
    part = (href or "").rstrip("/").split("/")[-1]
    return re.sub(r"[^a-z0-9_-]+", "-", part.lower()).strip("-")


def parse_akakce_sellers(html: str) -> list[dict]:
    """Akakçe tüm satıcılar sayfasından mağaza kayıtlarını çıkarır."""
    html = html or ""
    stores = []
    seen = set()
    # Akakçe mağaza linkleri: /magaza/<slug>.html
    for m in re.finditer(r'<a[^>]+href="([^"]*/magaza/[^"]+\.html)"[^>]*>(.*?)</a>', html, re.I | re.S):
        href = m.group(1).strip()
        name = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        name = re.sub(r"\s+", " ", name)
        if not name:
            continue
        full_url = urljoin("https://www.akakce.com", href)
        slug = _slug_from_href(full_url)
        key = ("akakce", slug)
        if not slug or key in seen:
            continue
        seen.add(key)
        stores.append({
            "store_name": name[:200],
            "store_slug": slug[:200],
            "source_url": full_url,
            "metadata": {"source": "akakce_tum_saticilar"},
        })
    return stores


def fetch_akakce_sellers(timeout: float = 25.0) -> list[dict]:
    r = httpx.get(AKAKCE_SELLERS_URL, timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    r.raise_for_status()
    return parse_akakce_sellers(r.text)


def sync_akakce_sellers(db) -> dict:
    """Akakçe satıcı dizinini çekip DB'ye yazar."""
    stores = fetch_akakce_sellers()
    saved = 0
    if db and hasattr(db, "upsert_marketplace_stores"):
        saved = db.upsert_marketplace_stores(stores, source="akakce")
    total = db.count_marketplace_stores(source="akakce") if db and hasattr(db, "count_marketplace_stores") else 0
    return {
        "source": "akakce",
        "fetched": len(stores),
        "saved": int(saved or 0),
        "total_active": int(total or 0),
        "source_url": AKAKCE_SELLERS_URL,
    }


def resolve_store_website(akakce_store_url: str, timeout: float = 20.0) -> str | None:
    """Akakçe mağaza sayfasından mağazanın gerçek web sitesini bulmaya çalışır.

    Best-effort: mağaza sayfasındaki dış linkleri tarar. Her mağaza için ayrı
    istek gerekir; toplu kullanımda rate-limit uygulanmalıdır.
    """
    try:
        r = httpx.get(akakce_store_url, timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
        if r.status_code != 200:
            return None
        html = r.text
        # Dış site linkleri - akakce/cdn/google/analytics dışındaki http(s) linkler
        candidates = []
        for m in re.finditer(r'href="(https?://[^"]+)"', html, re.I):
            url = m.group(1).strip()
            low = url.lower()
            if any(x in low for x in ["akakce.com", "akakcecdn", "google.", "facebook.", "twitter.", "instagram.", "youtube.", "gstatic.", "doubleclick", "googletagmanager"]):
                continue
            candidates.append(url)
        # En kısa/temiz domaini tercih et
        if candidates:
            candidates.sort(key=lambda u: (len(u), u))
            return candidates[0][:1000]
    except Exception as e:
        logger.debug("resolve_store_website failed for %s: %s", akakce_store_url, e)
    return None


def enrich_store_websites(db, source: str = "akakce", limit: int = 50, delay: float = 1.5) -> dict:
    """Dizin kayıtlarının website_url alanını best-effort doldurur.

    Varsayılan olarak düşük limit ve gecikme ile çalışır; hedef siteleri yormamak için.
    """
    if not db or not hasattr(db, "list_marketplace_stores"):
        return {"resolved": 0, "checked": 0}
    stores = db.list_marketplace_stores(source=source, limit=limit, offset=0, active_only=True)
    checked = resolved = 0
    for s in stores:
        if s.get("website_url"):
            continue
        src = s.get("source_url")
        if not src:
            continue
        checked += 1
        website = resolve_store_website(src)
        if website:
            try:
                db.cursor.execute(
                    "UPDATE marketplace_stores SET website_url=?, last_seen_at=CURRENT_TIMESTAMP WHERE id=?",
                    (website, s["id"]),
                )
                db.conn.commit()
                resolved += 1
            except Exception:
                pass
        if delay > 0:
            time.sleep(delay)
    return {"checked": checked, "resolved": resolved, "limit": limit, "delay": delay}