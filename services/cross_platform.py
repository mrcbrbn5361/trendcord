"""Barkod/model eslesmeli coklu magaza fiyat karsilastirmasi."""


def compare_matches(matches, own_net_price=None, own_marketplace="trendyol"):
    """Eslesmeleri net fiyata gore sirala, en iyiyi isaretle."""
    rows = []
    for m in matches or []:
        try:
            price = float(m.get("net_price") or 0)
        except (TypeError, ValueError):
            price = 0.0
        rows.append({
            "marketplace": m.get("marketplace") or "?",
            "net_price": round(price, 2),
            "url": m.get("url") or "",
            "seller_name": m.get("seller_name") or "",
            "match_key": m.get("match_key") or "",
        })
    if own_net_price and own_net_price > 0:
        rows.append({
            "marketplace": own_marketplace,
            "net_price": round(float(own_net_price), 2),
            "url": "",
            "seller_name": "",
            "match_key": "own",
        })
    rows.sort(key=lambda x: x["net_price"])
    for i, r in enumerate(rows):
        r["rank"] = i + 1
        r["best"] = i == 0
    return rows
