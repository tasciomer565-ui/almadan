"""Rekortmenler ve trend veri kalitesi (audit #10-#14)."""
import pytest

from app.price_history import _real_drop, balance_movers


def test_price_that_went_up_is_not_a_drop():
    # en yeni → en eski: şimdi 354, önce 225 → fiyat ARTMIŞ
    assert _real_drop([(354.0, "2026-12-10"), (225.0, "2026-12-01"), (868.0, "2026-11-01")]) is None


def test_real_drop_reports_previous_price_and_date():
    m = _real_drop([(799.0, "2026-12-12T10:00:00"), (799.0, "2026-12-11"), (999.0, "2026-12-05"), (1099.0, "2026-11-20")])
    assert m["previous_price"] == 999.0 and m["previous_at"] == "2026-12-05"
    assert m["change_pct"] == pytest.approx(20.0)


def test_not_at_record_low_is_skipped():
    assert _real_drop([(500.0, "d3"), (600.0, "d2"), (300.0, "d1")]) is None


def test_implausible_drop_is_skipped():
    assert _real_drop([(10.0, "d2"), (1000.0, "d1")]) is None


def test_balance_limits_luxury_and_store():
    movers = [{"source": "a", "last_price": 144950.0}] * 10 + [{"source": "b", "last_price": 100.0}] * 10
    out = balance_movers(movers, 24)
    assert sum(1 for m in out if m["last_price"] >= 20000) == 4
    assert sum(1 for m in out if m["source"] == "b") == 6


@pytest.mark.parametrize("term,ok", [
    ("1234567", False), ("1234567.htm", False), ("1234567.html", False),
    ("https://www.trendyol.com/x", False), ("a", False), ("aaaa", False), ("test", False),
    ("iphone 15", True), ("ruj", True), ("8 gb ram", True), ("süt", True),
])
def test_publishable_terms(term, ok):
    from app.main import is_publishable_search_term
    assert is_publishable_search_term(term) is ok


def test_normalize_search_term():
    from app.main import normalize_search_term
    assert normalize_search_term("8Gb  RAM") == normalize_search_term("8 GB ram") == "8 gb ram"
    assert normalize_search_term("İPHONE") == "iphone"


def test_trend_requires_two_distinct_visitors(tmp_path, monkeypatch):
    import json

    import app.main as m
    log = tmp_path / "data" / "user_activity_logs.jsonl"
    log.parent.mkdir()
    rows = [
        {"timestamp": "2026-12-01T10:00:00", "user_id": "u1", "event_type": "url_search", "payload": {"query": "ruj"}},
        {"timestamp": "2026-12-01T12:00:00", "user_id": "u2", "event_type": "url_search", "payload": {"query": "Ruj"}},
        {"timestamp": "2026-12-01T10:00:00", "user_id": "u1", "event_type": "url_search", "payload": {"query": "tekil arama"}},
        {"timestamp": "2026-12-01T10:00:00", "user_id": "u1", "event_type": "url_search", "payload": {"query": "1234567.htm"}},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    fake_main = tmp_path / "app" / "main.py"
    fake_main.parent.mkdir()
    fake_main.write_text("", encoding="utf-8")
    monkeypatch.setattr(m, "__file__", str(fake_main))
    terms = m._read_search_terms(min_distinct=2)
    assert [t.lower() for t, _ in terms] == ["ruj"]
    assert terms[0][1] == 2


def test_trend_and_records_pages_render(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as m
    import app.price_history as ph
    monkeypatch.setattr(m, "_read_search_terms", lambda **k: [("iphone 15", 5), ("airfryer", 4), ("süt", 3)])
    monkeypatch.setattr(ph, "get_biggest_movers", lambda limit=24: [
        {
            "title": "Test Ürün", "source": "n11", "last_price": 799.0, "previous_price": 999.0,
            "previous_at": "2026-12-05T10:00:00", "last_at": "2026-12-12T10:00:00", "change_pct": 20.0,
            "min_price": 799.0,
        },
        {
            "title": "Test Ürün 2", "source": "amazon", "last_price": 499.0, "previous_price": 599.0,
            "previous_at": "2026-12-05T10:00:00", "last_at": "2026-12-12T10:00:00", "change_pct": 16.7,
            "min_price": 499.0,
        },
        {
            "title": "Test Ürün 3", "source": "migros", "last_price": 99.0, "previous_price": 129.0,
            "previous_at": "2026-12-05T10:00:00", "last_at": "2026-12-12T10:00:00", "change_pct": 23.3,
            "min_price": 99.0,
        },
    ])
    c = TestClient(m.app)
    r = c.get("/trend")
    assert r.status_code == 200 and "/ara?q=iphone+15" in r.text and 'content="index, follow"' in r.text
    r = c.get("/rekortmenler")
    assert r.status_code == 200 and 'content="index, follow"' in r.text
    assert "Önceki fiyat" in r.text and "999,00" in r.text and "%20 düşüş" in r.text and "05.12.2026" in r.text


def test_weak_trend_and_records_are_noindex(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as m
    import app.price_history as ph
    monkeypatch.setattr(m, "_read_search_terms", lambda **k: [("iphone 15", 5), ("süt", 2)])
    monkeypatch.setattr(ph, "get_biggest_movers", lambda limit=24: [{
        "title": "Tek Ürün", "source": "n11", "last_price": 799.0, "previous_price": 999.0,
        "previous_at": "2026-12-05T10:00:00", "last_at": "2026-12-12T10:00:00", "change_pct": 20.0,
        "min_price": 799.0,
    }])
    c = TestClient(m.app)
    assert 'content="noindex, follow"' in c.get("/trend").text
    assert 'content="noindex, follow"' in c.get("/rekortmenler").text


def test_empty_trend_is_noindex(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as m
    monkeypatch.setattr(m, "_read_search_terms", lambda **k: [])
    r = TestClient(m.app).get("/trend")
    assert 'content="noindex, follow"' in r.text
