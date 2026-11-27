"""Kargo baraji ve kupon simulasyonu (kullanicinin takip listesi oncelikli)."""
from services.pricing import net_cart


def simulate_cart(items, target, coupon_rules=None, preferred_product_ids=None):
    """Mevcut sepetteki urunlerden net tutari ve kargo barajini hesaplar.

    items: [{product_id, name, price, shipping_cost, coupon_discount, sponsored}]
    target: kargo bedava esik degeri (TL)
    """
    offers = net_cart(items or [])
    current = round(sum(o["net_total"] for o in offers), 2)
    target = float(target or 0)
    missing = round(max(0, target - current), 2)

    preferred = set(preferred_product_ids or [])
    suggestions = []
    pool = [o for o in offers if o["product_id"] in preferred] if preferred else []
    # Havuz yoksa guvenilir bir oneri uretme; bos birak.
    for o in sorted(pool, key=lambda x: x["net_total"]):
        if o["net_total"] >= missing and missing > 0:
            suggestions.append(o)
            break
    return {
        "current_total": current,
        "free_shipping_target": target,
        "missing_for_free_shipping": missing,
        "free_shipping_reached": missing == 0 and target > 0,
        "suggested_product": suggestions[0] if suggestions else None,
        "offers": offers,
        "coupon_rules": coupon_rules or [],
    }
