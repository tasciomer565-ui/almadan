"""Mağaza devre kesici (audit #68)."""
import app.store_health as sh


def setup_function(_):
    sh.reset_for_tests()


def search_boom(q):
    raise RuntimeError("blocked")


def search_empty_direct(q):
    return []


def search_ok(q):
    return [{"title": "x", "price": 1}]


def test_breaker_opens_after_failures(monkeypatch):
    monkeypatch.setattr(sh, "STORE_FAIL_LIMIT", 2)
    calls = []

    def search_counted(q):
        calls.append(q)
        raise RuntimeError("x")
    for _ in range(5):
        assert sh.guarded_call(search_counted, "q") == []
    assert len(calls) == 2
    assert "counted" in sh.snapshot()["in_cooldown"]


def test_breaker_opens_after_repeated_empty(monkeypatch):
    monkeypatch.setattr(sh, "STORE_EMPTY_LIMIT", 3)
    for _ in range(3):
        sh.guarded_call(search_empty_direct, "q")
    assert not sh.is_available("empty")


def test_success_resets_and_tuple_results():
    assert sh.guarded_call(search_ok, "q") == [{"title": "x", "price": 1}]
    assert sh.guarded_call(lambda q: ([{"a": 1}], "q"), "q") == ([{"a": 1}], "q")
    snap = sh.snapshot()["stores"]["ok"]
    assert snap["ok"] == 1 and snap["available"]


def test_health_endpoint_requires_admin():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/api/v1/health/scrapers")
    assert r.status_code in (401, 403)
