"""Dalga C1 regresyon testleri: #102 ürün geri bildirim oylama, #103 muadil alternatifler,
#75 barkod OCR etiket fallback."""
from fastapi.testclient import TestClient

from app.community_features import extract_label_product_query
from app.main import app


def _csrf_headers(client: TestClient) -> dict[str, str]:
    if not client.cookies.get("csrf_token"):
        client.get("/", headers={"X-Device-ID": "dev-c1-test"})
    return {"X-CSRF-Token": client.cookies.get("csrf_token", ""), "X-Device-ID": "dev-c1-test"}


def test_product_voting_and_deduplication(monkeypatch, tmp_path):
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)

    client = TestClient(app)
    r1 = client.post(
        "/api/v1/products/vote",
        json={"product_key": "migros::Sütaş Süt 1 L", "vote_type": "real_deal", "title": "Sütaş Süt 1 L", "source": "migros"},
        headers=_csrf_headers(client),
    )
    assert r1.status_code == 200
    assert r1.json()["counts"]["real_deal"] == 1
    assert r1.json()["duplicate"] is False

    # Aynı seçmen aynı oya tekrar basarsa sayaç artmamalı
    r2 = client.post(
        "/api/v1/products/vote",
        json={"product_key": "migros::Sütaş Süt 1 L", "vote_type": "real_deal"},
        headers=_csrf_headers(client),
    )
    assert r2.status_code == 200
    assert r2.json()["counts"]["real_deal"] == 1
    assert r2.json()["duplicate"] is True

    # Aynı seçmen oyunu değiştirirse eski oy düşüp yeni oy artmalı
    r3 = client.post(
        "/api/v1/products/vote",
        json={"product_key": "migros::Sütaş Süt 1 L", "vote_type": "out_of_stock"},
        headers=_csrf_headers(client),
    )
    assert r3.status_code == 200
    assert r3.json()["counts"]["real_deal"] == 0
    assert r3.json()["counts"]["out_of_stock"] == 1

    rg = client.get("/api/v1/products/votes", params={"product_key": "migros::Sütaş Süt 1 L"})
    assert rg.status_code == 200
    assert rg.json()["counts"]["out_of_stock"] == 1


def test_product_alternatives_returns_closest_real_products(monkeypatch, tmp_path):
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)
    db = st.default_db()
    db["products"] = [
        {"title": "Yudum Ayçiçek Yağı 5 L", "current_price": 329.0, "source": "migros", "canonical_url": "https://migros.com/1", "category": "grocery"},
        {"title": "Komili Ayçiçek Yağı 5 L", "current_price": 315.0, "source": "sok", "canonical_url": "https://sok.com/2", "category": "grocery"},
        {"title": "Orkide Ayçiçek Yağı 5 L", "current_price": 319.0, "source": "a101", "canonical_url": "https://a101.com/3", "category": "grocery"},
        {"title": "Apple MacBook Air M3", "current_price": 45000.0, "source": "amazon", "canonical_url": "https://amazon.com/4", "category": "electronics"},
    ]
    st.save_db(db)

    client = TestClient(app)
    r = client.get("/api/v1/products/alternatives", params={"query": "ayçiçek yağı 5 l", "category": "grocery", "max_price": 350})
    assert r.status_code == 200
    alts = r.json()["alternatives"]
    assert len(alts) == 3
    assert all("MacBook" not in a["title"] for a in alts)


def test_barcode_label_ocr_extractor_and_endpoint(monkeypatch):
    q = extract_label_product_query("8690504015505\nÜlker Çikolatalı Gofret 36g\n14,50 TL\nKDV Dahil")
    assert "Ülker" in q and "Gofret" in q and "8690504015505" not in q

    # API anahtarı yokken uydurma veri dönmeden 503 vermeli
    monkeypatch.delenv("OCR_SPACE_API_KEY", raising=False)
    client = TestClient(app)
    r503 = client.post(
        "/api/v1/barcode/ocr-label",
        json={"image_base64": "data:image/jpeg;base64," + ("A" * 100)},
        headers=_csrf_headers(client),
    )
    assert r503.status_code == 503

    # Mock OCR yanıtıyla ürün adı ayıklamalı
    monkeypatch.setenv("OCR_SPACE_API_KEY", "test-key")
    import app.main as m

    class _FakeResp:
        def raise_for_status(self): pass
        def json(self): return {"ParsedResults": [{"ParsedText": "Pınar Tam Yağlı Süt 1 L\n44,90 TL"}]}

    monkeypatch.setattr(m.requests, "post", lambda *a, **k: _FakeResp())
    r200 = client.post(
        "/api/v1/barcode/ocr-label",
        json={"image_base64": "data:image/jpeg;base64," + ("A" * 100)},
        headers=_csrf_headers(client),
    )
    assert r200.status_code == 200
    assert "Pınar" in r200.json()["extracted_query"]
