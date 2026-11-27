"""Fiyat seffafligi: İndirim Doğruluk Skoru, al/zamanla, glitch tespiti."""
from services.signals import clamp, median, percentile_rank, std_ratio


def discount_score(prices_30, prices_90, prices_180, pre14_max,
                   campaign_price, duration_days=3, sample_count=0):
    """DAS (0..100) ve karar sinyali uretir. Saf fonksiyon."""
    base = median([median(prices_30), median(prices_90), median(prices_180)])
    if base <= 0:
        base = float(campaign_price or 0) or 1.0
    pre14 = float(pre14_max or base)
    markup_pct = max(0.0, (pre14 - base) / base * 100)

    volatility = std_ratio(prices_30 or prices_90 or prices_180)
    penalty_markup = min(40.0, markup_pct * 3)
    penalty_vol = min(20.0, volatility * 100)
    penalty_short = 10.0 if duration_days < 2 else 0.0
    penalty_fake = 15.0 if campaign_price and campaign_price >= pre14 * 0.95 else 0.0

    das = int(round(clamp(100 - penalty_markup - penalty_vol - penalty_short - penalty_fake)))
    if das >= 80:
        label = "GERCEK_INDIRIM"
    elif das >= 60:
        label = "DIKKATLI"
    else:
        label = "SISIRILMIS"

    return {
        "authenticity_score": das,
        "label": label,
        "base_price": round(base, 2),
        "markup_pct": round(markup_pct, 2),
        "volatility": round(volatility, 4),
        "penalties": {
            "markup": round(penalty_markup, 2),
            "volatility": round(penalty_vol, 2),
            "short_duration": penalty_short,
            "fake_discount": penalty_fake,
        },
        "confidence": round(min(1.0, (sample_count or 0) / 12), 2),
    }


def timing_signal(current_price, last180, discount_intervals, days_since_last_discount):
    """AL / BEKLE / NOTRAL sinyali ve guven."""
    p = percentile_rank(current_price, last180)
    intervals = [float(x) for x in (discount_intervals or []) if x]
    next_window = (median(intervals) - days_since_last_discount) if intervals else None
    if p <= 20:
        signal = "BUY"
    elif p >= 80 and next_window is not None and next_window <= 7:
        signal = "WAIT"
    else:
        signal = "NEUTRAL"
    return {
        "signal": signal,
        "percentile": p,
        "expected_discount_in_days": round(next_window, 1) if next_window is not None else None,
        "confidence": round(min(1.0, len(last180) / 30), 2),
    }


def detect_glitch(old_price, new_price, last7_prices, net_total=None):
    """Hata fiyat kosullarini kontrol eder."""
    old = float(old_price or 0)
    new = float(new_price or 0)
    if old <= 0 or new <= 0:
        return {"is_glitch": False, "reason": "invalid_price"}
    drop_pct = (old - new) / old * 100
    med7 = median(last7_prices)
    if drop_pct < 50:
        return {"is_glitch": False, "drop_pct": round(drop_pct, 2), "reason": "drop_below_50"}
    if med7 and new > med7 * 0.55:
        return {"is_glitch": False, "drop_pct": round(drop_pct, 2), "reason": "not_below_median"}
    if net_total and net_total < new * 0.9:
        return {"is_glitch": False, "drop_pct": round(drop_pct, 2), "reason": "explained_by_cart"}
    return {
        "is_glitch": True,
        "drop_pct": round(drop_pct, 2),
        "median_7d": round(med7, 2),
        "new_price": new,
    }

def timing_from_db(db, product_id):
    """DB fiyat gecmisinden al/zamanla sinyali uretir."""
    rows = db.get_product_price_history(product_id, limit=180) or []
    series = []
    discount_intervals = []
    last_discount_idx = None
    for i, r in enumerate(rows):
        try:
            v = float(r.get("price"))
        except (TypeError, ValueError):
            continue
        series.append(v)
        if i > 0 and rows[i - 1].get("price"):
            try:
                prev = float(rows[i - 1]["price"])
                if prev > 0 and (prev - v) / prev >= 0.05:
                    if last_discount_idx is not None:
                        discount_intervals.append(max(1, i - last_discount_idx))
                    last_discount_idx = i
            except (TypeError, ValueError):
                pass
    if not series:
        return None
    days_since = max(0, len(series) - 1 - last_discount_idx) if last_discount_idx is not None else 30
    return timing_signal(series[-1], series, discount_intervals, days_since)

def das_from_db(db, product_id, campaign_price=None, pre14_max=None, duration_days=3):
    """DB fiyat gecmisinden DAS hesaplar (bot komutlari icin)."""
    rows = db.get_product_price_history(product_id, limit=180) or []
    prices = []
    for r in rows:
        v = r.get("price") if isinstance(r, dict) else r
        try:
            prices.append(float(v))
        except (TypeError, ValueError):
            pass
    if not prices:
        return None
    campaign = campaign_price if campaign_price is not None else prices[-1]
    if pre14_max is None:
        pre14_max = max(prices[:14]) if len(prices) >= 14 else max(prices)
    result = discount_score(
        prices[-30:], prices[-90:], prices[-180:],
        pre14_max, campaign, duration_days=duration_days, sample_count=len(prices))
    result["campaign_price"] = campaign
    result["sample_count"] = len(prices)
    return result
