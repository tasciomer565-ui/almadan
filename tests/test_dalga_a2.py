"""Dalga A2 regresyon testleri: #86 açık rıza + unsubscribe, #51 ortak barkod bileşeni,
#54 skeleton + timeout + Tekrar Dene, #56 81 il/ilçe veri seti (uydurma mesafe yok)."""
from pathlib import Path
from fastapi.testclient import TestClient

from app.locations import load_tr_provinces, search_tr_locations
from app.main import app, make_unsubscribe_token, verify_unsubscribe_token


def _csrf_client() -> tuple[TestClient, dict[str, str]]:
    client = TestClient(app)
    client.get("/")
    token = client.cookies.get("csrf_token", "")
    return client, {"X-CSRF-Token": token}


def test_tr_81_provinces_dataset_and_search():
    provinces = load_tr_provinces()
    assert len(provinces) == 81
    codes = {p["code"] for p in provinces}
    assert "01" in codes and "34" in codes and "81" in codes
    # Türkçe karakter bağımsız ilçe araması
    kadikoy = search_tr_locations("kadikoy")
    assert len(kadikoy) == 1 and kadikoy[0]["name"] == "İstanbul"
    assert "Kadıköy" in kadikoy[0]["districts"]

    client = TestClient(app)
    r = client.get("/api/v1/locations/tr?q=izmir")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1
    assert any(p["name"] == "İzmir" for p in body["provinces"])
    assert "mesafesi hesaplanmaz" in body["note"]


def test_newsletter_requires_explicit_consent_and_one_click_unsubscribe(monkeypatch, tmp_path):
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)

    client, hdrs = _csrf_client()
    # Açık rıza olmadan reddedilmeli
    r_no = client.post(
        "/api/v1/newsletter/subscribe",
        json={"email": "test@example.com", "consent": False},
        headers=hdrs,
    )
    assert r_no.status_code == 400

    # Açık rıza ile kabul edilmeli ve tek tıkla iptal linki dönmeli
    r_ok = client.post(
        "/api/v1/newsletter/subscribe",
        json={"email": "test@example.com", "consent": True, "stores": ["migros"]},
        headers=hdrs,
    )
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["status"] == "subscribed"
    assert data["unsubscribe_url"].startswith("/abonelikten-cik?token=")

    # İmzalı token doğrulama ve bozuk token reddi
    token = make_unsubscribe_token("test@example.com")
    assert verify_unsubscribe_token(token) == ("test@example.com", "all")
    assert verify_unsubscribe_token("bozuk_token") is None

    # Tek tıkla GET sayfası abonelikten çıkarmalı
    r_page = client.get(data["unsubscribe_url"])
    assert r_page.status_code == 200
    assert "Abonelikten çıkıldı" in r_page.text
    assert 'content="noindex, follow"' in r_page.text

    # POST endpoint de çalışmalı
    r_post = client.post("/api/v1/unsubscribe", json={"token": token}, headers=hdrs)
    assert r_post.status_code == 200
    assert r_post.json()["status"] == "unsubscribed"


def test_unified_barcode_and_skeleton_ui_markup():
    html = Path("public/static/index.html").read_text(encoding="utf-8")
    views_html = Path("public/static/app-views.html").read_text(encoding="utf-8")
    js = Path("public/static/app.js").read_text(encoding="utf-8")
    # #51: Çift barkod kamerası DOM'u kaldırıldı, tek bileşen var
    assert 'id="mainBarcodeScanArea"' in html
    assert 'id="barcodeScannerArea"' not in html
    assert "function openBarcodeScanner(" in js
    # #54: Skeleton ve Tekrar Dene yardımcıları
    assert "function renderSkeletonCards(" in js
    assert "function renderAsyncErrorBox(" in js
    # #86: Açık rıza kutucuğu (ayrı /bultenler görünümünde)
    assert 'id="newsletterConsentCheck"' in views_html
    # #56: 81 il/ilçe seçici (ayrı /sepet görünümünde)
    assert 'id="trProvinceSelect"' in views_html
    assert 'id="trDistrictSelect"' in views_html
