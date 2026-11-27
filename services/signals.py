"""Ortak skor yardimcilari: median, yuzdelik, sinirlandirma, Bayes."""
import math


def clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def median(values):
    data = sorted(float(v) for v in values if v is not None)
    if not data:
        return 0.0
    mid = len(data) // 2
    if len(data) % 2:
        return data[mid]
    return (data[mid - 1] + data[mid]) / 2


def percentile_rank(value, series):
    """value'nun seri icindeki yuzdelik sirasi (0..100)."""
    data = sorted(float(v) for v in series if v is not None)
    if not data:
        return 50.0
    below = sum(1 for v in data if v < value)
    return round(below / len(data) * 100, 1)


def std_ratio(values):
    """Standart sapma / median (volatilite gostergesi)."""
    data = [float(v) for v in values if v is not None]
    if len(data) < 2:
        return 0.0
    m = sum(data) / len(data)
    var = sum((v - m) ** 2 for v in data) / len(data)
    med = median(data) or 1.0
    return math.sqrt(var) / med


def bayes_rating(sum_ratings, count, category_mean, prior=20.0):
    if count <= 0:
        return category_mean
    return (prior * category_mean + sum_ratings) / (prior + count)