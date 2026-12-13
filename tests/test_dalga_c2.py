"""Dalga C2 regresyon testleri: #79 B2B anahtar kota/rotasyon, #107 ölü link temizleyici,
#89 FeedProvider (XML/CSV/JSON), #98 AffiliateLinkWrapper."""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.b2b_keys import (
    create_b2b_key,
    enforce_b2b_quota_and_log,
    get_active_local_b2b_key,
    get_b2b_usage_summary,
    rotate_b2b_key,
)
from app.feeds import AffiliateLinkWrapper, get_feed_provider
from app.link_checker import check_product_link, clean_dead_product_links
from app.main import app


def test_b2b_key_creation_quota_usage_and_rotation(monkeypatch, tmp_path):
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)

    created = create_b2b_key("Ortak Test", daily_quota=2, per_minute_limit=10)
    assert created["api_key"].startswith("alm_")
    h1 = created["key_hash"]
    assert get_active_local_b2b_key(h1) is not None

    # 2 istek geçmeli, 3. istek günlük kotadan 429 yemeli
    enforce_b2b_quota_and_log(h1, "/api/v1/products/lookup", daily_quota=2, per_minute_limit=10)
    enforce_b2b_quota_and_log(h1, "/api/v1/products/lookup", daily_quota=2, per_minute_limit=10)
    with pytest.raises(HTTPException) as exc:
        enforce_b2b_quota_and_log(h1, "/api/v1/products/lookup", daily_quota=2, per_minute_limit=10)
    assert exc.value.status_code == 429

    summary = get_b2b_usage_summary()
    assert any(k["today_requests"] == 2 for k in summary["keys"])

    # Rotasyon eski anahtarı pasife çekip yeni aktif anahtar üretmeli
    rotated = rotate_b2b_key(h1)
    assert get_active_local_b2b_key(h1) is None
    assert get_active_local_b2b_key(rotated["key_hash"]) is not None


def test_dead_link_checker_deactivates_404_and_keeps_live(monkeypatch, tmp_path):
    import app.link_checker as lc
    import app.storage as st
    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)
    monkeypatch.setattr(lc, "is_public_product_url", lambda u: True)

    db = st.default_db()
    db["products"] = [
        {"id": "p1", "title": "Canlı Ürün", "canonical_url": "https://example.com/ok", "active": True},
        {"id": "p2", "title": "Silinmiş Ürün", "canonical_url": "https://example.com/gone", "active": True},
        {"id": "p3", "title": "Stoksuz Ürün", "canonical_url": "https://example.com/oos", "active": True},
    ]
    st.save_db(db)

    class _Resp:
        def __init__(self, code, text=""):
            self.status_code = code
            self.text = text

    def fake_req(method, url, **kwargs):
        if url.endswith("/gone"):
            return _Resp(404)
        if url.endswith("/oos"):
            return _Resp(405) if method == "HEAD" else _Resp(200, "<html>Bu ürün stokta yok</html>")
        return _Resp(200, "<html>Aktif ürün</html>")

    res = clean_dead_product_links(limit=10, http_request=fake_req)
    assert res["checked"] == 3
    assert res["alive"] == 1
    assert res["deactivated"] == 2

    updated = {p["id"]: p for p in st.load_db()["products"]}
    assert updated["p1"]["active"] is True
    assert updated["p2"]["active"] is False and updated["p2"]["deactivated_reason"] == "http_404"
    assert updated["p3"]["active"] is False and updated["p3"]["deactivated_reason"] == "out_of_stock_marker"

    # SSRF / lokal URL reddedilmeli
    monkeypatch.setattr(lc, "is_public_product_url", lambda u: False)
    assert check_product_link("http://127.0.0.1/secret")["reason"] == "unsafe_url"


def test_feed_providers_xml_csv_json_and_affiliate_wrapper(monkeypatch):
    json_raw = '[{"title":"Apple AirPods Pro 2","price":"8999,90","url":"https://www.amazon.com.tr/dp/B0TEST","gtin":"0194253397168"}]'
    csv_raw = "title,price,url,availability\nYudum Ayçiçek Yağı 5 L,329.50,https://www.trendyol.com/p-1,in stock\nBozuk Ürün,0,https://x.com/2,in stock"
    xml_raw = "<catalog><product><title>Philips Airfryer XXL</title><price>5499</price><url>https://www.hepsiburada.com/p-9</url></product></catalog>"

    jp = get_feed_provider("json", "amazon").parse(json_raw)
    cp = get_feed_provider("csv", "trendyol").parse(csv_raw)
    xp = get_feed_provider("xml", "hepsiburada").parse(xml_raw)

    assert len(jp) == 1 and jp[0].price == 8999.90 and jp[0].gtin == "0194253397168"
    assert len(cp) == 1 and cp[0].price == 329.50
    assert len(xp) == 1 and xp[0].title == "Philips Airfryer XXL"

    monkeypatch.setenv("AFFILIATE_TAG_AMAZON", "almadan-21")
    wrapped = AffiliateLinkWrapper.wrap("https://www.amazon.com.tr/dp/B0TEST?th=1", "amazon")
    assert "tag=almadan-21" in wrapped and "th=1" in wrapped

    client = TestClient(app)
    r = client.get("/api/v1/affiliate/wrap", params={"url": "https://www.amazon.com.tr/dp/B0TEST", "source": "amazon"})
    assert r.status_code == 200
    assert "tag=almadan-21" in r.json()["wrapped_url"]
