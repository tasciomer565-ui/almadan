"""Audit #74: ücretli/dışa giden uçlarda hız sınırı."""
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main


def _client(monkeypatch, blocked_bucket):
    import app.security as sec

    def limiter(request, bucket, limit, window_seconds):
        if bucket == blocked_bucket:
            raise HTTPException(status_code=429, detail="Çok fazla istek")

    monkeypatch.setattr(sec, "check_rate_limit", limiter)
    c = TestClient(main.app)
    c.get("/health")
    return c, {"X-CSRF-Token": c.cookies.get("csrf_token") or ""}


def test_parse_url_is_rate_limited(monkeypatch):
    c, h = _client(monkeypatch, "parse_url")
    assert c.post("/parse-url", json={"url": "https://example.com/p"}, headers=h).status_code == 429


def test_ocr_receipt_is_rate_limited(monkeypatch):
    c, h = _client(monkeypatch, "ocr_receipt")
    assert c.post("/api/ocr/receipt", json={"image_base64": "grocery"}, headers=h).status_code == 429


def test_ocr_receipt_daily_quota(monkeypatch):
    c, h = _client(monkeypatch, "ocr_receipt_daily")
    assert c.post("/api/ocr/receipt", json={"image_base64": "grocery"}, headers=h).status_code == 429


def test_ocr_image_size_capped(monkeypatch):
    c, h = _client(monkeypatch, "none")
    r = c.post("/api/ocr/receipt", json={"image_base64": "a" * 12_000_001}, headers=h)
    assert r.status_code == 422
