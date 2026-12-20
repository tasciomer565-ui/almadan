"""Faz 1 regresyon testleri:
- Modüler mağaza adaptörleri (standart şema + fetchedAt + birim fiyat)
- FetchEngine (403/WAF tespiti, proxy fallback zinciri, sade başlık kurtarma)
- Cache kuralı: <2 mağaza kalıcı cache'e (Redis/Supabase) yazılmaz, 2+ mağaza 15-30 dk cache'lenir
- Ürün eşleştirme/gruplama (Türkçe/İngilizce renk + model kodu + EAN) ve aksesuar/kılıf filtresi
"""
from __future__ import annotations

from unittest import mock

import app.cache as cache
import app.comparator as comparator
from app.adapters.ciceksepeti import ciceksepeti_adapter
from app.adapters.gratis import gratis_adapter
from app.adapters.http_client import FetchEngine, detect_bot_block
from app.adapters.migros import migros_adapter
from app.product_matcher import group_matching_products, is_junk_or_unwanted_accessory


def test_migros_screens_json_converts_kurus_and_standard_schema():
    payload = {
        "successful": True,
        "data": {
            "searchInfo": {
                "storeProductInfos": [
                    {
                        "name": "Yudum Ayçiçek Yağı 5 L",
                        "sku": "04110087",
                        "prettyName": "yudum-aycicek-yagi-5-l-p-3eb707",
                        "regularPrice": 59995,
                        "shownPrice": 49995,
                        "discountRate": 17,
                        "status": "IN_SALE",
                        "brand": {"name": "Yudum"},
                        "images": [{"urls": {"PRODUCT_DETAIL": "https://images.migrosone.com/yudum.jpg"}}],
                    }
                ]
            }
        },
    }
    items = migros_adapter.parse_screens_json(payload)
    assert len(items) == 1
    p = items[0]
    assert p["price"] == 499.95
    assert p["originalPrice"] == 599.95
    assert p["store"] == "migros"
    assert p["source"] == "migros"
    assert p["currency"] == "TRY"
    assert p["inStock"] is True
    assert p["unitPrice"] == 99.99
    assert p["fetchedAt"].endswith("Z")
    assert p["url"] == "https://www.migros.com.tr/yudum-aycicek-yagi-5-l-p-3eb707"


def test_ciceksepeti_parses_ssr_product_boxes():
    html = """
    <a data-cs-product-box="true" href="/apple-iphone-17-256-gb-siyah-kcm12345">
      <img data-cs-pb-image="true" alt="Apple iPhone 17 256 GB Siyah" src="https://cdn.ciceksepeti.com/iphone17.jpg"/>
      <span>89.999 TL</span>
      <span>86.499 TL</span>
    </a>
    """
    items = ciceksepeti_adapter.parse_html(html)
    assert len(items) == 1
    assert items[0]["title"] == "Apple iPhone 17 256 GB Siyah"
    assert items[0]["price"] == 86499.0
    assert items[0]["originalPrice"] == 89999.0
    assert items[0]["store"] == "ciceksepeti"
    assert items[0]["fetchedAt"].endswith("Z")


def test_gratis_parses_nextjs_flight_without_js_render():
    html = (
        r'self.__next_f.push([1,"{\"shareLink\":\"https://www.gratis.com/maybelline-superstay-mat-ruj-p-1001\",'
        r'\"discountedPriceLabel\":\"299,50 TL\",\"normalPriceLabel\":\"399,00 TL\"}"])'
    )
    items = gratis_adapter.parse_html(html)
    assert len(items) == 1
    assert items[0]["price"] == 299.50
    assert items[0]["originalPrice"] == 399.00
    assert items[0]["store"] == "gratis"


