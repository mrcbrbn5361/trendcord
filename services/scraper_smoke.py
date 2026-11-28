"""Adapter smoke test runner.

Amaç: adaptörleri kategoriye uygun örnek sorgularla test edip sağlık kaydı üretmek.
Hedef siteleri yormamak için varsayılan olarak küçük batch ve gecikme kullanır.
"""
from __future__ import annotations

import time
from typing import Any

DEFAULT_QUERIES = [
    "iphone 15", "samsung telefon", "laptop", "kulaklik", "airfryer",
    "sut", "elbise", "spor ayakkabi", "matkap", "masa",
]


def _pick_query(adapter_name: str) -> str:
    n = (adapter_name or "").lower()
    if any(x in n for x in ["bim", "a101", "sok", "migros", "carrefour", "market", "macro", "file", "hakmar", "mopas", "cagri", "happy"]):
        return "sut"
    if any(x in n for x in ["zara", "hm", "mango", "bershka", "pull", "defacto", "koton", "lcw", "mavi", "boyner", "vakko", "ipekyol", "twist", "adl"]):
        return "elbise"
    if any(x in n for x in ["nike", "adidas", "puma", "skechers", "flo", "decathlon", "columbia", "spor"]):
        return "spor ayakkabi"
    if any(x in n for x in ["bauhaus", "koctas", "tekzen", "praktiker"]):
        return "matkap"
    if any(x in n for x in ["ikea", "vivense", "bellona", "yatas", "matras"]):
        return "masa"
    if any(x in n for x in ["gratis", "watsons", "rossmann", "sephora", "eczane"]):
        return "sampuan"
    return "iphone 15"


def smoke_adapters(db, adapter_names: list[str] | None = None, limit: int = 20, delay: float = 1.5) -> dict[str, Any]:
    from services.marketplace import ADAPTERS

    names = adapter_names or list(ADAPTERS.keys())
    names = [n for n in names if n in ADAPTERS]
    names = names[: max(1, min(int(limit), 100))]
    results = []
    ok_count = 0
    for name in names:
        adapter = ADAPTERS[name]
        q = _pick_query(name)
        t0 = time.time()
        try:
            rows = adapter.search(q, limit=2) if hasattr(adapter, "search") else []
            ok = bool(rows)
            err = ""
        except Exception as e:
            rows = []
            ok = False
            err = str(e)[:300]
        ms = int((time.time() - t0) * 1000)
        if db and hasattr(db, "upsert_scraper_health"):
            try:
                db.upsert_scraper_health(name, ok=ok, ms=ms, error=err)
            except Exception:
                pass
        if ok:
            ok_count += 1
        results.append({
            "adapter": name,
            "query": q,
            "ok": ok,
            "count": len(rows),
            "ms": ms,
            "degraded": bool(getattr(adapter, "degraded", False)),
            "degraded_reason": str(getattr(adapter, "degraded_reason", "") or ""),
            "error": err,
            "sample_url": (rows[0].get("url") if rows else ""),
        })
        if delay > 0:
            time.sleep(delay)
    return {"tested": len(results), "ok": ok_count, "fail": len(results) - ok_count, "results": results}
