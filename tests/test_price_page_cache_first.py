"""/fiyat/{slug}: once product_cache, eskiyse arka planda tazeleme."""
import time
from unittest import mock

from fastapi.testclient import TestClient

import app.cache as cache
import app.comparator as comparator
import app.main as main

client = TestClient(main.app)
SLUG = "nohut"


def _products():
    return [
        {"title": f"Nohut Koçbaşı {i} kg", "price": 40 + i * 10, "source": s,
         "url": f"https://x/{i}", "image_url": ""}
        for i, s in enumerate(["sokmarket", "migros", "carrefoursa", "a101", "sokmarket"])
    ]


def _get(latest, live, railway=None):
    """latest: cache_get_latest donusu ((urunler, taze_mi, yas_saat) ya da None)."""
    main._PRICE_PAGE_HTML_CACHE.clear()
    main._PRICE_REFRESH_LAST.clear()
    with mock.patch.object(cache, "_enabled", return_value=True), \
         mock.patch.object(cache, "cache_get_latest", return_value=latest), \
         mock.patch.object(cache, "cache_set") as cache_set, \
         mock.patch.object(comparator, "_call_railway_scraper", return_value=railway), \
         mock.patch.object(comparator, "search_products_by_name", return_value=live) as live_search:
        resp = client.get(f"/fiyat/{SLUG}")
        for _ in range(50):  # arka plan tazelemesinin bitmesini bekle
            if not main._PRICE_REFRESH_INFLIGHT:
                break
            time.sleep(0.02)
        return resp, live_search.call_count, cache_set.call_count


def test_fresh_cache_skips_live_scrape():
    resp, calls, _ = _get((_products(), True, 0.2), _products())
    assert resp.status_code == 200
    assert calls == 0
    assert "önce güncellendi" not in resp.text
    assert resp.headers["X-Price-Source"].startswith("cache-fresh")


def test_stale_cache_renders_and_refreshes_in_background():
    resp, _, writes = _get((_products(), False, 7.4), _products(), railway=_products())
    assert resp.status_code == 200
    assert "Fiyatlar 7 saat önce güncellendi, yenileniyor." in resp.text
    # Railway sonucu arka planda cache'e bu tarafta yazilir
    assert writes == 1
    assert SLUG not in main._PRICE_PAGE_HTML_CACHE


def test_fresh_cache_older_than_an_hour_shows_update_time_without_refresh():
    resp, calls, writes = _get((_products(), True, 20.0), _products(), railway=_products())
    assert "Fiyatlar 20 saat önce güncellendi." in resp.text
    assert "yenileniyor" not in resp.text
    assert calls == 0 and writes == 0
    assert SLUG in main._PRICE_PAGE_HTML_CACHE


def test_stale_age_in_days():
    resp, _, _ = _get((_products(), False, 50.0), _products(), railway=_products())
    # 24 saatten eski veri belirgin uyarıyla gösterilir (audit #20).
    assert "Bu fiyatlar 2 gün önce kontrol edildi" in resp.text
    assert "bp-stale-warning" in resp.text


def test_stale_refresh_without_railway_does_not_run_local_search():
    # Yerel tam arama arka plan thread'inde canlida dakikalarca takiliyordu
    _, calls, writes = _get((_products(), False, 7.0), _products(), railway=None)
    assert calls == 0
    assert writes == 0
    assert main._PRICE_REFRESH_LAST[SLUG].startswith("railway:sonuc-yok")


def test_stale_refresh_does_not_overwrite_with_fewer_stores():
    # Railway su an cogu terimde sadece Amazon donuyor; 4 magazali eski kayit
    # tek magazali taze sonucla ezilmemeli
    amazon_only = [dict(p, source="amazon") for p in _products()]
    _, _, writes = _get((_products(), False, 7.0), _products(), railway=amazon_only)
    assert writes == 0
    assert main._PRICE_REFRESH_LAST[SLUG].startswith("railway:az-magaza(1<=4)")


def test_no_cache_falls_back_to_live_scrape():
    resp, calls, _ = _get(None, _products())
    assert resp.status_code == 200
    assert calls == 1


def test_cache_disabled_is_reported_in_header():
    main._PRICE_PAGE_HTML_CACHE.clear()
    main._PRICE_REFRESH_LAST.clear()
    with mock.patch.object(cache, "_enabled", return_value=False), \
         mock.patch.object(comparator, "search_products_by_name", return_value=_products()):
        resp = client.get(f"/fiyat/{SLUG}")
    assert resp.headers["X-Price-Source"].startswith("cache-disabled")
    assert resp.headers["X-Price-Source"].endswith(";live")


