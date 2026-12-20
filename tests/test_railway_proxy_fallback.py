"""Railway kısa devresi ve proxy fallback zinciri.

- Railway tek mağaza (ör. sadece Amazon) döndürürse modüler adaptörler
  (master_search) yine de çalışmalı ve sonuçlar birleşmeli.
- Railway >= 3 mağaza döndürürse yerel tarama atlanır.
- Engellenen istek PROXY_URL -> ScraperAPI (country_code=tr) -> ScrapingBee/Dog
  sırasıyla, zaman bütçesi içinde yeniden denenir.
"""
from __future__ import annotations

import pytest

from app import comparator
import app.search_orchestrator as orchestrator
import app.scraping_proxy as scraping_proxy
from app.adapters import http_client
from app.adapters.http_client import FetchEngine, store_scan_timeouts


def _p(store: str, n: int = 1) -> dict:
    return {"source": store, "title": f"Apple iPhone 17 256 GB {store}",
            "price": 80000 + n, "url": f"https://{store}.example/p/{n}"}


@pytest.fixture
def search_env(monkeypatch):
    calls = {"master": 0}
    monkeypatch.setattr(comparator, "_fresh_multi_store_cache", lambda q: None)
    monkeypatch.setattr(comparator, "postprocess_search_products", lambda q, prods: prods)

    async def fake_master(query, **kw):
        calls["master"] += 1
        return [_p("n11"), _p("mediamarkt"), _p("vatanbilgisayar"), _p("amazon")]

    monkeypatch.setattr(orchestrator, "master_search", fake_master)
    return calls


def test_single_store_railway_does_not_bypass_adapters(search_env, monkeypatch):
    monkeypatch.setattr(comparator, "_call_railway_scraper",
                        lambda q, c: [_p("amazon"), _p("amazon", 2)])
    res = comparator.search_products_by_name("iPhone 17")
    assert search_env["master"] == 1
    stores = {p["source"] for p in res}
    assert {"n11", "mediamarkt", "vatanbilgisayar", "amazon"} <= stores
    # Railway'in getirdiği, yerelde olmayan Amazon ürünü kaybolmaz; aynı URL tekrarlanmaz
    urls = [p["url"] for p in res]
    assert "https://amazon.example/p/2" in urls
    assert len(urls) == len(set(urls))


def test_two_store_railway_still_runs_adapters(search_env, monkeypatch):
    monkeypatch.setattr(comparator, "_call_railway_scraper",
                        lambda q, c: [_p("amazon"), _p("karaca")])
    comparator.search_products_by_name("iPhone 17")
    assert search_env["master"] == 1


def test_multi_store_railway_is_accepted(search_env, monkeypatch):
    railway = [_p("amazon"), _p("n11"), _p("pazarama")]
    monkeypatch.setattr(comparator, "_call_railway_scraper", lambda q, c: railway)
    res = comparator.search_products_by_name("iPhone 17")
    assert search_env["master"] == 0
    assert res == railway


def test_no_railway_runs_adapters(search_env, monkeypatch):
    monkeypatch.setattr(comparator, "_call_railway_scraper", lambda q, c: None)
    res = comparator.search_products_by_name("iPhone 17")
    assert search_env["master"] == 1
    assert len({p["source"] for p in res}) == 4


# ── Proxy zinciri ────────────────────────────────────────────────────────


class _Resp:
    def __init__(self, status: int, text: str):
        self.status_code = status
        self.text = text
        self.ok = 200 <= status < 300

    def json(self):
        import json
        return json.loads(self.text)


GOOD_HTML = "<html><body>" + ("<div class='product'>iPhone 17</div>" * 50) + "</body></html>"


