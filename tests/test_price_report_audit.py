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
    client.get("/health")
    csrf = client.cookies.get("csrf_token") or ""
    return client.post("/api/v1/feedback/price-report", json=body,
                       headers={"X-CSRF-Token": csrf})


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


def _contact(client, body):
    client.get("/health")
    csrf = client.cookies.get("csrf_token") or ""
    return client.post("/api/v1/contact", json=body,
                       headers={"X-CSRF-Token": csrf})


def test_contact_form_stores_message(monkeypatch):
    store: dict = {}
    c = _client(monkeypatch, store)
    r = _contact(c, {"email": "a@b.co", "topic": "hata", "message": "Fiyat yanlış görünüyor"})
    assert r.status_code == 200, r.text
    assert store["contact_messages"][-1]["topic"] == "hata"


def test_contact_form_validation_and_honeypot(monkeypatch):
    store: dict = {}
    c = _client(monkeypatch, store)
    assert _contact(c, {"email": "kotu", "message": "yeterince uzun mesaj"}).status_code == 422
    assert _contact(c, {"email": "a@b.co", "message": "kısa"}).status_code == 422
    assert _contact(c, {"email": "a@b.co", "message": "bot mesajı uzun uzun", "website": "x"}).status_code == 200
    assert "contact_messages" not in store


def test_contact_page_has_real_form():
    from fastapi.testclient import TestClient
    html = TestClient(main.app).get("/iletisim").text
    assert 'id="contactForm"' in html and "/api/v1/contact" in html
