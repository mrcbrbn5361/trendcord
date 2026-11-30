import sqlite3
import json
import os
import threading
from datetime import datetime, timezone
import re
import logging

logger = logging.getLogger(__name__)


class _LockedDatabaseMeta(type):
    """Tum Database metotlarini tek RLock altinda calistirir.

    Web (uvicorn thread pool) ve Discord bot ayni sqlite baglantisini paylasiyor.
    Kilitsiz erisim "Recursive use of cursors not allowed" hatasi ve SEGV
    uretiyordu. RLock yeniden girilebilir oldugu icin ic ice metot cagrilari
    guvenli.
    """
    def __new__(mcls, name, bases, ns):
        for key, value in list(ns.items()):
            if key.startswith('__') or not callable(value):
                continue
            def _wrap(fn):
                def _locked(self, *args, **kwargs):
                    lock = getattr(self, '_lock', None)
                    if lock is None:
                        return fn(self, *args, **kwargs)
                    with lock:
                        return fn(self, *args, **kwargs)
                _locked.__name__ = getattr(fn, '__name__', key)
                _locked.__doc__ = getattr(fn, '__doc__', None)
                return _locked
            ns[key] = _wrap(value)
        return super().__new__(mcls, name, bases, ns)


class Database(metaclass=_LockedDatabaseMeta):
    def __init__(self, db_name=None):
        if db_name is None:
            db_name = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "trendyol_tracker.sqlite")
        os.makedirs(os.path.dirname(db_name), exist_ok=True)

        # Thread-safe access: web (uvicorn threads) + bot share one connection.
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(db_name, check_same_thread=False, timeout=30.0)
        # WAL modu: Eşzamanlı okuma/yazma (Web + Bot) için kritik
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA busy_timeout=30000;")
        self.conn.execute("PRAGMA synchronous=NORMAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self.cursor = self.conn.cursor()
        with self._lock:
            self._create_tables()


    def add_favorite(self, user_id, product_id):
        try:
            self.cursor.execute("INSERT OR IGNORE INTO favorites (user_id, product_id) VALUES (?, ?)", (str(user_id), str(product_id)))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] add_favorite: {e}")
            return False

    def remove_favorite(self, user_id, product_id):
        try:
            self.cursor.execute("DELETE FROM favorites WHERE user_id = ? AND product_id = ?", (str(user_id), str(product_id)))
            self.conn.commit()
            return self.cursor.rowcount > 0
        except Exception as e:
            logger.error(f"[DB ERROR] remove_favorite: {e}")
            return False

    def get_favorites(self, user_id):
        try:
            self.cursor.execute(
                "SELECT f.product_id, p.name, p.current_price, p.image_url, p.url FROM favorites f LEFT JOIN products p ON p.product_id = f.product_id WHERE f.user_id = ? ORDER BY f.created_at DESC",
                (str(user_id),))
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_favorites: {e}")
            return []

    def is_favorite(self, user_id, product_id):
        try:
            self.cursor.execute("SELECT 1 FROM favorites WHERE user_id = ? AND product_id = ?", (str(user_id), str(product_id)))
            return self.cursor.fetchone() is not None
        except Exception as e:
            logger.error(f"[DB ERROR] is_favorite: {e}")
            return False


    def save_search_snapshot(self, query, results):
        """MCP canli arama sonuclarini trend analizi icin saklar."""
        try:
            now = datetime.now(timezone.utc).isoformat()
            for r in (results or []):
                pid = str(r.get("product_id") or "")
                if not pid:
                    continue
                self.cursor.execute(
                    "INSERT INTO search_snapshots (query, product_id, name, price, image_url, url, created_at) VALUES (?,?,?,?,?,?,?)",
                    (str(query)[:120], pid, str(r.get("name") or "")[:200],
                     self._safe_float(r.get("current_price")),
                     str(r.get("image_url") or "")[:500], str(r.get("url") or "")[:500], now),
                )
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_search_snapshot: {e}")
            return False

    def get_snapshot_product(self, product_id):
        """Canli arama sonucu (search_snapshots) icin urun gorunumu."""
        try:
            self.cursor.execute(
                """SELECT product_id, name, price AS current_price, image_url, url,
                          MAX(created_at) AS last_seen
                   FROM search_snapshots WHERE product_id=?
                   GROUP BY product_id ORDER BY created_at DESC LIMIT 1""",
                (str(product_id),))
            r = self.cursor.fetchone()
            if not r:
                return None
            cols = [d[0] for d in self.cursor.description]
            d = dict(zip(cols, r))
            d["original_price"] = None
            d["basket_price"] = None
            d["campaign_name"] = ""
            d["last_checked"] = d.get("last_seen")
            return d
        except Exception as e:
            logger.error(f"[DB ERROR] get_snapshot_product: {e}")
            return None

    def get_snapshot_price_history(self, product_id, limit=300):
        """Gercek arama gozlemlerinden fiyat gecmisi."""
        try:
            self.cursor.execute(
                """SELECT created_at AS timestamp, price
                   FROM search_snapshots WHERE product_id=? AND price > 0
                   ORDER BY created_at ASC LIMIT ?""",
                (str(product_id), int(limit)))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_snapshot_price_history: {e}")
            return []

    def save_snapshot_product(self, product_id, query, name, price, image_url, url):
        """Bir canli arama sonucunu trend icin kaydet (urun/basina gunde bir)."""
        try:
            today = datetime.now(timezone.utc).date().isoformat()
            self.cursor.execute(
                "SELECT created_at FROM search_snapshots WHERE product_id=? ORDER BY created_at DESC LIMIT 1",
                (str(product_id),))
            row = self.cursor.fetchone()
            if row and str(row[0])[:10] == today:
                return True
            now = datetime.now(timezone.utc).isoformat()
            self.cursor.execute(
                "INSERT INTO search_snapshots (query, product_id, name, price, image_url, url, created_at) VALUES (?,?,?,?,?,?,?)",
                (str(query)[:120], str(product_id), str(name or "")[:200],
                 self._safe_float(price), str(image_url or "")[:500],
                 str(url or "")[:500], now))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_snapshot_product: {e}")
            return False

    def get_trending_products(self, limit=20):
        try:
            self.cursor.execute(
                """SELECT product_id, MAX(name) AS name, COUNT(*) AS searches,
                          MIN(price) AS min_price, MAX(price) AS max_price,
                          MAX(created_at) AS last_seen,
                          MAX(image_url) AS image_url, MAX(url) AS url
                   FROM search_snapshots
                   GROUP BY product_id ORDER BY searches DESC, last_seen DESC LIMIT ?""",
                (max(1, min(int(limit), 100)),),
            )
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_trending_products: {e}")
            return []

    def get_price_drops(self, limit=20):
        try:
            self.cursor.execute(
                """SELECT product_id, MAX(name) AS name, MIN(price) AS min_price,
                          MAX(price) AS max_price, MAX(created_at) AS last_seen
                   FROM search_snapshots WHERE price IS NOT NULL AND price > 0
                   GROUP BY product_id HAVING max_price > min_price
                   ORDER BY (max_price - min_price) / max_price DESC LIMIT ?""",
                (max(1, min(int(limit), 100)),),
            )
            cols = [d[0] for d in self.cursor.description]
            out = []
            for r in self.cursor.fetchall():
                d = dict(zip(cols, r))
                d["drop_pct"] = round((d["max_price"] - d["min_price"]) / d["max_price"] * 100, 1)
                out.append(d)
            return out
        except Exception as e:
            logger.error(f"[DB ERROR] get_price_drops: {e}")
            return []

    def get_market_stats(self):
        try:
            self.cursor.execute("SELECT COUNT(*), COUNT(DISTINCT product_id), COUNT(DISTINCT query) FROM search_snapshots")
            row = self.cursor.fetchone() or (0, 0, 0)
            self.cursor.execute("SELECT AVG(price), MIN(price), MAX(price) FROM search_snapshots WHERE price > 0")
            p = self.cursor.fetchone() or (0, 0, 0)
            return {
                "snapshots": int(row[0] or 0), "products": int(row[1] or 0),
                "queries": int(row[2] or 0),
                "avg_price": round(float(p[0] or 0), 2),
                "min_price": round(float(p[1] or 0), 2),
                "max_price": round(float(p[2] or 0), 2),
            }
        except Exception as e:
            logger.error(f"[DB ERROR] get_market_stats: {e}")
            return {}


    # ---- Marketplace store directory ----
    def upsert_marketplace_stores(self, stores, source="akakce"):
        """Akakce vb. dizinlerden gelen satici listesini idempotent kaydeder."""
        import json
        now = datetime.now(timezone.utc).isoformat()
        saved = 0
        try:
            for s in (stores or []):
                name = str(s.get("store_name") or s.get("name") or "").strip()
                slug = str(s.get("store_slug") or s.get("slug") or "").strip()
                if not name or not slug:
                    continue
                self.cursor.execute(
                    """INSERT INTO marketplace_stores
                       (source, store_name, store_slug, source_url, website_url, logo_url, is_active, metadata_json, first_seen_at, last_seen_at)
                       VALUES (?,?,?,?,?,?,1,?,?,?)
                       ON CONFLICT(source, store_slug) DO UPDATE SET
                         store_name=excluded.store_name,
                         source_url=COALESCE(excluded.source_url, marketplace_stores.source_url),
                         website_url=COALESCE(excluded.website_url, marketplace_stores.website_url),
                         logo_url=COALESCE(excluded.logo_url, marketplace_stores.logo_url),
                         is_active=1,
                         metadata_json=excluded.metadata_json,
                         last_seen_at=excluded.last_seen_at""",
                    (
                        str(source)[:40], name[:200], slug[:200],
                        str(s.get("source_url") or s.get("href") or "")[:1000] or None,
                        str(s.get("website_url") or "")[:1000] or None,
                        str(s.get("logo_url") or "")[:1000] or None,
                        json.dumps(s.get("metadata") or {}, ensure_ascii=False)[:4000],
                        now, now,
                    ),
                )
                saved += 1
            self.conn.commit()
            return saved
        except Exception as e:
            logger.error(f"[DB ERROR] upsert_marketplace_stores: {e}")
            try:
                self.conn.rollback()
            except Exception:
                pass
            return 0

    def list_marketplace_stores(self, source="akakce", limit=2000, offset=0, active_only=True):
        try:
            q = "SELECT id, source, store_name, store_slug, source_url, website_url, is_active, last_seen_at FROM marketplace_stores WHERE source=?"
            params = [str(source)]
            if active_only:
                q += " AND is_active=1"
            q += " ORDER BY store_name COLLATE NOCASE LIMIT ? OFFSET ?"
            params.extend([max(1, min(int(limit), 5000)), max(0, int(offset))])
            self.cursor.execute(q, tuple(params))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] list_marketplace_stores: {e}")
            return []

    def count_marketplace_stores(self, source="akakce", active_only=True):
        try:
            q = "SELECT COUNT(*) FROM marketplace_stores WHERE source=?"
            params = [str(source)]
            if active_only:
                q += " AND is_active=1"
            self.cursor.execute(q, tuple(params))
            row = self.cursor.fetchone()
            return int(row[0] or 0)
        except Exception as e:
            logger.error(f"[DB ERROR] count_marketplace_stores: {e}")
            return 0

    def get_marketplace_store_stats(self, source="akakce"):
        try:
            self.cursor.execute(
                "SELECT COUNT(*), SUM(CASE WHEN is_active=1 THEN 1 ELSE 0 END), MAX(last_seen_at) FROM marketplace_stores WHERE source=?",
                (str(source),),
            )
            row = self.cursor.fetchone() or (0, 0, None)
            return {
                "source": str(source),
                "total": int(row[0] or 0),
                "active": int(row[1] or 0),
                "last_seen_at": row[2],
            }
        except Exception as e:
            logger.error(f"[DB ERROR] get_marketplace_store_stats: {e}")
            return {"source": str(source), "total": 0, "active": 0, "last_seen_at": None}

    # ---- Scraper Health ----
    def upsert_scraper_health(self, adapter_name, ok, ms=0, error=""):
        try:
            name = str(adapter_name)[:100]
            now = "CURRENT_TIMESTAMP"
            if ok:
                self.cursor.execute(f"""
                    INSERT INTO scraper_health(adapter_name,status,last_ok_at,last_error,avg_ms,sample_count,success_count,updated_at)
                    VALUES(?,?,?,?,?,?,?,{now})
                    ON CONFLICT(adapter_name) DO UPDATE SET
                      status='ok', last_ok_at={now}, last_error='',
                      avg_ms=CASE WHEN scraper_health.sample_count<=0 THEN excluded.avg_ms ELSE ((scraper_health.avg_ms*scraper_health.sample_count)+excluded.avg_ms)/(scraper_health.sample_count+1) END,
                      sample_count=scraper_health.sample_count+1,
                      success_count=scraper_health.success_count+1,
                      updated_at={now}
                """, (name, 'ok', None, int(ms or 0), int(ms or 0), 1, 1))
                # fix last_ok_at/avg tricky with params; simpler update below
                self.cursor.execute(f"""
                    UPDATE scraper_health SET status='ok', last_ok_at={now}, last_error='',
                      avg_ms=CASE WHEN sample_count<=1 THEN ? ELSE ((avg_ms*(sample_count-1))+?)/sample_count END,
                      updated_at={now}
                    WHERE adapter_name=?
                """, (int(ms or 0), int(ms or 0), name))
            else:
                self.cursor.execute(f"""
                    INSERT INTO scraper_health(adapter_name,status,last_fail_at,last_error,avg_ms,sample_count,success_count,updated_at)
                    VALUES(?,?,?,?,?,?,0,{now})
                    ON CONFLICT(adapter_name) DO UPDATE SET
                      status='degraded', last_fail_at={now}, last_error=excluded.last_error,
                      avg_ms=CASE WHEN scraper_health.sample_count<=0 THEN excluded.avg_ms ELSE ((scraper_health.avg_ms*scraper_health.sample_count)+excluded.avg_ms)/(scraper_health.sample_count+1) END,
                      sample_count=scraper_health.sample_count+1,
                      updated_at={now}
                """, (name, 'degraded', None, str(error or '')[:300], int(ms or 0), 1))
                self.cursor.execute(f"""
                    UPDATE scraper_health SET status='degraded', last_fail_at={now}, last_error=?,
                      avg_ms=CASE WHEN sample_count<=1 THEN ? ELSE ((avg_ms*(sample_count-1))+?)/sample_count END,
                      updated_at={now}
                    WHERE adapter_name=?
                """, (str(error or '')[:300], int(ms or 0), int(ms or 0), name))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] upsert_scraper_health: {e}")
            return False

    def list_scraper_health(self, limit=500):
        try:
            self.cursor.execute("SELECT adapter_name,status,last_ok_at,last_fail_at,last_error,avg_ms,sample_count,success_count,updated_at FROM scraper_health ORDER BY adapter_name LIMIT ?", (int(limit),))
            rows = self.cursor.fetchall() or []
            out=[]
            for r in rows:
                out.append({"adapter_name":r[0],"status":r[1],"last_ok_at":r[2],"last_fail_at":r[3],"last_error":r[4],"avg_ms":r[5],"sample_count":r[6],"success_count":r[7],"updated_at":r[8]})
            return out
        except Exception as e:
            logger.error(f"[DB ERROR] list_scraper_health: {e}")
            return []

    # ---- Webhooks ----
    def add_webhook(self, user_id, url, event="price_change"):
        try:
            url = str(url).strip()
            if not url.startswith("https://"):
                return None
            self.cursor.execute(
                "INSERT INTO webhooks (user_id, url, event) VALUES (?,?,?)",
                (str(user_id), url[:500], str(event)[:50]))
            self.conn.commit()
            return self.cursor.lastrowid
        except Exception as e:
            logger.error(f"[DB ERROR] add_webhook: {e}")
            return None

    def list_webhooks(self, user_id):
        try:
            self.cursor.execute(
                "SELECT id, url, event, active, created_at FROM webhooks WHERE user_id=? ORDER BY id DESC",
                (str(user_id),))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] list_webhooks: {e}")
            return []

    def delete_webhook(self, wid, user_id):
        try:
            self.cursor.execute("DELETE FROM webhooks WHERE id=? AND user_id=?", (int(wid), str(user_id)))
            self.conn.commit()
            return self.cursor.rowcount > 0
        except Exception as e:
            logger.error(f"[DB ERROR] delete_webhook: {e}")
            return False

    def get_webhooks_for_event(self, event):
        try:
            self.cursor.execute("SELECT id, url, user_id, event FROM webhooks WHERE event=? AND active=1", (str(event),))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_webhooks_for_event: {e}")
            return []

    # ---- Acik API anahtarlari ----
    def create_public_api_key(self, name, owner_id):
        import secrets, hashlib
        raw = secrets.token_urlsafe(32)
        th = hashlib.sha256(raw.encode()).hexdigest()
        try:
            self.cursor.execute(
                "INSERT INTO public_api_keys (key_hash, name, owner_id) VALUES (?,?,?)",
                (th, str(name or "")[:80], str(owner_id)))
            self.conn.commit()
            return raw
        except Exception as e:
            logger.error(f"[DB ERROR] create_public_api_key: {e}")
            return None

    def verify_public_api_key(self, raw):
        import hashlib
        if not raw or len(raw) < 20 or len(raw) > 128:
            return None
        th = hashlib.sha256(raw.encode()).hexdigest()
        try:
            self.cursor.execute(
                "SELECT name, owner_id, revoked FROM public_api_keys WHERE key_hash=?", (th,))
            row = self.cursor.fetchone()
            if not row or row[2]:
                return None
            return {"name": row[0], "owner_id": row[1]}
        except Exception as e:
            logger.error(f"[DB ERROR] verify_public_api_key: {e}")
            return None

    def list_public_api_keys(self, owner_id):
        try:
            self.cursor.execute(
                "SELECT id, name, created_at, revoked FROM public_api_keys WHERE owner_id=? ORDER BY id DESC",
                (str(owner_id),))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] list_public_api_keys: {e}")
            return []


    def get_query_stats(self, limit=15):
        try:
            self.cursor.execute(
                """SELECT query, COUNT(*) AS cnt, COUNT(DISTINCT product_id) AS products,
                          MAX(created_at) AS last_seen
                   FROM search_snapshots WHERE query IS NOT NULL AND query != ''
                   GROUP BY query ORDER BY cnt DESC, last_seen DESC LIMIT ?""",
                (max(1, min(int(limit), 100)),))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_query_stats: {e}")
            return []

    def get_brand_stats(self, limit=15):
        try:
            self.cursor.execute(
                """SELECT name FROM search_snapshots WHERE name IS NOT NULL AND name != ''""")
            brands = {}
            for (name,) in self.cursor.fetchall():
                brand = str(name).split()[0][:40]
                brands[brand] = brands.get(brand, 0) + 1
            return [{"brand": k, "count": v} for k, v in
                    sorted(brands.items(), key=lambda x: x[1], reverse=True)[:limit]]
        except Exception as e:
            logger.error(f"[DB ERROR] get_brand_stats: {e}")
            return []

    def get_price_index(self, days=14):
        """Gunluk ortalama fiyat endeksi (TPI)."""
        try:
            self.cursor.execute(
                """SELECT substr(created_at,1,10) AS day, ROUND(AVG(price),2) AS avg_price,
                          COUNT(*) AS samples
                   FROM search_snapshots WHERE price > 0 AND created_at >= date('now', ?)
                   GROUP BY day ORDER BY day""",
                (f"-{int(days)} days",))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_price_index: {e}")
            return []


    # ---- Seffaflik katmani ----
    def save_discount_score(self, product_id, result, window_days=30):
        try:
            self.cursor.execute(
                """INSERT INTO discount_scores
                   (product_id, window_days, authenticity_score, base_price, campaign_price,
                    markup_pct, inflated, signal, confidence, detail)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (str(product_id), int(window_days), int(result.get("authenticity_score", 0)),
                 result.get("base_price"), result.get("campaign_price"),
                 result.get("markup_pct"), 1 if result.get("label") == "SISIRILMIS" else 0,
                 result.get("label"), result.get("confidence"),
                 json.dumps(result, ensure_ascii=False, default=str)))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_discount_score: {e}")
            return False

    def get_discount_scores(self, product_id, limit=10):
        try:
            self.cursor.execute(
                "SELECT * FROM discount_scores WHERE product_id=? ORDER BY computed_at DESC LIMIT ?",
                (str(product_id), int(limit)))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_discount_scores: {e}")
            return []

    def save_price_observation(self, product_id, data):
        try:
            self.cursor.execute(
                """INSERT INTO price_observations
                   (product_id, seller_key, seller_name, price, basket_price, shipping_cost,
                    coupon_code, coupon_discount, net_total, sponsored, stock_qty,
                    campaign_name, source)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (str(product_id), str(data.get("seller_key") or ""), str(data.get("seller_name") or ""),
                 self._safe_float(data.get("price")), self._safe_float(data.get("basket_price")),
                 self._safe_float(data.get("shipping_cost")) or 0,
                 str(data.get("coupon_code") or ""), self._safe_float(data.get("coupon_discount")) or 0,
                 self._safe_float(data.get("net_total")), 1 if data.get("sponsored") else 0,
                 data.get("stock_qty"), str(data.get("campaign_name") or ""),
                 str(data.get("source") or "scraper")))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_price_observation: {e}")
            return False

    def get_net_cart_offers(self, product_id, limit=50):
        try:
            self.cursor.execute(
                """SELECT seller_key, seller_name, price, shipping_cost, coupon_code,
                          coupon_discount, net_total, sponsored, stock_qty,
                          delivery_days, seller_score, campaign_name
                   FROM price_observations WHERE product_id=? ORDER BY captured_at DESC LIMIT ?""",
                (str(product_id), int(limit)))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_net_cart_offers: {e}")
            return []

    def create_glitch_event(self, product_id, old_price, new_price, drop_pct, median_7d):
        try:
            self.cursor.execute(
                """INSERT INTO glitch_events (product_id, old_price, new_price, drop_pct, median_7d)
                   VALUES (?,?,?,?,?)""",
                (str(product_id), old_price, new_price, drop_pct, median_7d))
            self.conn.commit()
            return self.cursor.lastrowid
        except Exception as e:
            logger.error(f"[DB ERROR] create_glitch_event: {e}")
            return None

    def vote_glitch(self, event_id, user_id, vote):
        try:
            self.cursor.execute(
                "INSERT OR REPLACE INTO glitch_votes (event_id, user_id, vote) VALUES (?,?,?)",
                (int(event_id), str(user_id), int(vote)))
            self.cursor.execute(
                """UPDATE glitch_events SET
                     votes_for = (SELECT COUNT(*) FROM glitch_votes WHERE event_id=? AND vote=1),
                     votes_against = (SELECT COUNT(*) FROM glitch_votes WHERE event_id=? AND vote=0)
                   WHERE id=?""", (int(event_id), int(event_id), int(event_id)))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] vote_glitch: {e}")
            return False

    def list_glitch_events(self, status=None, limit=20):
        try:
            sql = "SELECT * FROM glitch_events"
            args = []
            if status:
                sql += " WHERE status=?"
                args.append(str(status))
            sql += " ORDER BY detected_at DESC LIMIT ?"
            args.append(int(limit))
            self.cursor.execute(sql, args)
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] list_glitch_events: {e}")
            return []

    def save_unit_signal(self, product_id, data):
        try:
            self.cursor.execute(
                """INSERT INTO unit_price_signals
                   (product_id, pack_size, unit, unit_price, prev_pack_size, prev_unit_price, shrink_pct)
                   VALUES (?,?,?,?,?,?,?)""",
                (str(product_id), data.get("pack_size"), str(data.get("unit") or "adet"),
                 data.get("unit_price"), data.get("prev_pack_size"), data.get("prev_unit_price"),
                 data.get("shrink_pct")))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_unit_signal: {e}")
            return False

    def save_cross_match(self, product_id, data):
        try:
            self.cursor.execute(
                """INSERT INTO cross_platform_matches
                   (product_id, match_key, marketplace, url, net_price, seller_name)
                   VALUES (?,?,?,?,?,?)""",
                (str(product_id), str(data.get("match_key") or ""), str(data.get("marketplace") or ""),
                 str(data.get("url") or ""), self._safe_float(data.get("net_price")),
                 str(data.get("seller_name") or "")))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_cross_match: {e}")
            return False

    def get_cross_matches(self, match_key, limit=20):
        try:
            self.cursor.execute(
                "SELECT * FROM cross_platform_matches WHERE match_key=? ORDER BY net_price ASC LIMIT ?",
                (str(match_key), int(limit)))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_cross_matches: {e}")
            return []


    def get_seller_signal(self, seller_key):
        try:
            self.cursor.execute("SELECT * FROM seller_signals WHERE seller_key=?", (str(seller_key),))
            r = self.cursor.fetchone()
            if not r:
                return None
            cols = [d[0] for d in self.cursor.description]
            return dict(zip(cols, r))
        except Exception as e:
            logger.error(f"[DB ERROR] get_seller_signal: {e}")
            return None

    def save_seller_signal(self, seller_key, data):
        try:
            self.cursor.execute(
                """INSERT OR REPLACE INTO seller_signals
                   (seller_key, seller_name, cancel_rate, stock_swing, complaint_score,
                    late_ship_rate, risk_score, sample_size, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,datetime('now'))""",
                (str(seller_key), str(data.get("seller_name") or ""),
                 data.get("cancel_rate", 0), data.get("stock_swing", 0),
                 data.get("complaint_score", 0), data.get("late_ship_rate", 0),
                 data.get("risk_score", 0), data.get("sample_size", 0)))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_seller_signal: {e}")
            return False

    def get_review_anomaly(self, product_id):
        try:
            self.cursor.execute("SELECT * FROM review_anomalies WHERE product_id=?", (str(product_id),))
            r = self.cursor.fetchone()
            if not r:
                return None
            cols = [d[0] for d in self.cursor.description]
            d = dict(zip(cols, r))
            d["sample_size"] = d.get("sample_size") or 0
            return d
        except Exception as e:
            logger.error(f"[DB ERROR] get_review_anomaly: {e}")
            return None

    def save_review_anomaly(self, product_id, data):
        try:
            self.cursor.execute(
                """INSERT OR REPLACE INTO review_anomalies
                   (product_id, listed_rating, real_rating, duplicate_count, polarization, anomaly_score, computed_at)
                   VALUES (?,?,?,?,?,?,datetime('now'))""",
                (str(product_id), data.get("listed_rating"), data.get("real_rating"),
                 data.get("duplicate_count", 0), data.get("polarization", 0), data.get("anomaly_score", 0)))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_review_anomaly: {e}")
            return False


    def get_cart_preferences(self, user_id):
        try:
            self.cursor.execute("SELECT free_shipping_target, preferred_product_ids FROM cart_preferences WHERE user_id=?", (str(user_id),))
            r = self.cursor.fetchone()
            if not r:
                return {"free_shipping_target": 0, "preferred_product_ids": []}
            import json
            try:
                ids = json.loads(r[1] or "[]")
            except Exception:
                ids = []
            return {"free_shipping_target": float(r[0] or 0), "preferred_product_ids": ids}
        except Exception as e:
            logger.error(f"[DB ERROR] get_cart_preferences: {e}")
            return {"free_shipping_target": 0, "preferred_product_ids": []}

    def save_cart_preferences(self, user_id, target, preferred_product_ids):
        try:
            import json
            self.cursor.execute(
                "INSERT OR REPLACE INTO cart_preferences (user_id, free_shipping_target, preferred_product_ids, updated_at) VALUES (?,?,?,datetime('now'))",
                (str(user_id), float(target or 0), json.dumps(preferred_product_ids or [])))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_cart_preferences: {e}")
            return False


    def get_lowest_180d(self, limit=50):
        try:
            self.cursor.execute(
                """SELECT product_id, MAX(name) AS name, MIN(price) AS min_price,
                          MAX(price) AS max_price, COUNT(*) AS samples,
                          MAX(created_at) AS last_seen
                   FROM search_snapshots WHERE price > 0
                   GROUP BY product_id ORDER BY samples DESC, min_price ASC LIMIT ?""",
                (int(limit),))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_lowest_180d: {e}")
            return []

    def get_yearly_changes(self, range_key="1y", limit=50):
        days = {"1w": 7, "1m": 30, "6m": 180, "1y": 365}.get(str(range_key), 365)
        try:
            self.cursor.execute(
                """SELECT product_id, MAX(name) AS name,
                          MIN(price) AS min_price, MAX(price) AS max_price,
                          COUNT(*) AS samples, MAX(created_at) AS last_seen
                   FROM search_snapshots WHERE price > 0 AND created_at >= date('now', ?)
                   GROUP BY product_id ORDER BY samples DESC LIMIT ?""",
                (f"-{int(days)} days", int(limit)))
            cols = [d[0] for d in self.cursor.description]
            out = []
            for r in self.cursor.fetchall():
                d = dict(zip(cols, r))
                mn, mx = d.get("min_price") or 0, d.get("max_price") or 0
                d["change_pct"] = round((mx - mn) / mx * 100, 1) if mx else 0
                out.append(d)
            return out
        except Exception as e:
            logger.error(f"[DB ERROR] get_yearly_changes: {e}")
            return []

    def get_basket_discounts(self, limit=50):
        try:
            self.cursor.execute(
                """SELECT product_id, MAX(seller_name) AS seller_name,
                          MAX(coupon_discount) AS coupon_discount,
                          MAX(net_total) AS net_total, MAX(campaign_name) AS campaign_name,
                          COUNT(*) AS samples
                   FROM price_observations WHERE coupon_discount > 0
                   GROUP BY product_id ORDER BY coupon_discount DESC LIMIT ?""",
                (int(limit),))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_basket_discounts: {e}")
            return []


    def update_product_category(self, pid, category):
        try:
            self.cursor.execute("UPDATE products SET category=? WHERE product_id=?", (str(category or ""), str(pid)))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] update_product_category: {e}")
            return False


    # ---- Karsilastirma listesi ----
    def get_compare_list(self, user_id):
        try:
            self.cursor.execute("SELECT product_ids FROM compare_lists WHERE user_id=?", (str(user_id),))
            r = self.cursor.fetchone()
            if not r:
                return []
            import json
            return json.loads(r[0] or "[]")
        except Exception as e:
            logger.error(f"[DB ERROR] get_compare_list: {e}")
            return []

    def save_compare_list(self, user_id, product_ids):
        try:
            import json
            self.cursor.execute(
                "INSERT OR REPLACE INTO compare_lists (user_id, product_ids, updated_at) VALUES (?,?,datetime('now'))",
                (str(user_id), json.dumps(product_ids or [])))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] save_compare_list: {e}")
            return False

    def close(self):
        with self._lock:
            try:
                self.conn.commit()
            except Exception:
                pass
            try:
                self.conn.close()
            except Exception:
                pass

    def _create_tables(self):
        # Ürünler tablosu
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS products (
            product_id TEXT PRIMARY KEY, 
            name TEXT, 
            url TEXT, 
            image_url TEXT,
            current_price REAL, 
            original_price REAL, 
            basket_price REAL,
            discount_pct REAL,
            campaign_name TEXT,
            campaign_type TEXT,
            campaign_end TEXT,
            last_checked TIMESTAMP,
            guild_id TEXT, 
            user_id TEXT, 
            channel_id TEXT,
            username TEXT DEFAULT '',
            avatar_url TEXT DEFAULT '',
            category TEXT DEFAULT '')''')
        
        # Fiyat geçmişi tablosu (İstatistikler için)
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT,
            price REAL,
            basket_price REAL,
            timestamp DATETIME,
            FOREIGN KEY(product_id) REFERENCES products(product_id))''')
        
        # Migration: yeni sütunlar
        migrations = [
            ("price_history", "timestamp", "DATETIME"),
            ("products", "username", "TEXT DEFAULT ''"),
            ("products", "avatar_url", "TEXT DEFAULT ''"),
            ("products", "basket_price", "REAL"),
            ("products", "discount_pct", "REAL"),
            ("products", "campaign_name", "TEXT"),
            ("products", "campaign_type", "TEXT"),
            ("products", "campaign_end", "TEXT"),
            ("price_history", "basket_price", "REAL"),
        ]
        for table, col, typ in migrations:
            try:
                self.cursor.execute(f"SELECT {col} FROM {table} LIMIT 1")
            except:
                try:
                    self.cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
                except:
                    pass

        # Guild kurulum tablolari (provisioner)
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id TEXT PRIMARY KEY,
            auto_setup INTEGER DEFAULT 1,
            modules TEXT DEFAULT '{}',
            left_at TEXT
        )''')
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS guild_setup_state (
            guild_id TEXT PRIMARY KEY,
            mode TEXT DEFAULT 'CLIENT',
            status TEXT DEFAULT 'PENDING',
            analyzed_roles TEXT,
            last_run_at TEXT,
            last_error TEXT
        )''')
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS managed_entities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            discord_id TEXT NOT NULL,
            key TEXT NOT NULL,
            spec TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            deleted_at TEXT,
            UNIQUE (guild_id, key)
        )''')
        self.conn.commit()

        # Favoriler tablosu (bot + web ortak)
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            product_id TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, product_id)
        )''')
        try:
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_favorites_user ON favorites(user_id)')
        except Exception:
            pass

        # Urun puan ve yorumlari
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS product_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            username TEXT DEFAULT '',
            avatar_url TEXT DEFAULT '',
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            comment TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (product_id, user_id)
        )''')
        try:
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_product_reviews_product ON product_reviews(product_id)')
        except Exception:
            pass

        # Webhook abonelikleri (fiyat degisimi / alarm)
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS webhooks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            url TEXT NOT NULL,
            event TEXT NOT NULL DEFAULT 'price_change',
            active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")

        # Acik API anahtarlari (anahtar hash'lenir, raw bir kez gosterilir)
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS public_api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key_hash TEXT UNIQUE NOT NULL,
            name TEXT,
            owner_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            revoked INTEGER DEFAULT 0
        )""")

        # Sprint3: glitch ve seffaflik tablolari (fresh DB icin)
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS glitch_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL,
            old_price REAL, new_price REAL, drop_pct REAL,
            median_7d REAL, detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            votes_for INTEGER DEFAULT 0, votes_against INTEGER DEFAULT 0,
            status TEXT DEFAULT 'PENDING', resolved_at TEXT
        )""")
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS glitch_votes (
            event_id INTEGER NOT NULL, user_id TEXT NOT NULL, vote INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (event_id, user_id)
        )""")
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS discount_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL, window_days INTEGER NOT NULL,
            authenticity_score INTEGER NOT NULL, base_price REAL,
            campaign_price REAL, markup_pct REAL, inflated INTEGER DEFAULT 0,
            signal TEXT, confidence REAL, detail TEXT,
            computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS price_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL, seller_key TEXT, seller_name TEXT,
            price REAL, basket_price REAL, shipping_cost REAL DEFAULT 0,
            coupon_code TEXT, coupon_discount REAL DEFAULT 0, net_total REAL,
            sponsored INTEGER DEFAULT 0, stock_qty INTEGER, delivery_days INTEGER, seller_score REAL, campaign_name TEXT,
            source TEXT, captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS cross_platform_matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL, match_key TEXT, marketplace TEXT,
            url TEXT, net_price REAL, seller_name TEXT,
            captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")

        # Trend/fiyat istihbarati: MCP arama sonuclari (kisisel veri icermez)
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS search_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query TEXT,
            product_id TEXT,
            name TEXT,
            price REAL,
            image_url TEXT,
            url TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        try:
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_snapshots_product ON search_snapshots(product_id)')
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_snapshots_query ON search_snapshots(query)')
        except Exception:
            pass

        self.cursor.execute("""CREATE TABLE IF NOT EXISTS compare_lists (
            user_id TEXT PRIMARY KEY,
            product_ids TEXT DEFAULT '[]',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")

        # Akakce/marketplace satici dizini (public directory sync)
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS marketplace_stores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL DEFAULT 'akakce',
            store_name TEXT NOT NULL,
            store_slug TEXT NOT NULL,
            source_url TEXT,
            website_url TEXT,
            logo_url TEXT,
            is_active INTEGER DEFAULT 1,
            metadata_json TEXT DEFAULT '{}',
            first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(source, store_slug)
        )""")
        try:
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_marketplace_stores_source ON marketplace_stores(source)')
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_marketplace_stores_name ON marketplace_stores(store_name)')
        except Exception:
            pass

        # Scraper/adapter sağlık takibi
        self.cursor.execute("""CREATE TABLE IF NOT EXISTS scraper_health (
            adapter_name TEXT PRIMARY KEY,
            status TEXT DEFAULT 'unknown',
            last_ok_at TIMESTAMP,
            last_fail_at TIMESTAMP,
            last_error TEXT DEFAULT '',
            avg_ms INTEGER DEFAULT 0,
            sample_count INTEGER DEFAULT 0,
            success_count INTEGER DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")

        # Kullanıcılar tablosu
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            username TEXT DEFAULT '',
            avatar_url TEXT DEFAULT '',
            last_login TIMESTAMP
        )''')

        # Performans index'leri (sık kullanılan sorgular için)
        try:
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_products_guild ON products(guild_id)')
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_products_user ON products(user_id)')
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_price_history_product ON price_history(product_id)')
        except: pass
        
        # Alerts tablosu (lazy creation ile tutarlı olması için burada da oluştur)
        self._create_alerts_table()
        self._create_prefs_table()
        
        # Alert/Preference index'leri
        try:
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_alerts_user ON alerts(user_id)')
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_alerts_product ON alerts(product_id)')
            self.cursor.execute('CREATE INDEX IF NOT EXISTS idx_alerts_active ON alerts(triggered, user_id)')
        except: pass

        self.conn.commit()

    def _safe_float(self, val):
        """Fiyat stringini güvenli bir şekilde sayıya çevirir."""
        if not val: return 0.0
        if isinstance(val, (int, float)): return float(val)
        if isinstance(val, dict): val = val.get('value', 0.0)
        
        val_str = str(val).upper().replace('TL', '').replace('₺', '').strip()
        val_str = re.sub(r'[^\d.,]', '', val_str)
        
        if not val_str: return 0.0
        if '.' in val_str and ',' in val_str:
            val_str = val_str.replace('.', '').replace(',', '.')
        elif ',' in val_str:
            val_str = val_str.replace(',', '.')
            
        try:
            return float(val_str)
        except ValueError:
            return 0.0

    def add_product(self, data, gid, uid, cid, username='', avatar_url=''):
        try:
            now = datetime.now().isoformat()
            price = self._safe_float(data.get('current_price'))
            original_price = self._safe_float(data.get('original_price')) or price
            basket_price = self._safe_float(data.get('basket_price')) or price
            discount_pct = self._safe_float(data.get('discount_pct')) or 0
            campaign_name = str(data.get('campaign_name', '') or '')
            campaign_type = str(data.get('campaign_type', '') or '')
            campaign_end = str(data.get('campaign_end', '') or '')
            img = data.get('image_url', '')
            if not isinstance(img, str) or img.startswith('{'): img = "" 

            self.cursor.execute('''INSERT OR REPLACE INTO products 
                (product_id, name, url, image_url, current_price, original_price, basket_price,
                 discount_pct, campaign_name, campaign_type, campaign_end,
                 last_checked, guild_id, user_id, channel_id, username, avatar_url, category)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', 
                (str(data['product_id']), str(data['name']), str(data['url']), str(img), 
                 price, original_price, basket_price,
                 discount_pct, campaign_name, campaign_type, campaign_end,
                 now, str(gid), str(uid), str(cid), str(username), str(avatar_url),
                 str(data.get('category', '') or '')))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] add_product: {e}")
            return False

    def get_all_products(self, guild_id=None, user_id=None, limit=None, offset=0):
        try:
            q = "SELECT * FROM products"
            params = []
            if guild_id:
                q += " WHERE guild_id = ?"
                params.append(str(guild_id))
            elif user_id:
                q += " WHERE user_id = ?"
                params.append(str(user_id))

            q += " ORDER BY last_checked DESC"
            if limit is not None:
                q += " LIMIT ? OFFSET ?"
                params.extend([int(limit), int(offset)])

            self.cursor.execute(q, params)
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_all_products: {e}")
            return []

    def count_products(self, guild_id=None, user_id=None):
        try:
            q = "SELECT COUNT(*) FROM products"
            params = []
            if guild_id:
                q += " WHERE guild_id = ?"
                params.append(str(guild_id))
            elif user_id:
                q += " WHERE user_id = ?"
                params.append(str(user_id))
            self.cursor.execute(q, params)
            row = self.cursor.fetchone()
            return int(row[0]) if row else 0
        except Exception as e:
            logger.error(f"[DB ERROR] count_products: {e}")
            return 0

    def get_product_counts_by_guild(self):
        """Guild başına ürün sayısı (dashboard N+1 önleme)."""
        try:
            self.cursor.execute("SELECT guild_id, COUNT(*) FROM products GROUP BY guild_id")
            return {str(r[0]): int(r[1]) for r in self.cursor.fetchall()}
        except Exception as e:
            logger.error(f"[DB ERROR] get_product_counts_by_guild: {e}")
            return {}

    def update_product_price(self, pid, price, original_price=None, basket_price=None, discount_pct=None, campaign_name=None, campaign_type=None, campaign_end=None):
        try:
            now = datetime.now().isoformat()
            updates = ["current_price = ?", "last_checked = ?"]
            params = [price, now]
            
            if original_price and original_price > 0:
                updates.append("original_price = ?")
                params.append(original_price)
            if basket_price and basket_price > 0:
                updates.append("basket_price = ?")
                params.append(basket_price)
            if discount_pct is not None:
                updates.append("discount_pct = ?")
                params.append(discount_pct)
            if campaign_name is not None:
                updates.append("campaign_name = ?")
                params.append(campaign_name)
            if campaign_type is not None:
                updates.append("campaign_type = ?")
                params.append(campaign_type)
            if campaign_end is not None:
                updates.append("campaign_end = ?")
                params.append(campaign_end)
            
            params.append(str(pid))
            self.cursor.execute(f'UPDATE products SET {", ".join(updates)} WHERE product_id = ?', params)
            self.cursor.execute('INSERT INTO price_history (product_id, price, basket_price, timestamp) VALUES (?, ?, ?, ?)', 
                (str(pid), price, basket_price, now))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] update_price: {e}")
            return False

    def get_stale_products(self, older_than_minutes=45, limit=50):
        """Son kontrolu eski olan urunler (fiyat tazeleme onceligi icin)."""
        try:
            from datetime import datetime, timedelta
            cutoff = datetime.now() - timedelta(minutes=int(older_than_minutes))
            self.cursor.execute(
                "SELECT * FROM products WHERE last_checked IS NULL "
                "OR last_checked < ? ORDER BY last_checked ASC LIMIT ?",
                (cutoff.isoformat(), int(limit)))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_stale_products: {e}")
            return []

    def count_stale_products(self, older_than_minutes=45) -> int:
        try:
            from datetime import datetime, timedelta
            cutoff = datetime.now() - timedelta(minutes=int(older_than_minutes))
            self.cursor.execute(
                "SELECT COUNT(*) FROM products WHERE last_checked IS NULL "
                "OR last_checked < ?", (cutoff.isoformat(),))
            return self.cursor.fetchone()[0] or 0
        except Exception as e:
            logger.error(f"[DB ERROR] count_stale_products: {e}")
            return 0

    def mark_products_stale(self, guild_id=None) -> int:
        """Urunleri 'kontrol edilmemiş' gibi isaretler; bir sonraki döngüde yenilenir."""
        try:
            self.cursor.execute("UPDATE products SET last_checked = NULL "
                                "WHERE guild_id = ?", (str(guild_id),))
            n = self.cursor.rowcount or 0
            self.conn.commit()
            return n
        except Exception as e:
            logger.error(f"[DB ERROR] mark_products_stale: {e}")
            return 0

    def get_product(self, pid):
        """Tek urun satirini dondurur (yoksa None)."""
        try:
            self.cursor.execute("SELECT * FROM products WHERE product_id = ?",
                                (str(pid),))
            row = self.cursor.fetchone()
            if not row:
                return None
            cols = [d[0] for d in self.cursor.description]
            return dict(zip(cols, row))
        except Exception as e:
            logger.error(f"[DB ERROR] get_product: {e}")
            return None

    def delete_product(self, pid):
        """Urunu siler ve BAGLI ALARMLARI da temizler (oksuz alarm kalmasin).

        Donus: {"product": bool, "alerts": int, "history": int}
        """
        pid = str(pid)
        res = {"product": False, "alerts": 0, "history": 0}
        try:
            self.cursor.execute('DELETE FROM products WHERE product_id = ?', (pid,))
            res["product"] = self.cursor.rowcount > 0
        except Exception as e:
            logger.error(f"[DB ERROR] delete_product: {e}")
            return res
        for table, key in (("alerts", "alerts"), ("price_history", "history")):
            try:
                self.cursor.execute(
                    f'DELETE FROM {table} WHERE product_id = ?', (pid,))
                res[key] = self.cursor.rowcount or 0
            except Exception:
                pass  # tablo yoksa gormezden gel
        self.conn.commit()
        return res

    def delete_products(self, pids):
        """Birden fazla urunu toplu siler. Donus: {"products": n, "alerts": n}"""
        pids = [str(p) for p in pids if p]
        out = {"products": 0, "alerts": 0, "missing": []}
        for pid in pids:
            r = self.delete_product(pid)
            if r["product"]:
                out["products"] += 1
            else:
                out["missing"].append(pid)
            out["alerts"] += r["alerts"]
        return out

    def search_products(self, guild_id=None, user_id=None, query=None, limit=25):
        """Isme gore arama (LIKE, case-insensitive)."""
        try:
            q = "SELECT * FROM products"
            where, params = [], []
            if guild_id:
                where.append("guild_id = ?")
                params.append(str(guild_id))
            if user_id:
                where.append("user_id = ?")
                params.append(str(user_id))
            if query:
                where.append("name LIKE ? COLLATE NOCASE")
                params.append(f"%{query}%")
            if where:
                q += " WHERE " + " AND ".join(where)
            q += " ORDER BY last_checked DESC LIMIT ?"
            params.append(int(limit))
            self.cursor.execute(q, params)
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] search_products: {e}")
            return []

    def add_product_review(self, product_id, user_id, username, avatar_url, rating, comment):
        """Bir urune puan/yorum ekle veya guncelle (kullanici basina tek yorum)."""
        try:
            self.cursor.execute('''
                INSERT INTO product_reviews (product_id, user_id, username, avatar_url, rating, comment, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id, user_id) DO UPDATE SET
                    username=excluded.username, avatar_url=excluded.avatar_url,
                    rating=excluded.rating, comment=excluded.comment,
                    created_at=excluded.created_at
            ''', (str(product_id), str(user_id), str(username), str(avatar_url), int(rating), str(comment), __import__('datetime').datetime.now().isoformat()))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] add_product_review: {e}")
            return False

    def get_product_reviews(self, product_id, limit=50):
        try:
            self.cursor.execute(
                "SELECT * FROM product_reviews WHERE product_id=? ORDER BY created_at DESC LIMIT ?",
                (str(product_id), int(limit)))
            cols = [d[0] for d in self.cursor.description]
            return [dict(zip(cols, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_product_reviews: {e}")
            return []

    def get_product_review_stats(self, product_id):
        try:
            self.cursor.execute(
                "SELECT COUNT(*) AS cnt, AVG(rating) AS avg FROM product_reviews WHERE product_id=?",
                (str(product_id),))
            r = self.cursor.fetchone()
            return {"count": int(r[0] or 0), "avg": round(float(r[1]), 1) if r[1] else None}
        except Exception as e:
            logger.error(f"[DB ERROR] get_product_review_stats: {e}")
            return {"count": 0, "avg": None}

    def add_user(self, user_id, username, avatar_url=''):
        """Kullanıcıyı kaydet veya güncelle."""
        try:
            now = datetime.now().isoformat()
            self.cursor.execute('''INSERT OR REPLACE INTO users 
                (user_id, username, avatar_url, last_login)
                VALUES (?, ?, ?, ?)''', 
                (str(user_id), str(username), str(avatar_url), now))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] add_user: {e}")
            return False

    def get_all_users(self):
        """Tüm kayıtlı kullanıcıları döndür."""
        try:
            self.cursor.execute("SELECT * FROM users ORDER BY last_login DESC")
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_all_users: {e}")
            return []

    def get_user(self, user_id):
        """Belirli bir kullanıcıyı döndür."""
        try:
            self.cursor.execute("SELECT * FROM users WHERE user_id = ?", (str(user_id),))
            colnames = [d[0] for d in self.cursor.description]
            row = self.cursor.fetchone()
            return dict(zip(colnames, row)) if row else None
        except Exception as e:
            logger.error(f"[DB ERROR] get_user: {e}")
            return None

    def get_stats(self):
        """Web tarafı için gerçek sayıları hesaplar."""
        try:
            self.cursor.execute("SELECT COUNT(*) FROM products")
            p_count = self.cursor.fetchone()[0]
            self.cursor.execute("SELECT COUNT(*) FROM price_history")
            h_count = self.cursor.fetchone()[0]
            return {"product_count": p_count, "price_checks": h_count}
        except:
            return {"product_count": 0, "price_checks": 0}

    def get_system_stats(self):
        """Admin panel için sistem istatistikleri."""
        try:
            stats = {"total_users": 0, "total_products": 0, "total_checks": 0, "db_size": 0}
            self.cursor.execute("SELECT COUNT(*) FROM users")
            stats["total_users"] = self.cursor.fetchone()[0]
            self.cursor.execute("SELECT COUNT(*) FROM products")
            stats["total_products"] = self.cursor.fetchone()[0]
            self.cursor.execute("SELECT COUNT(*) FROM price_history")
            stats["total_checks"] = self.cursor.fetchone()[0]
            # DB boyutu
            db_path = self.conn.execute("PRAGMA database_list").fetchone()[2]
            if db_path and os.path.exists(db_path):
                stats["db_size"] = os.path.getsize(db_path)
            return stats
        except Exception as e:
            logger.error(f"[DB ERROR] get_system_stats: {e}")
            return {"total_users": 0, "total_products": 0, "total_checks": 0, "db_size": 0}

    def get_all_products_admin(self):
        """Admin için tüm ürünleri kullanıcı ve sunucu bilgileriyle döndür."""
        try:
            self.cursor.execute("""
                SELECT p.*, u.username as user_name, u.last_login as user_last_login
                FROM products p
                LEFT JOIN users u ON p.user_id = u.user_id
                ORDER BY p.last_checked DESC
            """)
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_all_products_admin: {e}")
            return []

    # ---------- Guild kurulum (provisioner) ----------
    def ensure_guild_settings(self, guild_id):
        try:
            self.cursor.execute("INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)", (str(guild_id),))
            self.conn.commit()
        except Exception as e:
            logger.error(f"[DB ERROR] ensure_guild_settings: {e}")

    def get_guild_settings(self, guild_id):
        self.ensure_guild_settings(guild_id)
        try:
            self.cursor.execute("SELECT guild_id, auto_setup, modules, left_at FROM guild_settings WHERE guild_id = ?", (str(guild_id),))
            row = self.cursor.fetchone()
            if not row:
                return {"guild_id": str(guild_id), "auto_setup": 1, "modules": "{}", "left_at": None}
            return {"guild_id": row[0], "auto_setup": row[1], "modules": row[2] or "{}", "left_at": row[3]}
        except Exception as e:
            logger.error(f"[DB ERROR] get_guild_settings: {e}")
            return {"guild_id": str(guild_id), "auto_setup": 0, "modules": "{}", "left_at": None}

    def set_guild_settings(self, guild_id, auto_setup=None, modules=None, left_at=None):
        self.ensure_guild_settings(guild_id)
        try:
            if auto_setup is not None:
                self.cursor.execute("UPDATE guild_settings SET auto_setup = ? WHERE guild_id = ?", (1 if auto_setup else 0, str(guild_id)))
            if modules is not None:
                self.cursor.execute("UPDATE guild_settings SET modules = ? WHERE guild_id = ?", (json.dumps(modules), str(guild_id)))
            if left_at is not None:
                self.cursor.execute("UPDATE guild_settings SET left_at = ? WHERE guild_id = ?", (left_at, str(guild_id)))
            self.conn.commit()
        except Exception as e:
            logger.error(f"[DB ERROR] set_guild_settings: {e}")

    def upsert_setup_state(self, guild_id, mode='CLIENT', status='PENDING', analyzed_roles=None, last_error=None):
        from datetime import datetime
        try:
            self.cursor.execute('''INSERT INTO guild_setup_state (guild_id, mode, status, analyzed_roles, last_run_at, last_error)
                VALUES (?,?,?,?,?,?)
                ON CONFLICT(guild_id) DO UPDATE SET mode=excluded.mode, status=excluded.status,
                analyzed_roles=excluded.analyzed_roles, last_run_at=excluded.last_run_at, last_error=excluded.last_error''',
                (str(guild_id), mode, status, json.dumps(analyzed_roles, ensure_ascii=False) if analyzed_roles else None,
                 datetime.utcnow().isoformat(), last_error))
            self.conn.commit()
        except Exception as e:
            logger.error(f"[DB ERROR] upsert_setup_state: {e}")

    def get_setup_state(self, guild_id):
        try:
            self.cursor.execute("SELECT guild_id, mode, status, analyzed_roles, last_run_at, last_error FROM guild_setup_state WHERE guild_id = ?", (str(guild_id),))
            row = self.cursor.fetchone()
            if not row:
                return None
            return {"guild_id": row[0], "mode": row[1], "status": row[2], "analyzed_roles": row[3],
                    "last_run_at": row[4], "last_error": row[5]}
        except Exception as e:
            logger.error(f"[DB ERROR] get_setup_state: {e}")
            return None

    def mark_entity(self, guild_id, key, entity_type, discord_id, spec=None):
        from datetime import datetime
        try:
            self.cursor.execute('''INSERT INTO managed_entities (guild_id, entity_type, discord_id, key, spec, created_at)
                VALUES (?,?,?,?,?,?)
                ON CONFLICT(guild_id, key) DO UPDATE SET discord_id=excluded.discord_id,
                entity_type=excluded.entity_type, spec=excluded.spec, deleted_at=NULL''',
                (str(guild_id), entity_type, str(discord_id), key, json.dumps(spec, ensure_ascii=False) if spec else None,
                 datetime.utcnow().isoformat()))
            self.conn.commit()
        except Exception as e:
            logger.error(f"[DB ERROR] mark_entity: {e}")

    def get_entities(self, guild_id, active_only=True):
        try:
            q = "SELECT key, entity_type, discord_id, spec, deleted_at FROM managed_entities WHERE guild_id = ?"
            if active_only:
                q += " AND deleted_at IS NULL"
            self.cursor.execute(q, (str(guild_id),))
            return [{"key": r[0], "entity_type": r[1], "discord_id": r[2], "spec": r[3], "deleted_at": r[4]}
                    for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_entities: {e}")
            return []

    def get_entity(self, guild_id, key):
        try:
            self.cursor.execute("SELECT key, entity_type, discord_id, spec, deleted_at FROM managed_entities WHERE guild_id = ? AND key = ?", (str(guild_id), key))
            row = self.cursor.fetchone()
            return {"key": row[0], "entity_type": row[1], "discord_id": row[2], "spec": row[3], "deleted_at": row[4]} if row else None
        except Exception as e:
            logger.error(f"[DB ERROR] get_entity: {e}")
            return None

    def mark_entity_deleted(self, guild_id, key):
        from datetime import datetime
        try:
            self.cursor.execute("UPDATE managed_entities SET deleted_at = ? WHERE guild_id = ? AND key = ?",
                                (datetime.utcnow().isoformat(), str(guild_id), key))
            self.conn.commit()
        except Exception as e:
            logger.error(f"[DB ERROR] mark_entity_deleted: {e}")

    def get_entity_by_discord_id(self, discord_id):
        try:
            self.cursor.execute("SELECT key, guild_id, entity_type FROM managed_entities WHERE discord_id = ? AND deleted_at IS NULL", (str(discord_id),))
            row = self.cursor.fetchone()
            return {"key": row[0], "guild_id": row[1], "entity_type": row[2]} if row else None
        except Exception as e:
            logger.error(f"[DB ERROR] get_entity_by_discord_id: {e}")
            return None

    def get_product(self, product_id):
        """Tek bir urunu dondur."""
        try:
            self.cursor.execute(
                "SELECT * FROM products WHERE product_id = ?",
                (str(product_id),)
            )
            colnames = [d[0] for d in self.cursor.description]
            row = self.cursor.fetchone()
            return dict(zip(colnames, row)) if row else None
        except Exception as e:
            logger.error(f"[DB ERROR] get_product: {e}")
            return None

    def get_product_price_history(self, product_id, limit=20):
        """Bir ürünün fiyat geçmişini döndür."""
        try:
            self.cursor.execute(
                "SELECT price, timestamp FROM price_history WHERE product_id = ? ORDER BY timestamp DESC LIMIT ?",
                (str(product_id), limit)
            )
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_product_price_history: {e}")
            return []

    def get_recent_activity(self, limit=20):
        """Son aktiviteleri döndür (ürün ekleme/fiyat değişimi)."""
        try:
            self.cursor.execute("""
                SELECT p.product_id, p.name, p.url, p.current_price, p.original_price,
                       p.guild_id, p.user_id, p.username, p.last_checked,
                       ph.price as old_price, ph.timestamp as change_time
                FROM price_history ph
                JOIN products p ON ph.product_id = p.product_id
                ORDER BY ph.timestamp DESC LIMIT ?
            """, (limit,))
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_recent_activity: {e}")
            return []

    def get_all_guilds_from_db(self):
        """DB'de kaydı olan tüm sunucuları ürün sayılarıyla döndür."""
        try:
            self.cursor.execute("""
                SELECT guild_id, COUNT(*) as product_count, 
                       COUNT(DISTINCT user_id) as user_count,
                       MAX(last_checked) as last_activity
                FROM products 
                WHERE guild_id IS NOT NULL AND guild_id != ''
                GROUP BY guild_id
                ORDER BY product_count DESC
            """)
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_all_guilds_from_db: {e}")
            return []

    def get_guild_products_detail(self, guild_id):
        """Bir sunucudaki tüm ürünleri kullanıcı detaylarıyla döndür."""
        try:
            self.cursor.execute("""
                SELECT p.*, u.username as user_name, u.last_login as user_last_login
                FROM products p
                LEFT JOIN users u ON p.user_id = u.user_id
                WHERE p.guild_id = ?
                ORDER BY p.last_checked DESC
            """, (str(guild_id),))
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_guild_products_detail: {e}")
            return []

    # ===== FİYAT ALARMLARI =====
    def _create_alerts_table(self):
        try:
            self.cursor.execute('''CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id TEXT,
                user_id TEXT,
                guild_id TEXT,
                channel_id TEXT,
                target_price REAL,
                direction TEXT DEFAULT 'below',
                triggered INTEGER DEFAULT 0,
                created_at DATETIME,
                FOREIGN KEY(product_id) REFERENCES products(product_id))''')
            self.conn.commit()
        except Exception as e:
            logger.error(f"[DB ERROR] _create_alerts_table: {e}")

    def add_alert(self, product_id, user_id, guild_id, channel_id, target_price, direction='below'):
        try:
            self._create_alerts_table()
            now = datetime.now().isoformat()
            self.cursor.execute('''INSERT INTO alerts 
                (product_id, user_id, guild_id, channel_id, target_price, direction, triggered, created_at)
                VALUES (?,?,?,?,?,?,0,?)''',
                (str(product_id), str(user_id), str(guild_id), str(channel_id),
                 float(target_price), str(direction), now))
            self.conn.commit()
            return self.cursor.lastrowid
        except Exception as e:
            logger.error(f"[DB ERROR] add_alert: {e}")
            return None

    def get_user_alerts(self, user_id):
        try:
            self._create_alerts_table()
            self.cursor.execute(
                "SELECT a.*, p.name as product_name, p.current_price FROM alerts a LEFT JOIN products p ON a.product_id = p.product_id WHERE a.user_id = ? AND a.triggered = 0 ORDER BY a.created_at DESC",
                (str(user_id),))
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_user_alerts: {e}")
            return []

    def delete_alert(self, alert_id, user_id):
        try:
            self._create_alerts_table()
            self.cursor.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (int(alert_id), str(user_id)))
            self.conn.commit()
            return self.cursor.rowcount > 0
        except Exception as e:
            logger.error(f"[DB ERROR] delete_alert: {e}")
            return False

    def get_active_alerts(self):
        try:
            self._create_alerts_table()
            self.cursor.execute(
                "SELECT a.*, p.name as product_name, p.current_price, p.guild_id as prod_guild_id FROM alerts a LEFT JOIN products p ON a.product_id = p.product_id WHERE a.triggered = 0")
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_active_alerts: {e}")
            return []

    def trigger_alert(self, alert_id):
        try:
            self._create_alerts_table()
            self.cursor.execute("UPDATE alerts SET triggered = 1 WHERE id = ?", (int(alert_id),))
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] trigger_alert: {e}")
            return False

    # ===== BİLDİRİM TERCİHLERİ =====
    def _create_prefs_table(self):
        try:
            self.cursor.execute('''CREATE TABLE IF NOT EXISTS user_preferences (
                user_id TEXT,
                guild_id TEXT,
                notify_channel_id TEXT DEFAULT '',
                notify_on_drop INTEGER DEFAULT 1,
                notify_on_rise INTEGER DEFAULT 1,
                notify_threshold REAL DEFAULT 5.0,
                PRIMARY KEY(user_id, guild_id))''')
            self.conn.commit()
        except Exception as e:
            logger.error(f"[DB ERROR] _create_prefs_table: {e}")

    def get_user_preferences(self, user_id, guild_id):
        try:
            self._create_prefs_table()
            self.cursor.execute(
                "SELECT * FROM user_preferences WHERE user_id = ? AND guild_id = ?",
                (str(user_id), str(guild_id)))
            colnames = [d[0] for d in self.cursor.description]
            row = self.cursor.fetchone()
            return dict(zip(colnames, row)) if row else {
                'user_id': user_id, 'guild_id': guild_id,
                'notify_channel_id': '', 'notify_on_drop': 1,
                'notify_on_rise': 1, 'notify_threshold': 5.0
            }
        except Exception as e:
            logger.error(f"[DB ERROR] get_user_preferences: {e}")
            return None

    def set_user_preferences(self, user_id, guild_id, channel_id=None, on_drop=None, on_rise=None, threshold=None):
        try:
            self._create_prefs_table()
            current = self.get_user_preferences(user_id, guild_id)
            if not current:
                self.cursor.execute(
                    "INSERT INTO user_preferences (user_id, guild_id, notify_channel_id, notify_on_drop, notify_on_rise, notify_threshold) VALUES (?,?,?,?,?,?)",
                    (str(user_id), str(guild_id),
                     str(channel_id) if channel_id is not None else '',
                     int(on_drop) if on_drop is not None else 1,
                     int(on_rise) if on_rise is not None else 1,
                     float(threshold) if threshold is not None else 5.0))
            else:
                updates = []
                params = []
                if channel_id is not None:
                    updates.append("notify_channel_id = ?")
                    params.append(str(channel_id))
                if on_drop is not None:
                    updates.append("notify_on_drop = ?")
                    params.append(int(on_drop))
                if on_rise is not None:
                    updates.append("notify_on_rise = ?")
                    params.append(int(on_rise))
                if threshold is not None:
                    updates.append("notify_threshold = ?")
                    params.append(float(threshold))
                if updates:
                    params.extend([str(user_id), str(guild_id)])
                    self.cursor.execute(
                        f"UPDATE user_preferences SET {', '.join(updates)} WHERE user_id = ? AND guild_id = ?",
                        params)
            self.conn.commit()
            return True
        except Exception as e:
            logger.error(f"[DB ERROR] set_user_preferences: {e}")
            return False

    # ===== SUNUCU İSTATİSTİKLERİ =====
    def get_guild_stats(self, guild_id):
        try:
            stats = {"total_products": 0, "unique_users": 0, "total_savings": 0,
                     "top_products": [], "recent_products": [], "price_drops": 0}
            self.cursor.execute(
                "SELECT COUNT(*) FROM products WHERE guild_id = ?", (str(guild_id),))
            stats["total_products"] = self.cursor.fetchone()[0]

            self.cursor.execute(
                "SELECT COUNT(DISTINCT user_id) FROM products WHERE guild_id = ?", (str(guild_id),))
            stats["unique_users"] = self.cursor.fetchone()[0]

            self.cursor.execute(
                """SELECT SUM(original_price - current_price) FROM products 
                   WHERE guild_id = ? AND original_price > current_price AND original_price > 0""",
                (str(guild_id),))
            row = self.cursor.fetchone()
            stats["total_savings"] = row[0] if row and row[0] else 0

            self.cursor.execute(
                """SELECT name, current_price, original_price, image_url, product_id, user_id, username
                   FROM products WHERE guild_id = ? ORDER BY current_price DESC LIMIT 5""",
                (str(guild_id),))
            colnames = [d[0] for d in self.cursor.description]
            stats["top_products"] = [dict(zip(colnames, r)) for r in self.cursor.fetchall()]

            self.cursor.execute(
                """SELECT name, current_price, original_price, image_url, product_id, last_checked
                   FROM products WHERE guild_id = ? ORDER BY last_checked DESC LIMIT 5""",
                (str(guild_id),))
            colnames = [d[0] for d in self.cursor.description]
            stats["recent_products"] = [dict(zip(colnames, r)) for r in self.cursor.fetchall()]

            self.cursor.execute(
                "SELECT COUNT(*) FROM products WHERE guild_id = ? AND current_price < original_price AND original_price > 0",
                (str(guild_id),))
            stats["price_drops"] = self.cursor.fetchone()[0]

            return stats
        except Exception as e:
            logger.error(f"[DB ERROR] get_guild_stats: {e}")
            return {}

    def get_guild_compare(self, guild_id):
        try:
            self.cursor.execute(
                """SELECT product_id, name, current_price, original_price, image_url, username, user_id,
                   CASE WHEN original_price > 0 THEN ROUND((original_price - current_price) * 100.0 / original_price, 1) ELSE 0 END as discount_pct
                   FROM products WHERE guild_id = ? ORDER BY discount_pct DESC""",
                (str(guild_id),))
            colnames = [d[0] for d in self.cursor.description]
            return [dict(zip(colnames, r)) for r in self.cursor.fetchall()]
        except Exception as e:
            logger.error(f"[DB ERROR] get_guild_compare: {e}")
            return []

    def close(self):
        self.conn.close()
