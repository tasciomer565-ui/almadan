"""ASCII yazılmış Türkçe sorgular ve harf yer değiştirme hataları:
mağaza arama motorları "kilifi"yi "kılıfı" ile eşleştirmediği için bu
sorgular canlıda 0 sonuç dönüyordu."""
import pytest

from app.query_intelligence import correct_query, restore_turkish_chars


@pytest.mark.parametrize("query,expected", [
    ("telefon kilifi", "telefon kılıfı"),
    ("laptop cantasi", "laptop çantası"),
    ("camasir makinesi", "çamaşır makinesi"),
    ("dis macunu", "diş macunu"),
    ("kulakliklar", "kulaklıklar"),
    ("sacli bebek", "saçlı bebek"),
    ("dyson supurge", "dyson süpürge"),
])
def test_restore_turkish_chars(query, expected):
    assert restore_turkish_chars(query) == expected


@pytest.mark.parametrize("query", [
    "disney oyuncak", "ice tea", "iphone 15 pro", "casio saat", "kusadasi",
    "telefon kılıfı", "samsung galaxy s24",
])
def test_restore_leaves_foreign_and_already_turkish_words(query):
    assert restore_turkish_chars(query) == query


@pytest.mark.parametrize("query,expected", [
    ("ipohne 15", "iphone 15"),        # komşu harf yer değiştirmesi
    ("kol saati", "kol saati"),        # bilinen kök + ek: "kol saat" olmamalı
    ("gunes kremi", "güneş kremi"),
    ("bulasik deterjani", "bulaşık deterjanı"),
    ("ps5 kol", "ps5 kol"),
    ("kreatin", "kreatin"),
])
def test_correct_query_typos_and_suffixes(query, expected):
    assert correct_query(query) == expected


@pytest.mark.parametrize("query,title,expected", [
    ("nutella 750", "Nutella Kakaolu Fındık Kreması 750 gr", True),
    ("nutella 750", "Nutella 400 Gr", False),
    ("pinar sut 500", "Pınar Süt 500 ml", True),
    ("iphone 15", "Apple 15 ml", False),
    ("rtx 4060", "MSI GeForce RTX 3050 VENTUS 2X XS 8G OC", False),
    ("rtx 4060", "MSI GeForce RTX 5050 8G SHADOW RTX5050 8GB", False),
    ("rtx 4060", "Asus Dual GeForce RTX 4060 OC 8GB", True),
    ("rtx 4060", "Oyuncu Bilgisayarı Ryzen 5 16GB RTX4060", True),
])
def test_bare_numbers_match_measures_and_4digit_models(query, title, expected):
    from app.brands import title_matches_query
    assert title_matches_query(query, title) is expected


@pytest.mark.parametrize("query,title,expected", [
    ("philips airfryer xl", "POPULER Philips HD9257 XL Uyumlu Airfryer Izgara Teli ve Şiş Aksesuarı", False),
    ("samsung galaxy s24", "Samsung Galaxy S24 ile Uyumlu Silikon Kılıf", False),
    ("jbl tune 520bt", "JBL Tune 520BT Android ve iOS Uyumlu Kablosuz Kulaklık", True),
    ("xiaomi powerbank", "Xiaomi 20000 mAh MagSafe Uyumlu Powerbank", True),
    ("akıllı saat", "Huawei Watch Fit 3 iOS Android Uyumlu Akıllı Saat", True),
])
def test_compat_accessories_rejected_real_products_kept(query, title, expected):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is expected


def test_controller_query_does_not_demote_controllers():
    from app.comparator import is_secondary_item
    assert not is_secondary_item("ps5 kol", "BOOD PS5 Kablosuz Oyun Kolu Beyaz")
    assert is_secondary_item("ps5 kol", "PS5 Slim Digital Oyun Konsolu + DualSense Kol")
    assert is_secondary_item("ps5", "Sony DualSense Controller")


@pytest.mark.parametrize("query,title,expected", [
    ("erkek kot pantolon", "DeepSEA Hakiki Deri Erkek Spor Kemer Kısaltılabilir Kot Pantolon Kemeri", False),
    ("erkek kot pantolon", "DeepSEA Erkek Slim Fit Kot Pantolon", True),
    ("duvar boyası", "Filli Boya Duvar Boyası 2.5 L", True),
    ("valiz", "Samsonite Valiz Kılıfı", False),
])
def test_accessory_tail_after_trailing_product_noun(query, title, expected):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is expected


