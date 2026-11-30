"""8 magazanin public kampanya/kupon/indirim gunu verisi.

Kaynaklar: reverse-api-engineer (public promo API'leri), REA DOM/network kaniti
ve Playwright ile cekilen kampanya sayfalari. Veri untrusted icerik olarak ele
alinir; sadece gosterim icin kullanilir.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional


@lru_cache(maxsize=1)
def load_campaigns() -> Dict[str, List[Dict[str, Any]]]:
    path = Path(__file__).resolve().parent / "data" / "campaigns.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: Dict[str, List[Dict[str, Any]]] = {}
    for site, items in (data or {}).items():
        clean = []
        seen = set()
        for it in items or []:
            if not isinstance(it, dict):
                continue
            title = str(it.get("title") or "").strip()
            if not title or title in seen:
                continue
            seen.add(title)
            clean.append({
                "site": site,
                "label": str(it.get("label") or site),
                "title": title[:120],
                "code": str(it.get("code") or "").upper(),
                "url": str(it.get("url") or ""),
                "type": str(it.get("type") or "campaign"),
                "discount": it.get("discount"),
                "start": it.get("start"),
                "end": it.get("end"),
            })
        out[site] = clean
    return out


def all_campaigns(site: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    data = load_campaigns()
    if site:
        return list(data.get(site, []))[:limit]
    rows = []
    for site_rows in data.values():
        rows.extend(site_rows)
    return rows[:limit]


def coupons(site: Optional[str] = None) -> List[Dict[str, Any]]:
    return [c for c in all_campaigns(site, 500) if c.get("code") or c.get("type") == "coupon"]


def attach_campaigns(site: str, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Urun kartlarina magaza geneli kampanya/kupon bilgisini ekler.

    Sadece acikca kupon veya genel firsat olarak isaretli kampanyalar eklenir;
    urune ozel olmayan/genel kampanyalar yaniltici sekilde urune baglanmaz.
    """
    promos = [c for c in load_campaigns().get(site, [])
              if c.get("code") or any(w in c.get("title", "").lower()
                                      for w in ("tüm fırsat", "günün fırsat", "kampanya"))]
    if not promos:
        return rows
    coupon = next((p for p in promos if p.get("code")), None)
    general = next((p for p in promos if not p.get("code")), None)
    for r in rows:
        if coupon and not r.get("coupon"):
            r["coupon"] = coupon["code"]
        if general and not r.get("campaign_name"):
            r["campaign_name"] = general["title"]
    return rows
