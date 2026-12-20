"""Faz 4 regresyon testleri: Güven metrikleri, dil tutarlılığı, konum tespiti ve PWA Share Target.

- /trend: 100 altındaki arama sayaçları ('5 arama', '9 arama') gizlenir, 'Yükselişte' gösterilir.
- /rekortmenler: dip fiyatı 225 TL olup şu an 354 TL olan ürün asla çıkmaz; 30-90 gün filtresi uygulanır.
- Desteklenen mağaza listesi erişilebilir <ul><li> ile ayrılmış (bitişik 'BİMA101ŞOK' yok).
- Dil ve mikro metin: 'sen' dili tutarlılığı, ASCII yazım hatası ('hazirlaniyor') yok.
- Konum seçici: 5 ilçelik sabit tablo kaldırıldı, /api/v1/locations/detect GPS ve IP tespiti çalışır.
- manifest.json & manifest.webmanifest: Web Share Target API tanımlı.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as m
import app.price_history as ph


client = TestClient(m.app)


def test_trend_hides_low_search_counts_and_shows_rising_badge(monkeypatch):
    monkeypatch.setattr(m, "_read_search_terms", lambda **k: [
        ("iphone 17", 5),
        ("airfryer", 9),
        ("yudum 5l", 145),
    ])
    r = client.get("/trend")
    assert r.status_code == 200
    assert "5 arama" not in r.text
    assert "9 arama" not in r.text
    assert "Yükselişte" in r.text
    assert "145+ arama" in r.text


def test_rekortmenler_rejects_above_dip_price_even_if_injected(monkeypatch):
    monkeypatch.setattr(ph, "get_biggest_movers", lambda limit=24: [
        # Dip 225 TL ama şu an 354 TL -> kesinlikle filtrelenmeli!
        {
            "title": "Sahte Rekortmen Ürün", "source": "n11",
            "last_price": 354.0, "previous_price": 450.0, "min_price": 225.0,
            "previous_at": "2026-12-01T10:00:00", "last_at": "2026-12-12T10:00:00",
            "change_pct": 21.3,
        },
        # Gerçek dip fırsat (799 == min 799 < 999)
        {
            "title": "Gerçek Dip Fırsat", "source": "amazon",
            "last_price": 799.0, "previous_price": 999.0, "min_price": 799.0,
            "previous_at": "2026-12-05T10:00:00", "last_at": "2026-12-12T10:00:00",
            "change_pct": 20.0,
        },
    ])
    r = client.get("/rekortmenler")
    assert r.status_code == 200
    assert "Sahte Rekortmen Ürün" not in r.text
    assert "Gerçek Dip Fırsat" in r.text


def test_supported_stores_uses_accessible_list_not_concatenated_spans():
    html = Path("public/static/index.html").read_text(encoding="utf-8")
    assert '<ul class="supported-stores-list"' in html
    assert "<li>BİM</li> <li>A101</li> <li>ŞOK</li>" in html
    # Düz metin çıkarıldığında mağaza isimleri bitişik olmamalı
    panel_m = re.search(r'id="supportedStoresPanel"[\s\S]*?</div>\s*</div>\s*</div>', html)
    assert panel_m
    plain = re.sub(r"<[^>]+>", "", panel_m.group(0))
    assert "BİMA101" not in plain and "BİMŞOK" not in plain and "ŞOKMigros" not in plain


def test_turkish_microcopy_and_sen_tone_consistency():
    index_html = Path("public/static/index.html").read_text(encoding="utf-8")
    views_html = Path("public/static/app-views.html").read_text(encoding="utf-8")
    js = Path("public/static/app.js").read_text(encoding="utf-8")

    for text in (index_html, views_html, js):
        assert "hazirlaniyor" not in text.lower()
    for bad_siz in (
        "ekleyebilirsiniz",
        "girebilirsiniz",
        "Elinizdeki",
        "Almadan'a Hoş Geldiniz",
        "İlginizi Çekebilecekler",
        "Bunu mu demek istediniz",
        "Size en yakın popüler",
        "Yerel sepetinize geçildi",
        "Ebat/Miktar Seçin",
        "Özel Ebat Girin",
    ):
        assert bad_siz not in index_html, bad_siz
        assert bad_siz not in views_html, bad_siz
        assert bad_siz not in js, bad_siz


def test_location_detect_gps_and_ip_and_no_5_district_table():
    js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert "STORE_BRANCHES_JS" not in js
    assert "function detectTrUserLocation(" in js

    r_gps = client.get("/api/v1/locations/detect", params={"lat": 38.42, "lon": 27.14})
    assert r_gps.status_code == 200
    assert r_gps.json()["detected"] is True
    assert r_gps.json()["province"] == "İzmir"
    assert r_gps.json()["source"] == "gps"

    r_ip = client.get("/api/v1/locations/detect", headers={"x-vercel-ip-city": "Ankara"})
    assert r_ip.status_code == 200
    assert r_ip.json()["detected"] is True
    assert r_ip.json()["province"] == "Ankara"
    assert r_ip.json()["source"] == "ip"


def test_pwa_manifests_define_web_share_target():
    for fname in ("manifest.json", "manifest.webmanifest"):
        data = json.loads(Path("public/static", fname).read_text(encoding="utf-8"))
        st = data.get("share_target")
        assert isinstance(st, dict), fname
        assert st["action"] == "/ara"
        assert st["method"] == "GET"
        assert set(st["params"].keys()) >= {"title", "text", "url"}
