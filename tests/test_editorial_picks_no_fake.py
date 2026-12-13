"""'Almadan Seçti' asla sabit/uydurma fiyat göstermez: editorial_picks
tablosu boşsa gerçek önbellek (product_cache) verisi, o da yoksa boş liste
(ön yüz bloğu gizler)."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

import app.cache as cache
import app.main as main

client = TestClient(main.app)


def test_no_supabase_returns_empty(monkeypatch):
    monkeypatch.setattr(main, "supabase_enabled", lambda: False)
    monkeypatch.setattr(cache, "_enabled", lambda: False)
    r = client.get("/api/editorial-picks")
    assert r.status_code == 200 and r.json() == {"picks": []}


def test_source_has_no_hardcoded_price_list():
    import inspect
    src = inspect.getsource(main.editorial_picks)
    assert "51499" not in src and "curated_picks" not in src


class _Resp:
    def __init__(self, data, ok=True):
        self._d, self.ok = data, ok

    def json(self):
        return self._d


def test_falls_back_to_recent_verified_offers(monkeypatch):
    fresh = (datetime.now(timezone.utc) + timedelta(hours=cache.CACHE_TTL_HOURS - 1)).isoformat()
    stale = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    rows = [
        {"query": "iphone 15", "expires_at": fresh, "products": [
            {"source": "amazon", "price": 52000.0}, {"source": "n11", "price": 50999.0},
            {"source": "pazarama", "price": 49000.0, "extra_info": {"out_of_stock": True}}]},
        {"query": "tek magaza", "expires_at": fresh, "products": [{"source": "n11", "price": 10.0}]},
        {"query": "eski kayit", "expires_at": stale, "products": [
            {"source": "a", "price": 1.0}, {"source": "b", "price": 2.0}]},
    ]
    monkeypatch.setattr(main, "supabase_enabled", lambda: True)
    monkeypatch.setattr(cache, "_enabled", lambda: True)

    def fake_get(url, *a, **k):
        return _Resp([]) if "editorial_picks" in url else _Resp(rows)

    monkeypatch.setattr(main.requests, "get", fake_get)
    monkeypatch.setattr(cache.requests, "get", fake_get)
    picks = client.get("/api/editorial-picks").json()["picks"]
    assert len(picks) == 1, picks                       # tek mağaza + bayat elendi
    p = picks[0]
    assert p["price"] == 50999.0 and p["source"] == "n11"  # stokta olmayan 49000 değil
    assert p["search_query"] == "iphone 15" and "2 mağaza" in p["note"]
