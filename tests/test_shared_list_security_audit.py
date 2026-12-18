"""Audit #77: ortak liste paylaşım güvenliği."""
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main


def _client(monkeypatch, store, limiter=None):
    monkeypatch.setattr(main, "load_db", lambda: store)
    monkeypatch.setattr(main, "save_db", lambda db: None)
    import app.security as sec
    monkeypatch.setattr(sec, "check_rate_limit", limiter or (lambda *a, **k: None))
    c = TestClient(main.app)
    c.get("/health")
    return c


def _hdr(c):
    return {"X-CSRF-Token": c.cookies.get("csrf_token") or ""}


def test_new_list_ids_are_long_and_unpredictable(monkeypatch):
    store = {"shared_lists": {}}
    c = _client(monkeypatch, store)
    ids = set()
    for _ in range(5):
        r = c.post("/api/lists", json={"items": [{"name": "Süt"}]}, headers=_hdr(c))
        assert r.status_code == 200, r.text
        ids.add(r.json()["id"])
    assert len(ids) == 5
    assert all(len(i) >= 16 for i in ids)


def test_legacy_short_ids_still_readable(monkeypatch):
    store = {"shared_lists": {"abc123": {"items": [{"name": "Ekmek"}], "version": 1}}}
    c = _client(monkeypatch, store)
    r = c.get("/api/lists/abc123")
    assert r.status_code == 200 and r.json()["items"][0]["name"] == "Ekmek"


def test_missing_ids_hit_strict_limit(monkeypatch):
    calls = []

    def limiter(request, bucket, limit, window_seconds):
        calls.append(bucket)
        if bucket == "shared_list_miss" and calls.count(bucket) > 3:
            raise HTTPException(status_code=429, detail="Çok fazla deneme")

    c = _client(monkeypatch, {"shared_lists": {}}, limiter)
    codes = [c.get(f"/api/lists/zz{i:04d}").status_code for i in range(5)]
    assert codes[:3] == [404, 404, 404] and codes[-1] == 429


def test_oversized_payload_rejected(monkeypatch):
    c = _client(monkeypatch, {"shared_lists": {}})
    r = c.post("/api/lists", json={"items": [{"name": "x"}] * 301}, headers=_hdr(c))
    assert r.status_code == 422
    r = c.post("/api/lists", json={"items": [{"name": "x" * 500}]}, headers=_hdr(c))
    assert r.status_code == 422
