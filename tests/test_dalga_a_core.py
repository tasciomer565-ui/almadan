"""Dalga A1 regresyon testleri: #25 kategori tek kaynak, #44 noindex kuralları,
#108 feature flags, #32 dürüst ifadeler, #88 marka/logo feragatnamesi."""
from pathlib import Path
from fastapi.testclient import TestClient

from app.categories import CATEGORIES, CATEGORY_URL_SLUGS, get_category
from app.feature_flags import get_feature_flags, is_feature_enabled
from app.main import ALL_STORES_MAP, app
from app.seo_rules import (
    is_coupons_page_indexable,
    is_price_page_indexable,
    is_records_page_indexable,
    is_store_page_indexable,
    is_trend_page_indexable,
)


def test_categories_single_source_matches_stores_and_api():
    assert set(CATEGORY_URL_SLUGS.keys()) == set(ALL_STORES_MAP.keys())
    assert len(CATEGORIES) == 7
    assert get_category("teknoloji").key == "tech"
    assert get_category("ev-yasam").key == "home"

    client = TestClient(app)
    r = client.get("/api/v1/categories")
    assert r.status_code == 200
    cats = r.json()["categories"]
    assert len(cats) == 7
    slugs = {c["url_slug"] for c in cats}
    index_html = Path("public/static/index.html").read_text(encoding="utf-8")
    for slug in slugs:
        assert f"/kategori/{slug}" in index_html


def test_feature_flags_defaults_and_env_override(monkeypatch):
    monkeypatch.delenv("FF_SHIPPING_BADGES", raising=False)
    flags = get_feature_flags()
    assert flags["shipping_badges"] is False
    assert flags["demo_receipt_save"] is False

    monkeypatch.setenv("FF_SHIPPING_BADGES", "true")
    assert is_feature_enabled("shipping_badges") is True

    client = TestClient(app)
    r = client.get("/api/v1/feature-flags")
    assert r.status_code == 200
    assert r.json()["flags"]["shipping_badges"] is True


def test_seo_indexability_thresholds():
    # 5'ten az mağaza / yetersiz ürün -> noindex
    assert is_price_page_indexable([
        {"source": "amazon", "price": 100},
        {"source": "n11", "price": 110},
    ]) is False
    # Fiyatı 0 olanlar geçerli ürün sayılmaz
    assert is_price_page_indexable([
        {"source": "amazon", "price": 100},
        {"source": "n11", "price": 0},
        {"source": "migros", "price": 0},
        {"source": "sok", "price": 110},
    ]) is False
    # 4 mağaza da 5 eşiğinin altında -> noindex
    assert is_price_page_indexable([
        {"source": "amazon", "price": 100},
        {"source": "n11", "price": 110},
        {"source": "migros", "price": 120},
        {"source": "sok", "price": 130},
    ]) is False
    # 5 farklı mağaza + 5 geçerli ürün -> index
    assert is_price_page_indexable([
        {"source": "amazon", "price": 100},
        {"source": "n11", "price": 110},
        {"source": "migros", "price": 120},
        {"source": "sok", "price": 130},
        {"source": "carrefoursa", "price": 125},
    ]) is True
    assert is_trend_page_indexable([("a", 2), ("b", 2)]) is False
    assert is_trend_page_indexable([("a", 2), ("b", 2), ("c", 2)]) is True
    assert is_coupons_page_indexable([{}, {}]) is False
    assert is_coupons_page_indexable([{}, {}, {}]) is False  # gerçek kupon kodu yoksa noindex
    assert is_coupons_page_indexable([{"code": "INDIRIM10"}, {}, {}]) is True
    assert is_records_page_indexable([{}, {}]) is False
    assert is_store_page_indexable([]) is False


def test_brand_logo_disclaimer_and_honest_claims_everywhere():
    for page in ("index.html", "hakkinda.html", "gizlilik.html", "iletisim.html", "kullanim-kosullari.html"):
        text = Path("public/static", page).read_text(encoding="utf-8")
        assert "tescilli markalarıdır" in text, f"{page} marka feragatnamesi eksik"
        assert "gerçek zamanlı güncellenir" not in text
    hakkinda = Path("public/static/hakkinda.html").read_text(encoding="utf-8")
    assert "pazaryeri" in hakkinda and "kitap" not in hakkinda
