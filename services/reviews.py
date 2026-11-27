"""Yorum anomalisi ve gerçek kullanıcı puanı."""
from services.signals import bayes_rating, clamp


def real_rating(listed_rating, sum_ratings, count, category_mean=4.0,
                duplicate_ratio=0.0, polarization=0.0):
    bayes = bayes_rating(float(sum_ratings or 0), int(count or 0), float(category_mean or 4.0))
    adjusted = bayes - 0.5 * float(polarization or 0)
    anomaly = clamp(float(duplicate_ratio or 0) * 100 + float(polarization or 0) * 100)
    return {
        "listed_rating": float(listed_rating or 0),
        "real_rating": round(max(0, min(5, adjusted)), 2),
        "anomaly_score": int(round(anomaly)),
        "duplicate_ratio": round(float(duplicate_ratio or 0), 3),
        "polarization": round(float(polarization or 0), 3),
        "note": "Topluluk sinyallerinden tahmini puan; resmi yorum verisi degildir.",
    }


def review_from_db(db, product_id):
    if not db or not product_id:
        return None
    row = db.get_review_anomaly(product_id) if hasattr(db, "get_review_anomaly") else None
    if not row:
        return None
    return real_rating(row.get("listed_rating"), row.get("real_rating", 0) * (row.get("sample_size") or 1),
                       row.get("sample_size"), duplicate_ratio=(row.get("duplicate_count") or 0) / max(1, row.get("sample_size") or 1),
                       polarization=row.get("polarization"))
