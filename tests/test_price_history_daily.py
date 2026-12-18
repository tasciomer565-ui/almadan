"""/fiyat fiyat geçmişi (audit #61): geçmiş Supabase'den tek istekte, gün
bazında alınır; grafik TR biçimli fiyat ve gün aralığı gösterir."""
from unittest.mock import MagicMock, patch

from app import price_history as ph


def _resp(rows):
    r = MagicMock()
    r.ok = True
    r.json.return_value = rows
    return r


def test_daily_histories_single_request_last_price_per_day():
    products = [{"title": "Nutella 750 gr", "source": "n11"}, {"title": "Nutella 400 gr", "source": "amazon"}]
    k1 = ph.make_product_key("Nutella 750 gr", "n11")
    rows = [
        {"product_key": k1, "price": 200, "recorded_at": "2026-12-01T08:00:00+00:00"},
        {"product_key": k1, "price": 190, "recorded_at": "2026-12-01T20:00:00+00:00"},
        {"product_key": k1, "price": 185, "recorded_at": "2026-12-05T10:00:00+00:00"},
    ]
    with patch.object(ph, "_enabled", return_value=True), \
            patch.object(ph.requests, "get", return_value=_resp(rows)) as get:
        out = ph.get_daily_histories(products)
    assert get.call_count == 1
    assert out[k1] == [{"date": "2026-12-01", "price": 190.0}, {"date": "2026-12-05", "price": 185.0}]


def test_daily_histories_disabled_or_error_returns_empty():
    with patch.object(ph, "_enabled", return_value=False):
        assert ph.get_daily_histories([{"title": "x", "source": "y"}]) == {}
    with patch.object(ph, "_enabled", return_value=True), \
            patch.object(ph.requests, "get", side_effect=OSError("down")):
        assert ph.get_daily_histories([{"title": "x", "source": "y"}]) == {}


def test_history_svg_caption_uses_tr_format_and_day_span():
    from app.main import _render_price_history_svg
    html = _render_price_history_svg([{"date": "2026-11-01", "price": 1234.5}, {"date": "2026-12-01", "price": 990.0}])
    assert "son 30 gün" in html
    assert "990,00 ₺" in html and "1.234,50 ₺" in html
    assert _render_price_history_svg([{"date": "2026-11-01", "price": 10.0}]) == ""


def test_price_page_toolbar_client_side_only():
    from app.main import _price_page_toolbar_html
    products = [{"title": f"Ürün {i}", "price": 100 + i, "source": src}
                for i, src in enumerate(["n11", "amazon", "n11"])]
    html = _price_page_toolbar_html(products)
    assert 'id="priceSort"' in html and 'id="priceStoreFilter"' in html
    assert "display:none" in html          # JS kapalıyken gizli
    assert "DOMContentLoaded" in html      # grid'den önce yerleşse de çalışır
    assert "href=" not in html             # yeni URL/parametre üretmez
    assert _price_page_toolbar_html(products[:2]) == ""


def test_gtin_checksum_and_api_rejects_mistyped_barcode():
    from app.comparator import BARCODE_DATABASE, is_valid_gtin
    assert is_valid_gtin("5449000000996") and is_valid_gtin("012345678905") and is_valid_gtin("96385074")
    assert not is_valid_gtin("8690632085013")
    # Yerel tohumda kontrol hanesi geçersiz (uydurma) kod kalmasın.
    assert all(is_valid_gtin(code) for code in BARCODE_DATABASE)
    from app.main import api_barcode_lookup
    res = api_barcode_lookup("8690632085013")
    assert res["found"] is False and res["invalid_checksum"] is True
