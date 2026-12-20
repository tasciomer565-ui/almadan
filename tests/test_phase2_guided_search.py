"""Faz 2 regresyon testleri: Akıllı Niyet Algılama ve Yönlendirmeli Filtreleme.

- 3 sınıflı niyet sınıflandırıcı: exact / semi_specific / broad
- Kategori taksonomisi: yağ (dinamik dal), tişört (3 adım + bütçe), ruj (3 adım + birim fiyat),
  ve diğer genel kategori kelimeleri (peynir, gömlek, serum, monitör vb.)
- Yarı net sorgular ("Yudum ayçiçek yağı", "MAC ruj", "Mavi siyah tişört"):
  sonuçları engellemeden üstte sadece eksik 1-2 kırılımı döner.
- Kozmetik küçük hacimlerde (<100ml) ₺/ml birim fiyat hesabı + varsayılan unit_asc sıralama.
- /api/search ve /api/search/intent uçları: skip_clarification, min_price/max_price, sort.
"""
from __future__ import annotations

from unittest import mock

from fastapi.testclient import TestClient

from app.comparator import extract_volume_info, unit_label
from app.main import app
from app.search_clarification import classify_query_intent, get_clarification


def test_exact_queries_skip_clarification():
    for q in (
        "iPhone 17 256GB",
        "Philips HD9650",
        "8690506390074",
        "https://www.trendyol.com/apple/iphone-17-p-12345",
        "Yudum Ayçiçek Yağı 5 L",
    ):
        info = classify_query_intent(q)
        assert info["intent"] == "exact", q
        assert info["needs_clarification"] is False, q
        assert get_clarification(q) is None


def test_broad_queries_return_multi_step_guided_wizard():
    # Örnek 1: yağ -> 3 adım + dinamik dal (tereyağı, zeytinyağı, motor yağı) + unit_asc
    yag = classify_query_intent("yağ")
    assert yag["intent"] == "broad"
    assert yag["needs_clarification"] is True
    assert yag["default_sort"] == "unit_asc"
    gf = yag["guided_filter"]
    assert len(gf["steps"]) == 3
    step1_labels = [o["label"] for o in gf["steps"][0]["options"]]
    assert "Ayçiçek Yağı" in step1_labels
    assert any("Zeytinyağı" in l for l in step1_labels)
    assert "Tereyağı" in step1_labels
    assert "Motor Yağı" in step1_labels
    assert "butter" in gf["branches"] and "motor_oil" in gf["branches"]

    # Örnek 2: tişört -> Kime / Kalıp / Renk + Bütçe
    tisort = classify_query_intent("tişört")
    assert tisort["intent"] == "broad"
    assert len(tisort["guided_filter"]["steps"]) == 3
    assert len(tisort["guided_filter"]["budget_options"]) >= 2
    genders = [o["label"] for o in tisort["guided_filter"]["steps"][0]["options"]]
    assert set(["Erkek", "Kadın", "Unisex", "Çocuk"]).issubset(genders)

    # Örnek 3: ruj -> Form/Bitiş / Ton / Marka + unit_asc + bütçe
    ruj = classify_query_intent("ruj")
    assert ruj["intent"] == "broad"
    assert ruj["default_sort"] == "unit_asc"
    assert len(ruj["guided_filter"]["steps"]) == 3
    finishes = [o["label"] for o in ruj["guided_filter"]["steps"][0]["options"]]
    assert "Mat" in finishes and any("Parlak" in f for f in finishes)

    # Kategori taksonomi yedeği: sabit listede olmayan genel kelimeler de çalışmalı
    for generic_q, expected_sort in (("peynir", "unit_asc"), ("gömlek", "price_asc"), ("serum", "unit_asc"), ("monitör", "price_asc")):
        res = classify_query_intent(generic_q)
        assert res["intent"] == "broad", generic_q
        assert res["default_sort"] == expected_sort, generic_q
        assert len(res["guided_filter"]["steps"]) >= 1