@pytest.fixture
def no_env_proxy(monkeypatch):
    for k in ("PROXY_URL", "SCRAPER_API_KEY", "ZENROWS_API_KEY",
              "PROXY_FETCH_TIMEOUT", "FETCH_TOTAL_BUDGET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(scraping_proxy, "proxy_enabled", lambda: False)


def _record_requests(monkeypatch, responder):
    log: list[dict] = []

    def fake_get(url, headers=None, params=None, proxies=None, timeout=None, **kw):
        entry = {"url": url, "params": params or {}, "proxies": proxies, "timeout": timeout}
        log.append(entry)
        return responder(entry, len(log))

    monkeypatch.setattr(http_client.requests, "get", fake_get)
    return log


def test_blocked_store_falls_through_proxy_url_then_scraperapi_tr(no_env_proxy, monkeypatch):
    monkeypatch.setenv("PROXY_URL", "http://user:pass@proxy.example:8000")
    monkeypatch.setenv("SCRAPER_API_KEY", "test-key")

    def responder(e, i):
        if "api.scraperapi.com" in e["url"]:
            return _Resp(200, GOOD_HTML)
        return _Resp(403, "Forbidden")  # doğrudan + PROXY_URL engelli

    log = _record_requests(monkeypatch, responder)
    res = FetchEngine(min_host_interval=0, jitter_max=0).fetch(
        "https://www.n11.com/arama?q=iphone+17", store="n11")

    assert res.ok and res.strategy == "scraperapi"
    kinds = ["scraperapi" if "scraperapi" in e["url"] else ("proxy" if e["proxies"] else "direct")
             for e in log]
    # 403'te bir kez sade başlıklarla doğrudan tekrar denenir (WAF), sonra proxy zinciri
    order = [k for i, k in enumerate(kinds) if i == 0 or kinds[i - 1] != k]
    assert order == ["direct", "proxy", "scraperapi"]
    sa = log[-1]
    assert sa["params"]["country_code"] == "tr"
    assert sa["params"]["url"] == "https://www.n11.com/arama?q=iphone+17"
    assert sa["timeout"] <= 10.0  # Vercel maxDuration=60 içinde makul


def test_scrapingbee_tier_used_when_others_fail(no_env_proxy, monkeypatch):
    monkeypatch.setenv("SCRAPER_API_KEY", "test-key")
    monkeypatch.setattr(scraping_proxy, "proxy_enabled", lambda: True)
    seen = {}

    def fake_proxy_get(url, render_js=False, timeout=10):
        seen["timeout"] = timeout
        return GOOD_HTML

    monkeypatch.setattr(scraping_proxy, "proxy_get", fake_proxy_get)
    _record_requests(monkeypatch, lambda e, i: _Resp(429 if i == 1 else 500, "x"))
    res = FetchEngine(min_host_interval=0, jitter_max=0).fetch(
        "https://www.mediamarkt.com.tr/tr/search.html?query=iphone", store="mediamarkt", retries=0)
    assert res.ok and res.strategy == "scraping_proxy"
    assert 2 <= seen["timeout"] <= 10


def test_empty_200_body_triggers_proxy(no_env_proxy, monkeypatch):
    monkeypatch.setenv("SCRAPER_API_KEY", "test-key")
    log = _record_requests(
        monkeypatch,
        lambda e, i: _Resp(200, GOOD_HTML) if "scraperapi" in e["url"] else _Resp(200, "   "),
    )
    res = FetchEngine(min_host_interval=0, jitter_max=0).fetch(
        "https://www.vatanbilgisayar.com/arama/iphone/", store="vatanbilgisayar")
    assert res.ok and res.strategy == "scraperapi"
    assert len(log) == 2


def test_proxy_chain_respects_total_budget(no_env_proxy, monkeypatch):
    monkeypatch.setenv("PROXY_URL", "http://proxy.example:8000")
    monkeypatch.setenv("SCRAPER_API_KEY", "test-key")
    engine = FetchEngine(min_host_interval=0, jitter_max=0)
    log = _record_requests(monkeypatch, lambda e, i: _Resp(403, ""))
    import time
    # Bütçe neredeyse bitmiş: hiçbir proxy katmanı denenmemeli
    res = engine._fetch_via_proxy_chain(
        "https://www.pazarama.com/arama?q=x", store="pazarama", headers={},
        timeout=4.5, allow_js_render=True, deadline=time.monotonic() + 1.0)
    assert res is None and log == []


def test_store_scan_timeouts_expand_only_with_proxy(no_env_proxy, monkeypatch):
    assert store_scan_timeouts() == (5.0, 9.5)
    monkeypatch.setenv("SCRAPER_API_KEY", "test-key")
    per_store, total = store_scan_timeouts()
    assert per_store > 10.0  # ScraperAPI yanıtı (≤10 sn) kesilmemeli
    assert total > per_store
    assert total < 16.0  # master_search dış sınırı (16 sn) içinde
