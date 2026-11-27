"""Net sepet arbitraji, birim fiyat ve shrinkflation hesaplari."""
from services.signals import clamp


def net_cart(offers):
    """Teklifleri 'urun + kargo - kupon' net toplamina gore sirala.
    Sponsorlu teklifler ayri etiketlenir, siralama net tutara gore kalir.
    """
    out = []
    for o in offers or []:
        price = float(o.get("price") or 0)
        shipping = float(o.get("shipping_cost") or 0)
        coupon = float(o.get("coupon_discount") or 0)
        net = price + shipping - coupon
        out.append({
            "product_id": o.get("product_id"),
            "name": o.get("name"),
            "seller_key": o.get("seller_key"),
            "seller_name": o.get("seller_name"),
            "price": price,
            "shipping_cost": shipping,
            "coupon_discount": coupon,
            "coupon_code": o.get("coupon_code"),
            "net_total": round(net, 2),
            "sponsored": bool(o.get("sponsored")),
            "stock_qty": o.get("stock_qty"),
            "delivery_days": o.get("delivery_days"),
            "seller_score": o.get("seller_score"),
            "campaign_name": o.get("campaign_name"),
        })
    out.sort(key=lambda x: x["net_total"])
    for i, item in enumerate(out):
        item["rank"] = i + 1
    return out


def unit_price(price, pack_size, unit="adet"):
    """Birim maliyet: TL/kg, TL/adet vb."""
    try:
        size = float(pack_size or 0)
    except (TypeError, ValueError):
        return None
    if size <= 0:
        return None
    return round(float(price or 0) / size, 4), unit


def shrinkflation(current_pack, previous_pack, current_unit, previous_unit):
    """Gramaj/adet dususu + birim fiyat artisini tespit eder."""
    try:
        cur = float(current_pack or 0)
        prev = float(previous_pack or 0)
        cu = float(current_unit or 0)
        pu = float(previous_unit or 0)
    except (TypeError, ValueError):
        return {"flagged": False, "reason": "invalid_data"}
    if prev <= 0 or pu <= 0 or cur <= 0:
        return {"flagged": False, "reason": "missing_baseline"}
    shrink_pct = (prev - cur) / prev * 100
    unit_increase = (cu - pu) / pu * 100
    flagged = shrink_pct > 5 and unit_increase > 5
    return {
        "flagged": bool(flagged),
        "shrink_pct": round(shrink_pct, 2),
        "unit_increase_pct": round(unit_increase, 2),
        "score": int(round(clamp(shrink_pct * 4 + unit_increase * 2))),
    }

def parse_pack_size(name):
    """Urun adindan gramaj/adet ve birim cikarir (best-effort)."""
    import re
    text = str(name or "").lower().replace(",", ".")
    patterns = [
        (r"(\d+(?:\.\d+)?)\s*kg", "kg"),
        (r"(\d+(?:\.\d+)?)\s*gr(?:am)?", "kg"),
        (r"(\d+(?:\.\d+)?)\s*lt", "lt"),
        (r"(\d+(?:\.\d+)?)\s*adet", "adet"),
        (r"(\d+(?:\.\d+)?)\s*'li", "adet"),
        (r"(\d+(?:\.\d+)?)\s*gb", "gb"),
    ]
    for pat, unit in patterns:
        m = re.search(pat, text)
        if m:
            value = float(m.group(1))
            if unit == "kg" and "gr" in m.group(0):
                value = value / 1000
            return value, unit
    return None, None