def test_semi_specific_queries_return_refinement_chips_without_blocking():
    # "Yudum ayçiçek yağı" -> marka + tür zaten var, yalnızca hacim (1L/2L/5L) çipleri dönmeli
    y = classify_query_intent("Yudum ayçiçek yağı")
    assert y["intent"] == "semi_specific"
    assert y["needs_clarification"] is False
    assert y["default_sort"] == "unit_asc"
    assert len(y["refinement_chips"]) == 1
    assert y["refinement_chips"][0]["step_id"] == "size"

    # "MAC ruj" -> marka zaten var, sadece form & ton kırılımları dönmeli
    r = classify_query_intent("MAC ruj")
    assert r["intent"] == "semi_specific"
    assert r["needs_clarification"] is False
    assert r["default_sort"] == "unit_asc"
    step_ids = [c["step_id"] for c in r["refinement_chips"]]
    assert "finish" in step_ids and "brand" not in step_ids

    # "Mavi siyah tişört" -> marka + renk var, sadece kime & kalıp dönmeli
    t = classify_query_intent("Mavi siyah tişört")
    assert t["intent"] == "semi_specific"
    assert t["needs_clarification"] is False
    t_ids = [c["step_id"] for c in t["refinement_chips"]]
    assert "color" not in t_ids and len(t_ids) >= 1


def test_cosmetic_small_ml_unit_price_calculation():
    assert extract_volume_info("Maybelline Superstay Likit Mat Ruj 5 ml") == (5.0, "ml")
    assert extract_volume_info("La Roche Posay Güneş Kremi 50 ml") == (50.0, "ml")
    assert extract_volume_info("Coca Cola 250 ml") == (0.25, "L")
    assert unit_label("ml") == "₺/ml"


def test_api_search_guided_flow_skip_and_budget():
    client = TestClient(app)

    # 1. /api/search/intent endpoint
    ri = client.get("/api/search/intent", params={"query": "yağ"})
    assert ri.status_code == 200
    assert ri.json()["intent"] == "broad"

    # 2. Broad sorgu -> needs_clarification + guided_filter (scraping çağrılmadan)
    r_broad = client.get("/api/search", params={"query": "tişört"})
    assert r_broad.status_code == 200
    body = r_broad.json()
    assert body["needs_clarification"] is True
    assert body["intent"] == "broad"
    assert len(body["guided_filter"]["steps"]) == 3

    # 3. Early-exit (skip_clarification=true) + budget filter + unit_asc sort
    fake_products = [
        {"title": "Yudum Ayçiçek Yağı 5 L", "price": 500.0, "source": "migros", "url": "https://m/1",
         "extra_info": {"unit_price": 100.0, "unit": "L", "out_of_stock": False}, "labels": []},
        {"title": "Komili Ayçiçek Yağı 2 L", "price": 240.0, "source": "carrefoursa", "url": "https://c/1",
         "extra_info": {"unit_price": 120.0, "unit": "L", "out_of_stock": False}, "labels": []},
        {"title": "Lüks Zeytinyağı 5 L", "price": 1800.0, "source": "n11", "url": "https://n/1",
         "extra_info": {"unit_price": 360.0, "unit": "L", "out_of_stock": False}, "labels": []},
    ]
    with mock.patch("app.comparator.search_products_by_name", return_value=list(fake_products)):
        r_semi = client.get(
            "/api/search",
            params={"query": "Yudum ayçiçek yağı", "max_price": 600, "sort": "unit_asc"},
        )
    assert r_semi.status_code == 200
    data = r_semi.json()
    assert data["intent"] == "semi_specific"
    assert len(data["refinement_chips"]) == 1
    assert data["applied_sort"] == "unit_asc"
    # 1800 TL'lik ürün bütçe filtresiyle (max_price=600) elenmiş olmalı, 5L (100 TL/L) ilk sırada olmalı
    assert len(data["products"]) == 2
    assert data["products"][0]["title"] == "Yudum Ayçiçek Yağı 5 L"
