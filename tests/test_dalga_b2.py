"""Dalga B2 regresyon testleri: #49 modüler ana sayfa, #63 masaüstü/mobil menü tutarlılığı,
#57 düzenlenebilir fiş OCR tablosu, #58 anonim vs hesap bilgi şeridi,
#61/#91 30/90 günlük fiyat geçmişi + sparkline, #104 tüketim birim fiyat varsayılan sıralama."""
import re
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app


def test_desktop_and_mobile_nav_labels_are_consistent():
    html = Path("public/static/index.html").read_text(encoding="utf-8")
    desktop_m = re.search(r'<nav class="desktop-nav"[\s\S]*?</nav>', html)
    mobile_m = re.search(r'<nav class="mobile-nav"[\s\S]*?</nav>', html)
    assert desktop_m and mobile_m
    desktop_labels = [
        re.sub(r"<[^>]+>", "", m).strip()
        for m in re.findall(r"<(?:a|button)[^>]*>([\s\S]*?)</(?:a|button)>", desktop_m.group(0))
    ]
    mobile_labels = [re.sub(r"<[^>]+>", "", m).strip() for m in re.findall(r"<span[^>]*>([\s\S]*?)</span>", mobile_m.group(0))]
    assert desktop_labels == mobile_labels
    assert "Sepet &amp; Fiş" in mobile_labels


def test_discover_tabs_and_account_sync_banners_exist():
    html = Path("public/static/index.html").read_text(encoding="utf-8")
    views_html = Path("public/static/app-views.html").read_text(encoding="utf-8")
    js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert 'id="discoverModuleTabs"' in html
    assert "switchDiscoverTab" in js
    assert 'data-sync-banner="tracking"' in views_html
    assert 'data-sync-banner="cart"' in views_html
    assert "function updateAccountSyncBanners(" in js


def test_editable_ocr_verification_table_and_unit_default_sort():
    js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert "receipt-verify-table" in js
    assert "function updatePendingReceiptItem(" in js
    assert "function addPendingReceiptItem(" in js
    assert "isConsumableDefault" in js
    assert "renderInlineSparklineSvg" in js


def test_price_history_30_90_days_and_batch_endpoint(monkeypatch, tmp_path):
    import app.price_history as ph
    import app.storage as st

    monkeypatch.setattr(st, "DB_FILE", tmp_path / "db.json")
    monkeypatch.setattr(st, "supabase_enabled", lambda: False)

    fake_pts = [
        {"price": 120.0, "seen_at": "2026-11-15T10:00:00Z"},
        {"price": 110.0, "seen_at": "2026-11-25T10:00:00Z"},
        {"price": 99.0, "seen_at": "2026-12-10T10:00:00Z"},
    ]
    monkeypatch.setattr(
        ph,
        "get_daily_histories",
        lambda items, days=90: {ph.make_product_key(i["title"], i["source"]): fake_pts for i in items},
    )

    client = TestClient(app)
    r30 = client.get("/api/products/price-history", params={"product_key": "migros::Süt 1 L", "days": 30})
    assert r30.status_code == 200
    body = r30.json()
    assert body["days"] == 30
    assert len(body["history"]) == 3
    assert body["summary"]["min_price"] == 99.0
    assert body["summary"]["max_price"] == 120.0
    assert body["summary"]["change_pct"] == -17.5

    client.get("/")
    csrf = client.cookies.get("csrf_token", "")
    rb = client.post(
        "/api/v1/products/price-histories",
        json={"items": [{"source": "migros", "title": "Süt 1 L"}], "days": 90},
        headers={"X-CSRF-Token": csrf},
    )
    assert rb.status_code == 200
    assert rb.json()["days"] == 90
    assert len(rb.json()["histories"]["migros::Süt 1 L"]) == 3
