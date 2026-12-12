"""2026-12 arama kalitesi duzeltmeleri icin regresyon testleri.

- Vatan / Pazarama / Sok / Vivense scraper'larinin guncel sayfa yapisini
  dogru okumasi (canli istek yok, sahte HTML ile).
- Kategori siniflandirici: cok kelimeli kaliplar tek kelimeden once.
- Alaka: tum sorgu kelimeleri kapsami, aksesuar/yan urunlerin geriye itilmesi,
  basliktaki olcu birimlerinin korunmasi.
"""
from __future__ import annotations

import pytest

from app import comparator
from app.search_orchestrator import _is_appliance_query, classify_intent


class _Resp:
    def __init__(self, text: str, status: int = 200):
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status
        self.ok = status < 400


def _patch_get(monkeypatch, html: str, seen: list | None = None):
    def fake_get(url, *a, **kw):
        if seen is not None:
            seen.append(url)
        return _Resp(html)

    monkeypatch.setattr(comparator.requests, "get", fake_get)


VATAN_HTML = """
<div class="product-list product-list--list-page">
  <a class="product-list-link" href="https://www.vatanbilgisayar.com/samsung-galaxy-s24.html">
    <img class="lazyimg" data-src="https://cdn.vatanbilgisayar.com/s24.jpg" src="placeHolder.gif"/>
  </a>
  <div class="product-list__product-name"><h3>Samsung Galaxy S24 256 GB</h3></div>
  <span class="product-list__price">32.999</span><span class="product-list__currency"> TL</span>
</div>
"""

PAZARAMA_HTML = """
<div class="product-card">
  <a href="/reis-nohut-p-8690849820222" title="Reis Nohut">
    <img src="data:image/gif;base64,AAA" data-src="https://img.pzrmcdn.com/nohut.png"/>
  </a>
  <h2 data-testid="product-card-title"> Reis Koçbaşı Nohut 1 kg </h2>
  <div data-testid="base-product-card-price-container">256,37 TL 128,19 TL</div>
</div>
"""

SOK_HTML = """
<a href="/anadolu-mutfagi-nohut-1-kg-p-9054">
<div class="CProductCard-module_productCardWrapper__okAmT">
  <img src="https://images.ceptesok.com/nohut.jpg"/>
  <h2 class="CProductCard-module_title__u8bMW">Anadolu Mutfağı Nohut 1 kg</h2>
  <span class="CPriceBox-module_discountedLabel__k1M8O" data-testid="discountedPrice">52<span>,90</span><span>₺</span></span>
</div>
</a>
"""


def test_vatan_uses_search_path_and_parses_cards(monkeypatch):
    seen: list[str] = []
    _patch_get(monkeypatch, VATAN_HTML, seen)
    res = comparator.search_vatanbilgisayar("samsung s24")
    assert "/arama/" in seen[0] and "?s=" not in seen[0]
    assert res and res[0]["title"] == "Samsung Galaxy S24 256 GB"
    assert res[0]["price"] == 32999.0
    assert res[0]["image_url"].endswith("s24.jpg")


def test_pazarama_parses_cards_with_discount(monkeypatch):
    seen: list[str] = []
    _patch_get(monkeypatch, PAZARAMA_HTML, seen)
    res = comparator.search_pazarama("nohut")
    assert "pazarama.com/arama?q=" in seen[0]
    assert res[0]["price"] == 128.19 and res[0]["original_price"] == 256.37
    assert res[0]["url"].startswith("https://www.pazarama.com/reis-nohut")
    assert res[0]["image_url"].startswith("https://img.pzrmcdn.com/")


def test_sokmarket_reads_new_price_class(monkeypatch):
    monkeypatch.setattr("app.scraping_proxy.proxy_enabled", lambda: False)
    _patch_get(monkeypatch, SOK_HTML)
    res = comparator.search_sokmarket("nohut")
    assert res and res[0]["price"] == 52.9
    assert res[0]["url"].endswith("-p-9054")


def test_vivense_uses_arama_path(monkeypatch):
    seen: list[str] = []
    _patch_get(monkeypatch, '<div data-product-name="Girona Koltuk" data-product-price="54199.00" data-url="/girona.html"></div>', seen)
    res = comparator.search_vivense("koltuk")
    assert "vivense.com/arama?q=" in seen[0]
    assert res[0]["price"] == 54199.0


@pytest.mark.parametrize("query,expected", [
    ("kahve makinesi", "EV"),
    ("bulaşık makinesi", "EV"),
    ("çamaşır deterjanı", "GIDA"),
    ("playstation 5", "TEKNOLOJİ"),
    ("ps5", "TEKNOLOJİ"),
    ("airfryer", "EV"),
    ("lego", "BEBEK"),
    ("süt", "GIDA"),
    ("iphone 15", "TEKNOLOJİ"),
])
def test_classify_intent_prefers_specific_phrases(query, expected):
    assert classify_intent(query) == expected


