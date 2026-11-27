"""Satıcı risk skoru (0..100, yuksek = riskli)."""
from services.signals import clamp


def seller_risk(cancel_rate=0.0, stock_swing=0.0, complaint_score=0.0,
                late_ship_rate=0.0, sample_size=0):
    vals = [float(v or 0) for v in (cancel_rate, stock_swing, complaint_score, late_ship_rate)]
    raw = 0.35 * vals[0] + 0.25 * vals[1] + 0.20 * vals[2] + 0.20 * vals[3]
    score = clamp(raw * 100)
    if int(sample_size or 0) < 10:
        score *= 0.6
    return {
        "risk_score": int(round(score)),
        "level": "YUKSEK" if score >= 70 else ("ORTA" if score >= 40 else "DUSUK"),
        "weights": {"cancel": 35, "stock": 25, "complaint": 20, "shipping": 20},
        "sample_size": int(sample_size or 0),
    }


def risk_from_db(db, seller_key):
    if not db or not seller_key:
        return None
    row = db.get_seller_signal(seller_key) if hasattr(db, "get_seller_signal") else None
    if not row:
        return None
    return seller_risk(row.get("cancel_rate"), row.get("stock_swing"),
                       row.get("complaint_score"), row.get("late_ship_rate"),
                       row.get("sample_size"))
