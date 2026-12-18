"""Ortak başlık/altbilgi ve kampanya sayfası (audit #15, #16, #38, #40-#42, #53, #88)."""
import pytest
from fastapi.testclient import TestClient

import app.main as m

client = TestClient(m.app)


@pytest.mark.parametrize("path", [
    "/kuponlar", "/trend", "/rekortmenler", "/marka", "/kategori/teknoloji",
    "/magaza/migros", "/fiyat-rehberi", "/aktuel/bim", "/oneri",
])
def test_pages_share_header_footer(path):
    r = client.get(path)
    assert r.status_code == 200
    t = r.text
    assert "{_SITE" not in t and "__SITE_" not in t
    assert 'class="bp-search"' in t and 'action="/ara"' in t
    assert 'class="bp-logo-mark" aria-hidden="true"' in t
    assert "bp-disclaimer" in t and "tescilli markalarıdır" in t


def test_dedupe_campaigns():
    rows = [
        {"store_slug": "sok", "title": "Kampanya Sayfası Güncellendi!", "description": ""},
        {"store_slug": "sok", "title": "Kampanya Sayfası Güncellendi!", "description": ""},
        {"store_slug": "bim", "title": "Haftanın Fırsatları", "valid_until": "2026-12-20"},
        {"store_slug": "bim", "title": "Haftanın  fırsatları", "valid_until": "2026-12-20"},
        {"store_slug": "a101", "title": "Haftanın Fırsatları", "valid_until": "2026-12-20"},
    ]
    out = m.dedupe_campaigns(rows)
    assert [(c["store_slug"]) for c in out] == ["bim", "a101"]


def test_coupons_page_no_fake_code_and_real_names(monkeypatch):
    monkeypatch.setattr(m, "supabase_enabled", lambda: True)
    monkeypatch.setattr(m, "supabase_base_url", lambda: "https://example.supabase.co")
    monkeypatch.setattr(m, "supabase_headers", lambda *a, **k: {})

    class R:
        ok = True

        def json(self):
            return [
                {"store_slug": "sok", "title": "Haftalık Fırsatlar", "description": "Seçili ürünlerde indirim"},
                {"store_slug": "sok", "title": "Kampanya Sayfası Güncellendi!", "description": ""},
            ]
    monkeypatch.setattr(m.requests, "get", lambda *a, **k: R())
    t = client.get("/kuponlar").text
    assert "Yakında" not in t
    assert "ŞOK" in t
    assert "Güncellendi" not in t
    assert 'content="noindex, follow"' in t  # 3'ten az kampanya


def test_empty_store_page_is_noindex_without_template_text(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main, "supabase_enabled", lambda: False)
    slug = main.DEFAULT_STORE_NEWSLETTERS[0]["slug"]
    r = TestClient(main.app).get(f"/magaza/{slug}")
    assert r.status_code == 200
    assert 'content="noindex, follow"' in r.text
    assert "Sıkça Sorulan Sorular" not in r.text
    raw_cat = main.DEFAULT_STORE_NEWSLETTERS[0]["category"]
    assert f'class="bp-eyebrow">{raw_cat.upper()}<' not in r.text  # ham slug değil Türkçe ad


def test_sitemap_skips_empty_store_pages(monkeypatch):
    import importlib, sys
    sys.path.insert(0, "scripts")
    gen = importlib.import_module("generate_sitemap")
    monkeypatch.setattr(gen, "_stores_with_active_campaigns", lambda: {"bim"})
    monkeypatch.setattr(gen, "_seo_price_slug_map", lambda: {})
    xml = gen.build_sitemap()
    assert "/magaza/bim<" in xml
    assert xml.count("/magaza/") == 1


def test_category_page_has_category_specific_term_links(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    main._CATEGORY_TERMS_CACHE.clear()
    monkeypatch.setattr(main, "_indexable_price_slugs", lambda: {"smart-tv", "e-kitap-okuyucu", "gadget", "oyun-mouse", "beyaz-peynir"})
    monkeypatch.setattr(main, "_seo_price_slug_map", lambda: {
        "smart-tv": "smart tv", "e-kitap-okuyucu": "e-kitap okuyucu", "gadget": "gadget",
        "oyun-mouse": "oyun mouse", "beyaz-peynir": "beyaz peynir"})
    import app.search_orchestrator as so
    monkeypatch.setattr(so, "classify_intent", lambda t: "GIDA" if "peynir" in t else "TEKNOLOJİ")
    monkeypatch.setattr("app.price_history.get_category_price_change", lambda *a, **k: None)
    html = TestClient(main.app).get("/kategori/teknoloji").text
    assert 'href="/fiyat/smart-tv"' in html
    assert 'href="/fiyat/beyaz-peynir"' not in html
    assert "yakında" not in html.lower()
    main._CATEGORY_TERMS_CACHE.clear()


def test_consent_script_loads_before_adsense_everywhere():
    import re
    from pathlib import Path
    for name in ["gizlilik.html", "hakkinda.html", "iletisim.html", "kullanim-kosullari.html"]:
        html = Path("public/static", name).read_text(encoding="utf-8")
        assert html.index("/static/consent.js") < html.index("adsbygoogle.js"), name
        assert "data-consent-open" in html, name
    idx = Path("public/static/index.html").read_text(encoding="utf-8")
    assert "/static/consent.js" in idx and "data-consent-open" in idx
    js = Path("public/static/consent.js").read_text(encoding="utf-8")
    assert re.search(r'gtag\("consent", "default"', js)
    assert "requestNonPersonalizedAds = 1" in js


def test_privacy_policy_has_controller_and_processing_sections():
    from pathlib import Path
    html = Path("public/static/gizlilik.html").read_text(encoding="utf-8")
    for needle in ["Veri sorumlusu", "[DOLDURULACAK]", "Kamera ve fotoğraflar", "Konum verisi toplamıyoruz",
                   "yurt dışına aktarım", "OCR.space"]:
        assert needle in html, needle
    assert "Hiçbir veri satılmaz veya reklam amacıyla paylaşılmaz" not in html
