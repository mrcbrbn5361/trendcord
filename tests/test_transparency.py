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

def test_timing_from_db():
    import tempfile, os
    from database import Database
    from services.transparency import timing_from_db
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd); os.remove(path)
    db = Database(db_name=path)
    db.add_product({"product_id": "T1", "name": "Test", "url": "https://x/p-1", "current_price": 100}, "g", "u", "c")
    for price in [200, 200, 200, 200, 200, 200, 200, 100, 100, 100, 100]:
        db.update_product_price("T1", price)
    sig = timing_from_db(db, "T1")
    assert sig and sig["signal"] in ("BUY", "WAIT", "NEUTRAL")
    assert 0 <= sig["percentile"] <= 100
    db.close(); os.remove(path)


def test_glitch_vote_flow():
    import tempfile, os
    from database import Database
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd); os.remove(path)
    db = Database(db_name=path)
    eid = db.create_glitch_event("T1", 1000, 400, 60.0, 1000)
    assert eid
    db.vote_glitch(eid, "u1", 1)
    db.vote_glitch(eid, "u2", 1)
    db.vote_glitch(eid, "u3", 0)
    ev = next(e for e in db.list_glitch_events() if e["id"] == eid)
    assert ev["votes_for"] == 2 and ev["votes_against"] == 1
    db.close(); os.remove(path)
