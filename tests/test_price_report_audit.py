"""Audit #64: yanlış fiyat bildirimi uç noktası."""
from fastapi.testclient import TestClient

from app import main


def _client(monkeypatch, store):
    monkeypatch.setattr(main, "load_db", lambda: store)
    monkeypatch.setattr(main, "save_db", lambda db: None)
    import app.security as sec
    monkeypatch.setattr(sec, "check_rate_limit", lambda *a, **k: None)
    return TestClient(main.app)


def _post(client, body):
    csrf = client.get("/health").cookies.get("csrf_token") or ""
    return client.post("/api/v1/feedback/price-report", json=body,
                       headers={"X-CSRF-Token": csrf, "X-Device-ID": "test-device-123"})


def test_price_report_is_stored_with_kind(monkeypatch):
    store: dict = {}
    c = _client(monkeypatch, store)
    r = _post(c, {"kind": "price", "shown_price": 12.5, "product_title": "X", "product_source": "migros"})
    assert r.status_code == 200, r.text
    e = store["wrong_match_feedback"][-1]
    assert e["kind"] == "price" and e["shown_price"] == 12.5


def test_invalid_kind_rejected(monkeypatch):
    c = _client(monkeypatch, {})
    assert _post(c, {"kind": "spam"}).status_code == 422