def test_nothing_anywhere_is_404():
    resp, _, _ = _get(None, [])
    assert resp.status_code == 404


def test_slow_live_scrape_does_not_block_other_requests():
    """price_landing_page 'async def' iken canli tarama event loop'u kilitliyor,
    o sirada /health (ve robots.txt, sitemap) yanit veremiyordu."""
    import threading

    def slow_search(*_a, **_k):
        time.sleep(1.5)
        return _products()

    main._PRICE_PAGE_HTML_CACHE.clear()
    main._PRICE_REFRESH_LAST.clear()
    with TestClient(main.app) as shared, \
         mock.patch.object(cache, "_enabled", return_value=False), \
         mock.patch.object(comparator, "search_products_by_name", side_effect=slow_search):
        result = {}
        worker = threading.Thread(target=lambda: result.update(page=shared.get(f"/fiyat/{SLUG}")))
        worker.start()
        time.sleep(0.3)  # tarama basladi
        started = time.time()
        health = shared.get("/health")
        health_took = time.time() - started
        worker.join()
    assert health.status_code == 200
    assert health_took < 0.8, f"/health {health_took:.2f}s bekledi -- sunucu kilitli"
    assert result["page"].status_code == 200


def test_stale_refresh_does_not_rewrite_single_store_with_single_store():
    # Tek magazali kaydi tek magazali sonucla yenilemek, kaydi 6 saat "taze"
    # gosterip cok magazali isitma isini engelliyordu
    amazon_only = [dict(p, source="amazon") for p in _products()]
    _, _, writes = _get((amazon_only, False, 7.0), _products(), railway=amazon_only)
    assert writes == 0


def test_price_page_has_data_derived_sections_and_matching_faq_schema():
    import json, re
    resp, _, _ = _get((_products(), True, 0.2), _products())
    html = resp.text
    assert "Fiyat aralıklarına göre" in html
    assert "Mağazalara göre" in html and "<table" in html
    assert "Bütçene göre seçenekler" in html
    assert "En pahalı" in html
    # Gorunur SSS ile JSON-LD FAQPage ayni sorular
    visible = re.findall(r'<div class="bp-faq-item"><h3>([^<]+)</h3>', html)
    data = json.loads(re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.S).group(1))
    faq = next(n for n in data["@graph"] if n.get("@type") == "FAQPage")
    import html as _h
    assert [q["name"] for q in faq["mainEntity"]] == [_h.unescape(v) for v in visible]


def test_topic_cluster_links_parent_and_children():
    with mock.patch.object(main, "_indexable_price_slugs",
                           return_value={"supurge", "bosch-supurge", "mor-robot-supurge", "nohut"}):
        parent, children = main._price_cluster("süpürge", "supurge")
        assert parent is None and set(children) == {"bosch-supurge", "mor-robot-supurge"}
        assert main._price_cluster("bosch süpürge", "bosch-supurge") == ("supurge", [])
        assert "Tüm Süpürge Fiyatları" in main._price_cluster_html("bosch süpürge", "bosch-supurge")
        assert main._price_cluster_html("nohut", "nohut") == ""


def test_og_image_uses_cheapest_product_image_and_jsonld_availability():
    prods = _products()
    prods[0]["image_url"] = "https://img.example/nohut.jpg"  # en ucuz (40)
    prods[1]["image_url"] = "https://img.example/pahali.jpg"
    prods[1]["extra_info"] = {"out_of_stock": True}
    resp, _, _ = _get((prods, True, 0.2), prods)
    assert '<meta property="og:image" content="https://img.example/nohut.jpg">' in resp.text
    assert 'summary_large_image' in resp.text
    assert "https://schema.org/OutOfStock" in resp.text


def test_og_image_falls_back_to_icon():
    resp, _, _ = _get((_products(), True, 0.2), _products())
    assert "static/icon-512.png" in resp.text


def test_unknown_price_slug_returns_branded_404():
    from fastapi.testclient import TestClient
    from app import main
    r = TestClient(main.app).get("/fiyat/bu-terim-kesinlikle-yok-xyz", headers={"host": "www.almadan.app"})
    assert r.status_code == 404
    assert "Bu sayfayı bulamadık" in r.text and "<title>" in r.text


def test_price_page_cache_header_has_swr():
    from app import main
    assert "stale-while-revalidate" in main._PRICE_PAGE_CACHE_HEADERS["Cache-Control"]
