"""Faz 3 regresyon testleri: Teknik SEO, Rota Ayrımı ve İndeks Temizliği.

- Ana sayfa DOM temizliği: gizli sekme metinleri ("0 ürün", "₺0,00", "Henüz kaydedilmiş fiş yok",
  "Mağazalar yükleniyor", onboardingModal) ana sayfa HTML'inde yer almaz.
- Gerçek alt rotalar: /radar, /sepet, /fis-tarayici, /tasarrufum, /bultenler (200 + canonical + noindex).
- /fiyat/market kalite filtresi: oyuncak/pilsan/poşet/pazar arabası temizlenir, sitemap'te yer almaz.
- 5'ten az mağazalı /fiyat/{slug} ve kodsuz /kuponlar otomatik `noindex, follow` basar.
- /barkod/{ean} uzun kuyruk SEO sayfası: Product + AggregateOffer + gtin13 JSON-LD + canonical.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

import app.main as main
from app.seo_rules import filter_price_page_products, is_coupons_page_indexable, is_price_page_indexable


client = TestClient(main.app)


def test_homepage_html_clean_of_hidden_tab_empty_states():
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    for forbidden in (
        "0 ürün",
        "₺0,00",
        "Bu ay toplam",
        "Henüz kaydedilmiş fiş yok",
        "Mağazalar yükleniyor",
        'id="trackingView"',
        'id="savingsView"',
        'id="bulletinsView"',
        'id="cartView"',
        'id="onboardingModal"',
    ):
        assert forbidden not in html, f"Ana sayfa HTML'inde gizli sekme metni kaldı: {forbidden}"
    # Ana menüde gerçek alt rota bağlantıları olmalı
    for route in ('href="/radar"', 'href="/sepet"', 'href="/tasarrufum"', 'href="/bultenler"'):
        assert route in html


def test_real_subroutes_render_active_view_with_noindex():
    cases = [
        ("/radar", 'id="trackingView"', "https://www.almadan.app/radar"),
        ("/sepet", 'id="cartView"', "https://www.almadan.app/sepet"),
        ("/fis-tarayici", 'id="cartView"', "https://www.almadan.app/fis-tarayici"),
        ("/tasarrufum", 'id="savingsView"', "https://www.almadan.app/tasarrufum"),
        ("/bultenler", 'id="bulletinsView"', "https://www.almadan.app/bultenler"),
    ]
    for path, view_id, canonical in cases:
        r = client.get(path)
        assert r.status_code == 200, path
        assert view_id in r.text, path
        assert f'href="{canonical}"' in r.text, path
        assert 'content="noindex, follow"' in r.text, path


def test_fiyat_market_filters_toys_bags_and_carts():
    dirty = [
        {"title": "Pilsan Aksesuarlı Çantalı Market Seti (24 Parça)", "price": 406.77, "source": "amazon", "url": "https://a/1"},
        {"title": "Rulo Manav Poşeti Orta Boy 200 Adet", "price": 180.0, "source": "pazarama", "url": "https://p/1"},
        {"title": "Katlanabilir Pazar Arabası 100 Kg", "price": 3942.0, "source": "amazon", "url": "https://a/2"},
        {"title": "40 KG Dijital Terazi LCD Market Terazisi", "price": 1225.0, "source": "pazarama", "url": "https://p/2"},
        {"title": "Yudum Ayçiçek Yağı 5 L", "price": 499.95, "source": "migros", "url": "https://m/1"},
        {"title": "Sütaş Tam Yağlı Süt 1 L", "price": 42.50, "source": "carrefoursa", "url": "https://c/1"},
    ]
    clean = filter_price_page_products("market", "market", dirty)
    titles = [p["title"] for p in clean]
    assert len(clean) == 2
    assert "Yudum Ayçiçek Yağı 5 L" in titles
    assert "Sütaş Tam Yağlı Süt 1 L" in titles
    assert not any("Pilsan" in t or "Poşet" in t or "Pazar Arabası" in t or "Terazi" in t for t in titles)


def test_fiyat_page_under_five_stores_gets_noindex_and_sitemap_cleaned():
    three_stores = [
        {"title": f"Test Nohut 1 kg {i}", "price": 50 + i, "source": s, "url": f"https://x/{i}"}
        for i, s in enumerate(["migros", "carrefoursa", "n11", "migros", "n11"])
    ]
    assert is_price_page_indexable(three_stores) is False

    main._PRICE_PAGE_HTML_CACHE.clear()
    with mock.patch.object(main, "_price_page_cached_products", return_value=(three_stores, None, "fresh")):
        r = client.get("/fiyat/nohut")
    assert r.status_code == 200
    assert 'content="noindex, follow"' in r.text

    sitemap_xml = Path("public/sitemap.xml").read_text(encoding="utf-8")
    assert "/index.html" not in sitemap_xml
    assert "/fiyat/market<" not in sitemap_xml


def test_coupons_page_without_real_codes_is_noindex():
    assert is_coupons_page_indexable([
        {"title": "Kampanya 1"}, {"title": "Kampanya 2"}, {"title": "Kampanya 3"},
    ]) is False
    r = client.get("/kuponlar")
    assert r.status_code == 200
    assert 'content="noindex, follow"' in r.text


def test_barcode_ean13_seo_page_emits_product_aggregate_offer_jsonld():
    offers = [
        {"title": "Coca-Cola Original 330 ml", "price": 25.0 + i, "source": s, "url": f"https://{s}.com/coke"}
        for i, s in enumerate(["migros", "carrefoursa", "sokmarket", "a101", "bim"])
    ]
    with mock.patch.object(main, "_price_page_cached_products", return_value=(None, None, "miss")), \
         mock.patch("app.comparator.search_products_by_name", return_value=offers):
        r = client.get("/barkod/5449000000996")
    assert r.status_code == 200
    assert 'href="https://www.almadan.app/barkod/5449000000996"' in r.text
    assert 'content="index, follow"' in r.text
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', r.text, re.S)
    assert m
    ld = json.loads(m.group(1))
    assert ld["@type"] == "Product"
    assert ld["gtin13"] == "5449000000996"
    assert ld["offers"]["@type"] == "AggregateOffer"
    assert ld["offers"]["offerCount"] == 5

    # Geçersiz barkod -> 404
    assert client.get("/barkod/12345").status_code == 404
