"""Merkezi fiyat ayrıştırıcı regresyon testleri (audit #1, #69)."""
import pytest
from bs4 import BeautifulSoup

from app.price_utils import is_sane_price, parse_price, parse_price_strict, price_candidates


@pytest.mark.parametrize("raw,expected", [
    ("%10 1.999 TL 1.799 TL", 1799.0),       # Evidea: yüzde + eski + yeni
    ("%101.999 TL1.799 TL", 1799.0),
    ("1.019,991.799,00", 1019.99),           # yapışık TR fiyatlar
    ("1,019.991,799.00", 1019.99),           # yapışık EN fiyatlar
    ("2.499 TL1.999 TL", 1999.0),
    ("49,90 TL", 49.90),
    ("1.299,00 TL", 1299.0),
    ("₺23,50", 23.50),
    ("150", 150.0),
    ("1,299.00", 1299.0),
    ("1.299", 1299.0),
    ("12.5", 12.5),
    ("1 299,90 TL", 1299.90),
    ("1 299,90", 1299.90),
    ("3 Al 2 Öde 199,90 TL", 199.90),
    ("Fiyat: 45 TL", 45.0),
    (99.9, 99.9),
])
def test_parse_price(raw, expected):
    assert parse_price(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", [None, "", "%20", "TL", True])
def test_parse_price_none(raw):
    assert parse_price(raw) is None


def test_percent_is_not_a_candidate():
    assert price_candidates("%15 indirim 200 TL") == [200.0]


def test_sanity_rejects_absurd_values():
    assert parse_price_strict("1.019.991.799") is None
    assert parse_price_strict("0") is None
    assert parse_price_strict(-5) is None
    assert parse_price_strict("49,90") == pytest.approx(49.90)
    assert not is_sane_price(float("nan"))


def test_comparator_and_parser_delegate():
    from app.comparator import parse_price as cp
    from app.parser import parse_price as pp
    from app.scrapers.base import BaseScraper
    for f in (cp, pp, BaseScraper.parse_price):
        assert f("%10 1.999 TL 1.799 TL") == 1799.0


EVIDEA_HTML = """
<div class="product-item"><a href="/p/gri-kasik-6li"><img data-src="x.jpg"></a>
 <div class="product-item__name">Gri Kaşık 6'lı</div>
 <div class="product-item__price"><div class="discount-rate">%10</div>
  <div class="price price--discounted"><span class="price__old"><s>1.999 TL</s></span>
  <span class="price__new"> 1.799 TL </span></div></div></div>
"""


def test_evidea_reads_only_current_price(monkeypatch):
    import app.comparator as c

    class R:
        ok = True
        text = EVIDEA_HTML
    monkeypatch.setattr(c.requests, "get", lambda *a, **k: R())
    out = c.search_evidea("gri kaşık")
    assert out and out[0]["price"] == 1799.0
    assert out[0]["original_price"] == 1999.0


def test_generic_store_parser_thousands():
    """Elle ayrıştıran mağazalar '1.299,90 TL'yi 1 TL / 1,30 TL okuyordu."""
    soup = BeautifulSoup('<span class="price">1.299,90 TL</span>', "html.parser")
    from app.comparator import parse_price as cp
    assert cp(soup.get_text(" ", strip=True)) == pytest.approx(1299.90)


def test_reject_price_outliers():
    from app.comparator import reject_price_outliers
    items = [{"title": f"Gri kaşık {i}", "price": pr, "original_price": None}
             for i, pr in enumerate([1799, 1699, 1699, 1999, 1019991799.0, 2.0])]
    out = reject_price_outliers(items)
    prices = [p["price"] for p in out]
    assert 1019991799.0 not in prices
    assert 2.0 not in prices
    assert len(prices) == 4


def test_reject_outliers_keeps_small_groups_and_zero_prices():
    from app.comparator import reject_price_outliers
    items = [{"price": 100}, {"price": 5000}, {"price": 0}]
    assert len(reject_price_outliers(items)) == 3


def test_absurd_original_price_dropped():
    from app.comparator import reject_price_outliers
    out = reject_price_outliers([{"price": 100, "original_price": 99999}])
    assert out[0]["original_price"] is None


def test_postprocess_drops_concatenated_price():
    from app.comparator import postprocess_search_products
    raw = [
        {"title": "Evidea Gri Kaşık 6'lı", "price": 1019991799.0, "source": "evidea", "url": "https://evidea.com/a"},
        {"title": "Karaca Gri Kaşık 6'lı", "price": 1799.0, "source": "karaca", "url": "https://karaca.com/b"},
        {"title": "English Home Gri Kaşık 6'lı", "price": 1699.0, "source": "englishhome", "url": "https://englishhome.com/c"},
        {"title": "Paşabahçe Gri Kaşık 6'lı", "price": 1599.0, "source": "pasabahce", "url": "https://pasabahce.com/d"},
        {"title": "Madame Coco Gri Kaşık 6'lı", "price": 1499.0, "source": "madamecoco", "url": "https://madamecoco.com/e"},
    ]
    out = postprocess_search_products("gri kaşık", raw)
    assert out and max(p["price"] for p in out) < 10000