def test_fetch_engine_detects_waf_and_uses_proxy_url(monkeypatch):
    assert detect_bot_block(403, "<html>Just a moment...</html>") == "http_403"
    assert detect_bot_block(200, "<html><title>Just a moment...</title></html>").startswith("waf:")
    assert detect_bot_block(200, "<html><title>Access Denied</title></html>").startswith("waf:")

    engine = FetchEngine(min_host_interval=0.0, jitter_max=0.0)
    monkeypatch.setenv("PROXY_URL", "http://user:pass@proxy.example.com:8080")
    calls = []

    def fake_get(url, headers=None, proxies=None, timeout=None, **kw):
        calls.append({"url": url, "proxies": proxies})
        resp = mock.Mock()
        if proxies:
            resp.status_code = 200
            resp.ok = True
            resp.text = "<html><body>OK product page</body></html>"
        else:
            resp.status_code = 403
            resp.ok = False
            resp.text = "<html><title>Just a moment...</title></html>"
        return resp

    with mock.patch("app.adapters.http_client.requests.get", side_effect=fake_get):
        res = engine.fetch("https://www.trendyol.com/sr?q=iphone+17", store="trendyol", retries=0)
    assert res.ok is True
    assert res.strategy == "proxy_url"
    assert any(c["proxies"] for c in calls)


def test_single_store_not_persisted_to_redis_or_supabase():
    cache._HOT_CACHE.clear()
    single = [{"title": "Apple iPhone 17 256 GB", "price": 86299.0, "source": "amazon", "url": "https://a/1"}]
    with mock.patch.object(cache, "_enabled", return_value=True), \
         mock.patch("app.redis_cache.rset") as mock_rset, \
         mock.patch.object(cache.requests, "post") as mock_post:
        cache.cache_set("iphone 17|TEKNOLOJI", "iphone 17", "TEKNOLOJI", single)
    # 60 sn yerel hot cache'te olabilir ama Redis/Supabase 15-30 dk kalıcı cache'e YAZILMAMALI
    assert mock_rset.call_count == 0
    assert mock_post.call_count == 0
    cache._HOT_CACHE.clear()


def test_multi_store_persisted_with_short_live_ttl():
    cache._HOT_CACHE.clear()
    multi = [
        {"title": "Apple iPhone 17 256 GB", "price": 86299.0, "source": "amazon", "url": "https://a/1"},
        {"title": "iPhone 17 256 GB", "price": 86499.0, "source": "mediamarkt", "url": "https://m/1"},
    ]
    resp = mock.Mock(ok=True, status_code=201)
    with mock.patch.object(cache, "_enabled", return_value=True), \
         mock.patch("app.redis_cache.rset") as mock_rset, \
         mock.patch.object(cache.requests, "post", return_value=resp) as mock_post:
        cache.cache_set("iphone 17|TEKNOLOJI", "iphone 17", "TEKNOLOJI", multi)
    assert mock_rset.call_count == 1
    ttl_arg = mock_rset.call_args.kwargs.get("ttl_seconds")
    assert 15 * 60 <= ttl_arg <= 30 * 60
    assert mock_post.call_count == 1
    cache._HOT_CACHE.clear()


def test_product_grouping_matches_tr_en_colors_and_filters_accessories():
    assert is_junk_or_unwanted_accessory("iPhone 17", "iPhone 17 Şeffaf Silikon Kılıf") is True
    assert is_junk_or_unwanted_accessory("iPhone 17", "iPhone 17 Kırılmaz Ekran Koruyucu Cam") is True
    assert is_junk_or_unwanted_accessory("iPhone 17", "Flash Ürün Badge") is True
    assert is_junk_or_unwanted_accessory("iPhone 17", "Apple iPhone 17 256 GB Siyah") is False
    assert comparator.is_logical_product("iPhone 17", "iPhone 17 Şeffaf Silikon Kılıf 199 TL") is False

    items = [
        {"title": "iPhone 17 256GB Siyah", "price": 89999.0, "source": "vatanbilgisayar", "url": "https://v/1", "extra_info": {}},
        {"title": "Apple iPhone 17 256 GB Black", "price": 86299.0, "source": "amazon", "url": "https://a/1", "extra_info": {}},
        {"title": "Apple iPhone 17 Pro 256 GB Siyah", "price": 109999.0, "source": "n11", "url": "https://n/1", "extra_info": {}},
    ]
    group_matching_products(items)
    assert items[0].get("match_group_id") is not None
    assert items[0]["match_group_id"] == items[1]["match_group_id"]
    assert items[1]["is_group_cheapest"] is True
    assert items[0]["is_group_cheapest"] is False
    assert items[2].get("match_group_id") is None
