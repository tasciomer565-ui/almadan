"""Proxy kredi koruması (önbellek, günlük bütçe, host devre kesici)."""
import app.scraping_proxy as sp


def _setup(monkeypatch, provider):
    sp._reset_proxy_state_for_tests()
    monkeypatch.setattr(sp, "SCRAPINGDOG_KEY", "test-key")
    calls = {"provider": 0, "direct": 0}

    def fake_provider(url, render_js, timeout):
        calls["provider"] += 1
        return provider(url)

    def fake_direct(url, timeout):
        calls["direct"] += 1
        return "<html>direct</html>"
    monkeypatch.setattr(sp, "_provider_get", fake_provider)
    monkeypatch.setattr(sp, "_direct_get", fake_direct)
    return calls


def test_response_cache_avoids_second_credit(monkeypatch):
    calls = _setup(monkeypatch, lambda u: "<html>ok</html>")
    assert sp.proxy_get("https://www.a.com/s?q=1") == "<html>ok</html>"
    assert sp.proxy_get("https://www.a.com/s?q=1") == "<html>ok</html>"
    assert calls["provider"] == 1
    assert sp.proxy_stats()["credits_used_today"] == 1


def test_daily_budget_falls_back_to_direct(monkeypatch):
    calls = _setup(monkeypatch, lambda u: "<html>ok</html>")
    monkeypatch.setattr(sp, "PROXY_DAILY_CREDIT_BUDGET", 6)
    sp.proxy_get("https://www.a.com/1", render_js=True)   # 5 kredi
    sp.proxy_get("https://www.a.com/2", render_js=True)   # bütçe aşar → direct
    assert calls["provider"] == 1 and calls["direct"] == 1


def test_host_cooldown_after_failures(monkeypatch):
    calls = _setup(monkeypatch, lambda u: None)
    monkeypatch.setattr(sp, "PROXY_HOST_FAIL_LIMIT", 2)
    for i in range(4):
        sp.proxy_get(f"https://www.blocked.com/{i}")
    assert calls["provider"] == 2
    assert calls["direct"] == 2
    assert "www.blocked.com" in sp.proxy_stats()["hosts_in_cooldown"]


def test_budget_survives_restart_via_shared_counter(monkeypatch):
    """Bellek içi sayaç yeniden başlatmada sıfırlanır; paylaşılan (Redis)
    sayaç günün harcamasını korur ve bütçe aşılmaz."""
    import app.redis_cache as rc
    store = {}
    monkeypatch.setattr(rc, "rget_int", lambda k: store.get(k, 0))

    def fake_incr(k, n, ttl_seconds=0):
        store[k] = store.get(k, 0) + n
        return store[k]
    monkeypatch.setattr(rc, "rincrby", fake_incr)

    calls = _setup(monkeypatch, lambda u: "<html>ok</html>")
    monkeypatch.setattr(sp, "PROXY_DAILY_CREDIT_BUDGET", 6)
    sp.proxy_get("https://www.a.com/1", render_js=True)   # 5 kredi (paylaşılan sayaç 5)
    assert calls["provider"] == 1
    # "Yeniden başlatma": bellek içi durum sıfırlanır, Redis kalır
    sp._reset_proxy_state_for_tests()
    sp.proxy_get("https://www.a.com/2", render_js=True)   # 5+5 > 6 → direct
    assert calls["provider"] == 1 and calls["direct"] == 1
    assert sp.proxy_stats()["credits_used_today"] == 5
