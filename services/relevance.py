"""Arama sonuclarini sorguya gore puanlar ve ilgili/ilgisiz diye ayirir.

Yontem:
1) Turkce karakleri normalize et (ı->i, diyakritikleri kaldir).
2) Sorgu ve urun adi tokenlarini bol.
3) Kapsama (coverage) + tam ifade eslesmesi + marka eslesmesi ile puan uret.
4) Esik altindakiler "diger sonuclar" olarak ayrilir; silinmez.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List


def normalize(text: str) -> str:
    s = str(text or "").lower()
    s = s.replace("ı", "i").replace("İ", "i")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(text: str) -> List[str]:
    return [t for t in normalize(text).split() if len(t) > 1]


ACCESSORY_WORDS = ("kılıf", "kilif", "şarj", "sarj", "kablo", "kablosu", "kapak",
                   "koruyucu", "aksesuar", "stand", "tutucu", "powerbank",
                   "cage", "rig", "case", "holder", "mount", "tripod", "lens",
                   "screen", "filtre", "adapter", "adaptor", "nabız", "kordon",
                   "çanta", "canta", "kolçak", "yedek", "tamir",
                   "ikinci el", "yenilenmis", "yenilenmiş", "outlet", "sahis")


def score(query: str, item: Dict[str, Any]) -> float:
    q = normalize(query)
    name = normalize(item.get("name"))
    if not q or not name:
        return 0.0
    q_tokens = tokens(query)
    name_tokens = set(tokens(name))
    if not q_tokens:
        return 0.0
    hits = sum(1 for t in q_tokens if t in name_tokens or t in name)
    coverage = hits / len(q_tokens)
    exact = 1.0 if q in name else 0.0
    brand = normalize(item.get("brand") or "")
    brand_bonus = 0.1 if brand and brand in q else 0.0
    # Sorguda gecmeyen aksesuar kelimeleri urunu ana urunden ayirir (dusuk puan).
    accessory_penalty = 0.0
    if not any(w in q for w in ACCESSORY_WORDS):
        if any(w in name for w in ACCESSORY_WORDS):
            accessory_penalty = 0.35
    return round(max(0.0, min(1.0, coverage + 0.25 * exact + brand_bonus - accessory_penalty)), 3)


def apply(query: str, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Puana gore siralar, ilgili/ilgisiz bayragini ekler (silmez)."""
    scored = []
    for r in rows:
        s = score(query, r)
        r["relevance_score"] = s
        r["relevant"] = s >= 0.5
        scored.append(r)
    scored.sort(key=lambda r: (-float(r.get("relevance_score") or 0),
                               float(r.get("price") or r.get("current_price") or 0)))
    return scored