@pytest.mark.parametrize("title,expected", [
    ("Apple iPhone 15 128 GB (Apple Türkiye Garantili)", "official"),
    ("SONY Playstation 5 Dualsense Resmi Distribütör Garantili", "official"),
    ("Sony PS5 Slim Digital Konsol (İthalatçı Garantili)", "importer"),
    ("Apple iPhone 15 128 GB Siyah", None),
    ("2 Yıl Garantili Mouse", None),
])
def test_extract_warranty_type(title, expected):
    from app.comparator import extract_warranty_type
    assert extract_warranty_type(title) == expected


@pytest.mark.parametrize("query,expected", [
    ("iphone 15 128gb", "iphone 15 128 gb"),
    ("coca cola 1lt", "coca cola 1 lt"),
    ("samsung 5g telefon", "samsung 5g telefon"),
    ("rtx4060", "rtx4060"),
])
def test_glued_units_are_split(query, expected):
    assert correct_query(query) == expected


@pytest.mark.parametrize("title,expected", [
    ("Coca Cola 4x1 Lt", 4), ("12x330ml kola", 12), ("Halı 120x180 cm", None),
])
def test_pack_count_n_by_size(title, expected):
    from app.brands import extract_pack_count
    assert extract_pack_count(title) == expected


def test_spec_query_rejects_content_variant_keeps_model_suffix():
    from app.brands import title_matches_query
    assert not title_matches_query("coca cola 1 lt", "Coca-Cola Zero Sugar 1 L")
    assert title_matches_query("coca cola 1 lt", "Coca Cola 1 L")
    assert title_matches_query("ssd 1 tb", "Samsung 990 Pro 1 TB NVMe SSD")


def test_pack_fallback_when_few_singles():
    from app.comparator import postprocess_search_products
    titles = ["Coca Cola 1 lt 4'lü", "Coca Cola Kola Orijinal Tat 1 Lt", "Coca-Cola 1 lt 6 lı",
              "Coca Cola Zero 1 Lt 6 Adet", "Coca Cola 1 Lt X 96 Adet"]
    raw = [{"title": t, "price": 100.0 + i, "source": "s%d" % i, "url": "https://x/%d" % i}
           for i, t in enumerate(titles)]
    kept = [p["title"] for p in postprocess_search_products("coca cola 1 lt", raw)]
    assert kept[0] == "Coca Cola Kola Orijinal Tat 1 Lt"          # tekli önde
    assert "Coca Cola 1 lt 4'lü" in kept and "Coca-Cola 1 lt 6 lı" in kept
    assert "Coca Cola Zero 1 Lt 6 Adet" not in kept               # varyant
    assert "Coca Cola 1 Lt X 96 Adet" not in kept                 # koli


@pytest.mark.parametrize("title,expected", [
    ("Apple iPhone 15 128 GB Siyah", {"color": "Siyah", "storage": "128 GB"}),
    ("Nike Air Force 1 Beyaz Erkek 42 Numara", {"color": "Beyaz", "size": "42"}),
    ("Erkek Kot Pantolon Mavi M Beden", {"color": "Mavi", "size": "M"}),
    ("Samsung 990 Pro 1 TB NVMe SSD", {"storage": "1 TB"}),
    ("Kingston 16 GB DDR4 RAM", {}),
    ("Kahve Makinesi 1.2 L", {}),
])
def test_extract_variant_attrs(title, expected):
    from app.comparator import extract_variant_attrs
    assert extract_variant_attrs(title) == expected


def test_same_store_color_variants_are_recorded():
    from app.comparator import postprocess_search_products
    raw = [
        {"title": "Apple iPhone 15 128 GB Siyah", "price": 50000.0, "source": "amazon", "url": "https://x/1"},
        {"title": "Apple iPhone 15 128 GB Mavi", "price": 51000.0, "source": "amazon", "url": "https://x/2"},
        {"title": "Apple iPhone 15 128 GB Pembe", "price": 49000.0, "source": "amazon", "url": "https://x/3"},
    ]
    out = postprocess_search_products("iphone 15 128 gb", raw)
    assert len(out) == 1 and out[0]["price"] == 49000.0
    assert out[0]["extra_info"]["colors"] == ["Mavi", "Pembe", "Siyah"]