def test_appliance_detection():
    assert _is_appliance_query("kahve makinesi")
    assert _is_appliance_query("dyson süpürge")
    assert not _is_appliance_query("koltuk takımı")


def test_title_keeps_unit_after_number():
    assert comparator._clean_scraped_title("Piyale Boncuk Makarna 500 g") == "Piyale Boncuk Makarna 500 g"
    assert comparator._clean_scraped_title("Erikli Su 5 L") == "Erikli Su 5 L"
    # Yarim kalmis tek harf hala atilir
    assert comparator._clean_scraped_title("Samsung Galaxy Buds İki A") == "Samsung Galaxy Buds İki"


def test_query_token_coverage():
    assert comparator.query_token_coverage("kahve makinesi", "Kiwi Türk Kahve Makinesi") == 1.0
    assert comparator.query_token_coverage("kahve makinesi", "Bulaşık Makinesi Parlatıcısı") < 1.0
    assert comparator.query_token_coverage("yumurta", "Köy Yumurtası 30'lu") == 1.0


@pytest.mark.parametrize("query,title,secondary", [
    ("playstation 5", "RAMPAGE PlayStation 5 RGB Işıklı Hızlı Şarj İstasyonu", True),
    ("playstation 5", "Sony Playstation 5 Slim Digital 825 GB", False),
    ("yumurta", "Kiwi 7 Yumurtalık Yumurta Pişirici", True),
    ("yumurta", "Köy Yumurtası 30 lu", False),
    ("tam yağlı süt", "Jersey Sütünden Tam Yağlı Lor Peynir", True),
    ("tam yağlı süt", "Pınar Tam Yağlı Süt 1 L", False),
    ("çikolata", "Ülker Sütlü Çikolata 80 g", False),
    ("airfryer", "Philips Çift Hazneli Airfryer 9L", False),
    ("süt", "Standart Boy Sütaş Süt 1 L", False),
])
def test_secondary_item_detection(query, title, secondary):
    assert comparator.is_secondary_item(query, title) is secondary


def _p(title, price, source):
    return {"title": title, "price": price, "source": source,
            "url": f"https://{source}.example/{abs(hash(title))}", "extra_info": {}, "labels": []}


def test_postprocess_ranks_primary_items_first_and_labels_cheapest():
    raw = [
        _p("RAMPAGE PlayStation 5 RGB Işıklı Hızlı Şarj İstasyonu", 999.0, "dr"),
        _p("Sony Playstation 5 Slim Digital 825 GB", 50299.0, "n11"),
        _p("Sony PlayStation 5 Slim 825 GB Dijital", 53390.0, "amazon"),
        _p("Playstation 5 Digital 825 GB", 53350.0, "pazarama"),
    ]
    out = comparator.postprocess_search_products("playstation 5", raw)
    assert out[0]["price"] == 50299.0
    assert "En Ucuz" in out[0]["labels"]
    assert out[-1]["source"] == "dr"
    assert all("_coverage" not in p and "_secondary" not in p for p in out)


def test_postprocess_drops_partial_matches_when_full_matches_exist():
    raw = [
        _p("Kiwi KCM 7512 Türk Kahve Makinesi", 699.0, "n11"),
        _p("Arzum Okka Kahve Makinesi", 2999.0, "amazon"),
        _p("Philips Filtre Kahve Makinesi", 3049.0, "mediamarkt"),
        _p("Mintax Bulaşık Makinesi Parlatıcısı 450 ml", 46.0, "sokmarket"),
        _p("Yemeneli Türk Kahvesi 100 g", 69.5, "sokmarket"),
    ]
    titles = [p["title"] for p in comparator.postprocess_search_products("kahve makinesi", raw)]
    assert "Mintax Bulaşık Makinesi Parlatıcısı 450 ml" not in titles
    assert "Yemeneli Türk Kahvesi 100 g" not in titles
    assert len(titles) == 3


# --- Link yapistirma: baslik temizligi ve kirik link tespiti ---------------

from app import parser as _parser  # noqa: E402


