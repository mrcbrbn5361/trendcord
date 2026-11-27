"""Saf seffaflik algoritmalari testleri."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from services.transparency import discount_score, timing_signal, detect_glitch
from services.signals import median, percentile_rank, clamp, bayes_rating


def test_discount_score_real_and_inflated():
    real = discount_score([100, 100, 100], [100, 100, 100], [100, 100, 100],
                          100, 80, duration_days=5, sample_count=30)
    assert real["authenticity_score"] >= 80
    assert real["label"] == "GERCEK_INDIRIM"

    inflated = discount_score([100, 100, 100], [100, 100, 100], [100, 100, 100],
                              130, 125, duration_days=1, sample_count=30)
    assert inflated["markup_pct"] == 30.0
    assert inflated["authenticity_score"] < 60
    assert inflated["label"] == "SISIRILMIS"


def test_timing_signal():
    series = [100, 110, 120, 130, 140, 150, 160, 170, 180, 190, 200]
    buy = timing_signal(100, series, [30, 30, 30], 25)
    assert buy["signal"] == "BUY"
    wait = timing_signal(200, series, [7, 7, 7], 2)
    assert wait["signal"] == "WAIT"


def test_glitch_detection():
    g = detect_glitch(1000, 400, [1000, 1000, 1000], net_total=400)
    assert g["is_glitch"] is True
    assert g["drop_pct"] == 60.0
    not_g = detect_glitch(1000, 900, [1000, 1000, 1000])
    assert not_g["is_glitch"] is False


def test_signal_helpers():
    assert median([1, 2, 3]) == 2
    assert percentile_rank(10, [1, 2, 3]) == 100.0
    assert clamp(150) == 100
    assert bayes_rating(38, 10, 4.0) < 4.5