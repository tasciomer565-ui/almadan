"""Dalga B1 regresyon testleri: #46 özgün alışveriş rehberleri, #47 /fiyat canlı yeniden arama."""
import sys
from pathlib import Path
from fastapi.testclient import TestClient

from app.guides import SHOPPING_GUIDES
from app.main import app


def test_five_original_guides_render_and_include_schema():
    assert len(SHOPPING_GUIDES) == 5
    client = TestClient(app)

    idx = client.get("/rehber")
    assert idx.status_code == 200
    assert 'content="index, follow"' in idx.text
    for g in SHOPPING_GUIDES:
        assert f"/rehber/{g.slug}" in idx.text

    for g in SHOPPING_GUIDES:
        r = client.get(f"/rehber/{g.slug}")
        assert r.status_code == 200
        assert '"@type": "Article"' in r.text
        assert '"@type": "FAQPage"' in r.text
        assert 'content="index, follow"' in r.text
        assert "Hızlı Kontrol Listesi" in r.text
        assert len(r.text) > 4000

    assert client.get("/rehber/olmayan-rehber").status_code == 404


def test_guides_included_in_sitemap():
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "scripts"))
    from generate_sitemap import build_sitemap
    xml = build_sitemap()
    assert "https://www.almadan.app/rehber<" in xml
    for g in SHOPPING_GUIDES:
        assert f"https://www.almadan.app/rehber/{g.slug}" in xml


def test_fiyat_page_has_live_research_form(monkeypatch):
    import app.main as m
    m._PRICE_PAGE_HTML_CACHE.clear()
    fake_products = [
        {"title": "Sütaş Tam Yağlı Süt 1 L", "price": 44.90, "source": "migros", "url": "https://migros.com.tr/1"},
        {"title": "Pınar Süt 1 L", "price": 46.50, "source": "carrefoursa", "url": "https://carrefoursa.com/2"},
        {"title": "İçim Süt 1 L", "price": 45.00, "source": "sok", "url": "https://sokmarket.com.tr/3"},
        {"title": "Sek Süt 1 L", "price": 47.00, "source": "amazon", "url": "https://amazon.com.tr/4"},
    ]
    monkeypatch.setattr(m, "_price_page_cached_products", lambda q: (fake_products, "5 dk önce", "fresh"))
    monkeypatch.setattr(m, "_seo_price_slug_map", lambda: {"sut-1-l": "süt 1 l"})
    client = TestClient(m.app)
    r = client.get("/fiyat/sut-1-l")
    assert r.status_code == 200
    assert 'id="fiyatLiveSearchForm"' in r.text
    assert "/api/search?query=" in r.text
    # "Tüm Sonuçları Gör" sorguyu taşır (eskiden çıplak "/" idi; kullanıcı
    # ana sayfada aramayı baştan yazmak zorunda kalıyordu)
    assert 'href="/ara?q=s%C3%BCt+1+l"' in r.text or 'href="/ara?q=süt+1+l"' in r.text