@pytest.mark.parametrize("raw,clean", [
    ("Kumtel HAF-01 XL Fastfryer Yağsız Airfryer Beyaz Fiyatları ve", "Kumtel HAF-01 XL Fastfryer Yağsız Airfryer Beyaz"),
    ("Conti CDF-451 Airfryer 4.5 L | Dijital Ekran, 8 Program : Amazon.com.tr: Mutfak", "Conti CDF-451 Airfryer 4.5 L"),
    ("PHILIPS NA322/00 3000 Serisi Airfryer Fiyat & Özellik", "PHILIPS NA322/00 3000 Serisi Airfryer"),
    ("PHILIPS HD9285/96 Airfryer XXL fiyatı, teknik özellikleri, en ucuz fiyatlarla Vatan Bilgisayar'da", "PHILIPS HD9285/96 Airfryer XXL"),
    ("Samsung Galaxy S24 - Teknosa", "Samsung Galaxy S24"),
    ("Uygun Fiyatlı Kulaklık JBL Tune 510BT", "Uygun Fiyatlı Kulaklık JBL Tune 510BT"),
    ("Fiyat Etiketi Makinesi Motex", "Fiyat Etiketi Makinesi Motex"),
])
def test_clean_store_title(raw, clean):
    assert _parser.clean_store_title(raw) == clean


def test_redirected_dead_link_is_not_shown_as_product(monkeypatch):
    html = """<html><head><meta property="og:title" content="Erkek Kol Saati Modelleri ve Fiyatları">
    <meta property="product:price:amount" content="2950"></head><body></body></html>"""

    class R:
        text = html
        status_code = 200
        ok = True

        def raise_for_status(self):
            return None

    monkeypatch.setattr("app.scraping_proxy.proxy_enabled", lambda: False)
    monkeypatch.setattr(_parser, "safe_product_get", lambda *a, **k: R())
    res = _parser.parse_product_url("https://www.n11.com/urun/apple-iphone-15-128-gb-apple-turkiye-garantili-2338553")
    assert res.price is None
    assert "Iphone 15" in res.title
    assert any("artık ürün sayfasını göstermiyor" in w for w in res.warnings)
    assert len(res.warnings) == 1


# --- CSRF: ilk ziyaret yaris durumu --------------------------------------

def test_csrf_token_from_first_page_load_accepted_with_js_device_header():
    """Sayfa ilk yuklenirken token cerezdeki cihaz kimligine baglaniyor; JS
    POST'ta localStorage'daki farkli kimligi X-Device-ID ile gonderiyor.
    Eskiden bu her yeni ziyaretcinin ilk POST'unu 403'e dusuruyordu."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    page = client.get("/")
    token = page.cookies.get("csrf_token") or client.cookies.get("csrf_token")
    assert token
    resp = client.post(
        "/api/recommendations",
        json={"queries": ["süt"], "limit": 3},
        headers={"X-CSRF-Token": token, "X-Device-ID": "js-localstorage-device-id-123"},
    )
    assert resp.status_code != 403, resp.text


def test_csrf_still_rejects_missing_token():
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    client.get("/")
    resp = client.post("/api/recommendations", json={"queries": ["süt"], "limit": 3})
    assert resp.status_code == 403


# --- Barkod: sorgu sadelestirme, dogrulama, bozuk onbellek ----------------

def test_simplify_barcode_query_drops_company_and_duplicates():
    from app.main import _simplify_barcode_query
    q = _simplify_barcode_query(
        "Biscuits NUTELLA Biscuits Noisettes et Cacao x22 - 304g",
        "Ferrero Technical Services Srl", "304 g")
    assert "Ferrero Technical" not in q
    assert q.lower().count("biscuits") == 1
    assert q.endswith("304g")
    assert _simplify_barcode_query("Ülker Çikolatalı Gofret", "Ülker", "36 g") == "Ülker Çikolatalı Gofret 36g"


def test_validate_barcode_results_rejects_unrelated_products():
    from app.main import _validate_barcode_results
    results = [
        {"title": "Ferrero Rocher 100 g", "price": 175.0},
        {"title": "Nutella Biscuits T-22 304 Gr", "price": 349.0},
    ]
    out = _validate_barcode_results(
        "Biscuits NUTELLA Biscuits Noisettes et Cacao x22 - 304g",
        "Biscuits NUTELLA Noisettes et Cacao 304g", results)
    assert [r["title"] for r in out] == ["Nutella Biscuits T-22 304 Gr"]
    assert _validate_barcode_results("Nutella 400 g", "Nutella 400g", [{"title": "Persil Jel 2 L", "price": 1}]) == []


def test_bad_barcode_cache_entries_are_ignored():
    from app.main import _is_bad_barcode_cache
    assert _is_bad_barcode_cache({"title": "Rival Loves Me", "search_query": "Rival Loves Me", "source": "rossmann_ean"})
    assert _is_bad_barcode_cache({"title": "Rival Loves Me", "search_query": "x", "source": "cache"})
    assert not _is_bad_barcode_cache({"title": "Nutella", "search_query": "Nutella 400g", "source": "open_food_facts"})
