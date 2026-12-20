"""Dalga C3 regresyon testleri: #101 PNG fırsat paylaşım kartı, #105 kişisel enflasyon,
#106 mağaza istek panosu, #92 kart net fiyat, #96 market sepeti tek/bölünmüş, #97 aktüel katalog modeli."""
from pathlib import Path
from fastapi.testclient import TestClient

from app.catalogs import search_aktuel_catalog
from app.community_features import calculate_personal_inflation
from app.main import app
from app.shopping import calculate_card_net_price, optimize_market_basket


def _csrf_headers(client: TestClient, dev: str = "device-c3-test-01") -> dict[str, str]:
    if not client.cookies.get("csrf_token"):
        client.get("/", headers={"X-Device-ID": dev})
    return {"X-CSRF-Token": client.cookies.get("csrf_token", ""), "X-Device-ID": dev}


def test_personal_inflation_calculation_and_endpoint(monkeypatch, tmp_path):
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)

    # Tek fiş -> henüz hazır değil
    single = calculate_personal_inflation([{"purchased_at": "2026-10-01", "items": [{"title": "Sütaş Süt 1 L", "price": 40.0}]}])
    assert single["ready"] is False

    # İki fişte aynı ürün 40 -> 50 (%25 artış)
    db = st.default_db()
    db["receipts"] = [
        {"owner_id": "device-c3-test-01", "purchased_at": "2026-10-01", "items": [{"title": "Sütaş Süt 1 L", "price": 40.0}]},
        {"owner_id": "device-c3-test-01", "purchased_at": "2026-12-01", "items": [{"title": "Sütaş Süt 1 L", "price": 50.0}]},
    ]
    st.save_db(db)

    client = TestClient(app)
    r = client.get("/api/v1/receipts/personal-inflation", headers={"X-Device-ID": "device-c3-test-01"})
    assert r.status_code == 200
    body = r.json()
    assert body["ready"] is True
    assert body["overall_change_pct"] == 25.0
    assert body["items"][0]["diff_tl"] == 10.0


def test_store_request_board_create_and_vote_dedup(monkeypatch, tmp_path):
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)

    c1 = TestClient(app)
    r_create = c1.post(
        "/api/v1/store-requests",
        json={"store_name": "Macrocenter", "store_url": "macrocenter.com.tr"},
        headers=_csrf_headers(c1, "device-c3-user-01"),
    )
    assert r_create.status_code == 200
    req_id = r_create.json()["id"]
    assert r_create.json()["votes"] == 1

    # Aynı seçmen tekrar oy verirse artmamalı
    r_dup = c1.post(f"/api/v1/store-requests/{req_id}/vote", headers=_csrf_headers(c1, "device-c3-user-01"))
    assert r_dup.status_code == 200
    assert r_dup.json()["already_voted"] is True
    assert r_dup.json()["votes"] == 1

    # Farklı seçmen oy verirse 2 olmalı
    c2 = TestClient(app)
    r_u2 = c2.post(f"/api/v1/store-requests/{req_id}/vote", headers=_csrf_headers(c2, "device-c3-user-02"))
    assert r_u2.status_code == 200
    assert r_u2.json()["votes"] == 2

    rl = c1.get("/api/v1/store-requests")
    assert rl.status_code == 200
    assert rl.json()["requests"][0]["store_name"] == "Macrocenter"


def test_card_net_price_and_basket_single_vs_split():
    # #92: Bonus %5, maks 250 TL, min 500 TL
    under = calculate_card_net_price(300.0, "bonus")
    assert under["discount_tl"] == 0.0 and under["min_spend_met"] is False
    mid = calculate_card_net_price(2000.0, "bonus")
    assert mid["discount_tl"] == 100.0 and mid["net_price"] == 1900.0 and mid["capped"] is False
    capped = calculate_card_net_price(10000.0, "bonus")
    assert capped["discount_tl"] == 250.0 and capped["net_price"] == 9750.0 and capped["capped"] is True

    client = TestClient(app)
    rc = client.get("/api/v1/card-campaigns", params={"price": 2000, "card_id": "bonus"})
    assert rc.status_code == 200
    assert rc.json()["calculation"]["net_price"] == 1900.0

    # #96: Temel market sepeti tek mağaza vs bölünmüş hesaplayıcı doğrulaması
    basket = optimize_market_basket([
        {"name": "Süt 1 L", "quantity": 2, "offers": {"migros": 40.0, "carrefoursa": 55.0}},
        {"name": "Ayçiçek Yağı 5 L", "quantity": 1, "offers": {"migros": 390.0, "carrefoursa": 310.0}},
    ])
    assert basket["single_store"] is not None
    assert basket["split_basket"] is not None
    assert basket["single_store"]["shipping_known"] is True
    assert basket["split_basket"]["total"] <= basket["single_store"]["total"]


def test_aktuel_catalog_searchable_model_and_share_png_ui(monkeypatch, tmp_path):
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)

    db = st.default_db()
    db["aktuel_items"] = [
        {"id": "a1", "store": "bim", "title": "Dost Tam Yağlı Süt 1 L", "price": 32.5, "category": "market"},
        {"id": "a2", "store": "a101", "title": "Sinbo Airfryer 5 L", "price": 1799.0, "category": "tech"},
    ]
    st.save_db(db)

    found = search_aktuel_catalog(db, query="süt", store="bim")
    assert len(found) == 1 and found[0]["store_name"] == "BİM"

    client = TestClient(app)
    ra = client.get("/api/v1/aktuel/search", params={"q": "airfryer"})
    assert ra.status_code == 200
    assert ra.json()["count"] == 1 and ra.json()["items"][0]["store"] == "a101"

    # #101 PNG kart + #105 + #106 UI elemanları doğrulaması (alt rota şablonlarında)
    views_html = Path("public/static/app-views.html").read_text(encoding="utf-8")
    js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert "shareDealAsPngCard" in js and "shareSavingsAsPngCard" in js
    assert 'id="personalInflationCard"' in views_html
    assert 'id="storeRequestBoardCard"' in views_html
