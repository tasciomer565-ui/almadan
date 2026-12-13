"""Eşleştirme/kategori kilidi regresyonları (audit #3-#7, #70, #71)."""
import pytest

from app.comparator import (
    extract_volume_info,
    has_age_group_conflict,
    has_garment_conflict,
    is_holder_or_organizer,
    is_logical_product,
    postprocess_search_products,
)


def _mk(titles):
    return [{"title": t, "price": 100 + i * 10, "source": f"s{i % 4}", "url": f"https://x{i}.com/{i}"}
            for i, t in enumerate(titles)]


@pytest.mark.parametrize("query,title,ok", [
    # 20+ gerçek vaka: kategori kilidi ve negatif kurallar
    ("erkek jeans", "Örgü Erkek Bere", False),
    ("erkek jeans", "Mavi Jeans Erkek Tişört", False),
    ("erkek jeans", "Mavi Jeans Erkek Eşofman Altı", False),
    ("erkek jeans", "Erkek Kot Ceket", False),
    ("erkek jeans", "Levi's 501 Erkek Jean Pantolon", True),
    ("erkek jeans", "Mavi Marcus Erkek Jeans", True),
    ("pembe elbise", "Kız Çocuk Pembe Elbise", False),
    ("pembe elbise", "Bebek Pembe Elbise Tüllü", False),
    ("pembe elbise", "Pembe Elbise 5-6 Yaş", False),
    ("pembe elbise", "Kadın Pembe Midi Elbise", True),
    ("kız çocuk elbise", "Kız Çocuk Pembe Elbise", True),
    ("kız çocuk elbise", "Kadın Pembe Midi Elbise", False),
    ("kaşık", "Bambu Kaşıklık", False),
    ("kaşık", "Kaşık Organizer", False),
    ("kaşık", "Paslanmaz Çelik Yemek Kaşığı 6'lı", True),
    ("kaşık", "Tatlı Kaşığı 12'li", True),
    ("tuz", "Seramik Tuzluk", False),
    ("kitap", "Kitaplık 5 Raflı", False),
    ("kitap", "Suç ve Ceza Kitabı", True),
    ("iphone 15", "iPhone 15 Kılıf Şeffaf", False),
    ("iphone 15", "iPhone 15 Ekran Koruyucu", False),
    ("iphone 15", "iPhone 15 Şarj Kablosu", False),
    ("kadın sneaker", "Kız Çocuk Sneaker", False),
    ("erkek mont", "Erkek Şişme Mont", True),
])
def test_category_lock(query, title, ok):
    assert is_logical_product(query, title) is ok


def test_postprocess_keeps_softened_nouns():
    out = postprocess_search_products("kaşık", _mk([
        "Paslanmaz Çelik Yemek Kaşığı 6'lı", "Bambu Kaşıklık", "Kaşık Organizer", "Tatlı Kaşığı 12'li",
    ]))
    titles = [p["title"] for p in out]
    assert "Paslanmaz Çelik Yemek Kaşığı 6'lı" in titles
    assert "Tatlı Kaşığı 12'li" in titles
    assert "Bambu Kaşıklık" not in titles


def test_helpers_direct():
    assert has_garment_conflict("erkek jeans", "Mavi Jeans Tişört")
    assert not has_garment_conflict("tişört", "Mavi Jeans Tişört")
    assert has_age_group_conflict("elbise", "Kız Çocuk Elbise")
    assert not has_age_group_conflict("bebek bezi", "Prima Bebek Bezi")  # giyim değil
    assert is_holder_or_organizer("kalem", "Metal Kalemlik")
    assert not is_holder_or_organizer("kalem", "Kalemlik ve 12 Kalem Seti")


@pytest.mark.parametrize("title,expected", [
    ("Sütaş Süt 6x1 L", (6.0, "L")),
    ("Erikli Su 12x0,5 L", (6.0, "L")),
    ("Ülker Çikolata 4x80 g", (0.32, "kg")),
    ("Fairy 1,5 L 2'li Paket", (3.0, "L")),
    ("Ariel 40 Yıkama", (40.0, "yıkama")),
    ("Selpak Tuvalet Kağıdı 32 Rulo", (32.0, "rulo")),
    ("Prima Bebek Bezi 4 Numara 60 Adet", (60.0, "adet")),
    ("Yumurta 30'lu", (30.0, "adet")),
    ("Samsung Galaxy A17 5G 128GB", None),
    ("Apple iPhone 15 128 GB", None),
    ("Kingston NV2 1 TB NVMe SSD", (1000.0, "GB")),
])
def test_unit_engine(title, expected):
    v = extract_volume_info(title)
    if expected is None:
        assert v is None
        return
    assert v[1] == expected[1] and v[0] == pytest.approx(expected[0])


def test_unit_price_fields_exposed():
    out = postprocess_search_products("süt", [
        {"title": "Sütaş Süt 6x1 L", "price": 180, "source": "a", "url": "https://a.com/1"},
        {"title": "Pınar Süt 1 L", "price": 35, "source": "b", "url": "https://b.com/1"},
    ])
    assert all(p.get("unit_label") == "₺/L" for p in out)
    six = next(p for p in out if "6x1" in p["title"])
    assert six["unit_price"] == pytest.approx(30.0)


@pytest.mark.parametrize("query,title,ok", [
    ("kaşık", "5gr Fladen Nidingen Lüfer Kaşığı F771", False),
    ("kaşık", "Effe Psycho Sprat Jig Kaşık HG1875 - 60 GR", False),
    ("kaşık", "Mien Akasya Kaşık Altlığı", False),
    ("kaşık", "Karaca Flame Servis Kaşığı", True),
])
def test_live_kasik_noise(query, title, ok):
    assert is_logical_product(query, title) is ok


def test_yenilio_is_refurbished():
    from app.comparator import is_refurbished_title
    assert is_refurbished_title("iPhone 15 128GB MTP53TU/A - Yenilio B Kalite")


@pytest.mark.parametrize("raw,clean", [
    ("Nike SportswearIndigo Erkek", "Nike Sportswear Indigo Erkek"),
    ("BrooklynAtlet", "Brooklyn Atlet"),
    ("Nike VictoryDri-FIT Tişört", "Nike Victory Dri-FIT Tişört"),
    ("Pamuklu Tişört%100 Pamuk", "Pamuklu Tişört %100 Pamuk"),
    ("Dısney Lılo & Stıtch Tişört", "Disney Lilo & Stitch Tişört"),
    ("U.s. Polo Assn. Erkek", "U.S. Polo Assn. Erkek"),
    ("Çorap 2'Li Paket", "Çorap 2'li Paket"),
    ("Chıno   Erkek Natural Jean", "Chino Erkek Natural Jean"),
    ("Apple iPhone 15 128GB", "Apple iPhone 15 128GB"),
    ("AirPods Pro", "AirPods Pro"),
    ("Kırmızı Elbise", "Kırmızı Elbise"),
])
def test_sanitize_product_title(raw, clean):
    from app.comparator import sanitize_product_title
    assert sanitize_product_title(raw) == clean


SUPP_HTML = """<div class="product-wrapper"><div class="product-names">
<a class="product-name" data-name="Supplementler.com Whey Protein 2000 Gr" data-price="5499,0"
 href="/urun/supplementlercom-whey-protein-2000-gr-8349">Supplementler.com Whey Protein 2000 Gr</a></div>
<div class="product-price-productbox">5499 TL</div></div>"""

CASPER_HTML = """<div class="v-product-card" data-price="57954.337078652" data-sellable="1">
<a href="/casper-nirvana-s200-p-199-1"><img class="product-image" src="https://file.casper.com.tr/x.webp"></a>
<div class="v-title">Casper Nirvana S200</div><div class="v-code">S200.1342</div>
<ul class="v-part-list"><li>Intel Core i5</li><li>FreeDOS</li></ul>
<img alt="6 taksit" src="/assets/installment-6.png"></div>"""


@pytest.mark.parametrize("fn,html,title_part,price", [
    ("search_supplementler", SUPP_HTML, "Whey Protein 2000 Gr", 5499.0),
    ("search_casper", CASPER_HTML, "Casper Nirvana S200", 57954.34),
])
def test_rewritten_store_parsers(monkeypatch, fn, html, title_part, price):
    import app.comparator as c

    class R:
        ok = True
        text = html
    monkeypatch.setattr(c.requests, "get", lambda *a, **k: R())
    out = getattr(c, fn)("x")
    assert out and title_part in out[0]["title"] and out[0]["price"] == price
    assert "taksit" not in out[0]["title"]


@pytest.mark.parametrize("query,title,ok", [
    ("ps5", "Razer Kaira PS5 Kablosuz Oyuncu Kulaklığı", False),
    ("ps5", "Invincible VS PS5 Oyun", False),
    ("ps5", "Sony DualSense PS5 Mavi Oyun Kolu", False),
    ("ps5", "PlayStation 5 Slim Standart Edition 1TB", True),
    ("ps5", "PS5 Slim Digital 825 GB SSD Oyun Konsolu", True),
    ("ps5 oyun kolu", "Sony DualSense PS5 Mavi Oyun Kolu", True),
])
def test_console_accessories_and_aliases(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


def _raw(rows):
    return [{"title": t, "price": p, "source": s, "url": u or f"https://x.example/{i}"}
            for i, (t, p, s, u) in enumerate(rows)]


def test_ps5_and_playstation5_queries_match_each_other():
    from app.comparator import postprocess_search_products as pp
    rows = [("PlayStation 5 Slim Standart Edition 1TB", 53599, "n11", None),
            ("PS5 Slim Digital 825 GB SSD Oyun Konsolu", 50440, "pazarama", None)]
    for q in ("ps5", "playstation 5"):
        assert len(pp(q, _raw(rows))) == 2, q


def test_tv_alias_matches_televizyon():
    from app.comparator import postprocess_search_products as pp
    out = pp("samsung tv", _raw([("Samsung 55 inç 4K Smart Televizyon", 24999, "n11", None),
                                 ("Samsung Galaxy Buds", 2999, "amazon", None)]))
    assert [p["title"] for p in out] == ["Samsung 55 inç 4K Smart Televizyon"]


def test_book_results_dropped_for_product_queries_but_kept_for_book_queries():
    from app.comparator import postprocess_search_products as pp
    rows = [("Kedi Beslenmesi ve Kedi Maması (Kedi Yemek Kitabı)", 154, "dr", "https://www.dr.com.tr/ekitap/kedi-x"),
            ("Trendline Kuzu Etli Yetişkin Kedi Maması 1 kg", 137, "amazon", None),
            ("Enjoy Tavuklu Yetişkin Kedi Maması 1 Kg", 211, "pazarama", None)]
    titles = [p["title"] for p in pp("kedi maması", _raw(rows))]
    assert not any("Kitabı" in t for t in titles) and len(titles) == 2
    book_only = pp("kedi maması kitabı", _raw(rows[:1]))
    assert len(book_only) == 1


@pytest.mark.parametrize("query,title,ok", [
    ("airpods", "Movenchy - 340 - Airpods Tesna Pro 2 Aktif Gürültü Engelleyici", False),
    ("airpods", "Apple AirPods 4 Bluetooth Kulaklık", True),
    ("airpods", "Apple AirPods Pro Uyumlu Şarj Kutusu", False),
    ("airpods uyumlu kulaklık", "Movenchy Airpods Tesna Pro 2 Kulaklık", True),
    ("galaxy buds", "Samsung Galaxy Buds3 Pro", True),
])
def test_brand_locked_lines_reject_replicas(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


@pytest.mark.parametrize("query,expected", [
    ("ps5 kol", "ps5 kol"),          # eskiden "ps5 kola"
    ("kask", "kask"),                # eskiden "kasik"
    ("kreatin", "kreatin"),          # eskiden "keratin"
    ("s24 ultra", "s24 ultra"),
    ("samsng telefon", "samsung telefon"),
    ("iphne 15", "iphone 15"),
    ("telfon", "telefon"),
])
def test_query_corrector_keeps_short_and_known_words(query, expected):
    from app.query_intelligence import correct_query
    assert correct_query(query) == expected


@pytest.mark.parametrize("query,title,ok", [
    ("ps5 kol", "Sony Playstation 5 Dualsense Controller PS5 Kol Beyaz", True),
    ("ps5 kol", "Sony Slim Digital 825 GB PS5 Konsol", False),
    ("ps5 kol", "Sony Playstation 5 Digital 825 GB (İthalatçı Garantili)", False),
    ("xbox kulaklık", "Xbox Series S 512 GB Konsol", False),
    ("ps5", "PlayStation 5 Slim Konsol 1 TB", True),
    ("ps5 oyun", "EA Sports FC 25 PS5 Oyun", True),
])
def test_console_accessory_queries_exclude_consoles(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


@pytest.mark.parametrize("query,title,holder", [
    ("tuvalet kağıdı", "Tuvalet Kağıtlığı", True),
    ("tuvalet kağıdı", "Papia 3 Katlı Tuvalet Kağıdı 32 Rulo", False),
    ("tuvalet kağıtlığı", "Tuvalet Kağıtlığı", False),
    ("diş macunu", "Diş Macunluğu", True),
])
def test_holder_filter_handles_turkish_possessive_and_softening(query, title, holder):
    from app.comparator import is_holder_or_organizer
    assert is_holder_or_organizer(query, title) is holder


@pytest.mark.parametrize("query,title,ok", [
    ("bebek maması", "Hipp 2 Organik Combiotic Devam Sütü 350GR Bebek Maması", True),
    ("bebek maması", "TommyBaby Oyun Piknik Mama Koltuğu Bebek Mama Oturağı", False),
    ("bebek maması", "baby plus Vakumlu Çift Taraflı Bebek Mama Saklama Termosu 450 ml", False),
    ("mama sandalyesi", "Mama Sandalyesi Ahşap", True),
    ("kahve", "Kiwi Filtre Kahve Makinesi", False),
    ("kahve makinesi", "Kiwi Filtre Kahve Makinesi", True),
    ("su", "Arzum Su Isıtıcı", False),
    ("SU", "ERİKLİ SU 5 L", True),
    ("çay", "Karaca Çaydanlık Seti", False),
    ("süt", "Philips Süt Köpürtücü", False),
])
def test_consumable_queries_exclude_apparatus(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


@pytest.mark.parametrize("query,title,ok", [
    ("bebek maması", "Monster High Koleksiyon - Wednesday Addams Bebek JNJ91", False),
    ("bebek maması", "Aptamil 1 Bebek Sütü 350 Gr", True),
    ("bebek şampuanı", "Barbie Oyuncak Bebek Saç Bakım Seti", False),
    ("oyuncak bebek", "Barbie Bebek", True),
    ("zeytin yağı", "Komili Riviera Zeytinyağı 1 L", True),
])
def test_consumable_queries_exclude_toys(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


@pytest.mark.parametrize("query,title,ok", [
    # Alt dize eşleşmesi doğru ürünleri eliyordu
    ("elbise", "Askılı Saten Midi Elbise", True),
    ("akıllı saat", "Xiaomi Akıllı Saat Silikon Kordonlu", True),
    ("saklama kabı", "Kapaklı Saklama Kabı 3 lü", True),
    ("bot", "Vidalı Topuklu Kadın Bot", True),
    ("robot süpürge", "Roborock Kendi Kendini Temizleme Özellikli Robot Süpürge", True),
    # Aksesuarlar yine elenir
    ("iphone 15", "iPhone 15 Kılıf Şeffaf", False),
    ("akıllı saat", "Akıllı Saat Kordonu 22mm", False),
    ("iphone 15", "iPhone 15 Ekran Temizleme Seti", False),
    # Parça/aksesuar (iyelik ekli)
    ("camasir makinesi", "Enda Home Üst Dolaplı Çamaşır Makinesi Dolabı -Beyaz", False),
    ("çamaşır makinesi dolabı", "Enda Home Çamaşır Makinesi Dolabı", True),
    ("kablosuz kulaklik", "Polham Bluetooth Ses Alıcı TV İçin Kablosuz Kulaklık Adaptörü", False),
    ("usb kablo", "Anker USB-C Kablosu 1 m", True),
    ("süpürge", "Philips Süpürge Filtresi", False),
    ("süpürge filtresi", "Philips Süpürge Filtresi", True),
    ("diş fırçası", "Oral-B Diş Fırçası Yedek Başlığı 4 lü", False),
])
def test_accessory_terms_use_word_boundaries(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


@pytest.mark.parametrize("raw,clean", [
    ("U.S. Polo Assn. U.S. Polo Assn. Kadın Lacivert Elbise", "U.S. Polo Assn. Kadın Lacivert Elbise"),
    ("Pierre Cardin Kadın Nubuk Bot Taba Taba", "Pierre Cardin Kadın Nubuk Bot Taba"),
    ("Bora Bora Plaj Havlusu", "Bora Bora Plaj Havlusu"),
])
def test_sanitizer_removes_repeated_phrases(raw, clean):
    from app.comparator import sanitize_product_title
    assert sanitize_product_title(raw) == clean


@pytest.mark.parametrize("query,title,ok", [
    ("iphone 16 pro max 256", "Apple iPhone 16 Pro Max 256 GB (Apple Türkiye Garantili)", True),
    ("iphone 16 pro max 256", "İphone 16 Pro Max 256gb Myww3tu/a", True),
    ("iphone 16 pro max 256", "Apple iPhone 16 Pro Max 512 GB", False),
    ("iphone 15", "iPhone 14 Pro 15 W Şarj", False),
])
def test_bare_storage_number_matches_gb_spec(query, title, ok):
    from app.brands import title_matches_query
    assert title_matches_query(query, title) is ok


@pytest.mark.parametrize("title,gb", [
    ("SAMSUNG Galaxy S24 8 GB 256 GB Akıllı Telefon", 256.0),
    ("XIAOMI REDMI NOTE 14 5G 8/256GB GREEN", 256.0),
    ("Laptop 16 GB RAM 512 GB SSD", 512.0),
    ("USB Bellek 32 GB ve 64 GB", None),
])
def test_storage_capacity_separates_ram(title, gb):
    from app.comparator import extract_storage_capacity
    assert extract_storage_capacity(title) == gb


def test_same_store_storage_variants_are_not_merged():
    from app.comparator import postprocess_search_products
    items = [
        {"title": "SAMSUNG Galaxy S24 8 GB 256 GB Akıllı Telefon Onyx Black", "price": 59999.0, "source": "mediamarkt", "url": "https://a/1"},
        {"title": "SAMSUNG Galaxy S24 5G 8 GB 128 GB Akıllı Telefon Siyah", "price": 52999.0, "source": "mediamarkt", "url": "https://a/2"},
    ]
    out = postprocess_search_products("samsung galaxy s24", items)
    assert len(out) == 2


def test_spaced_plus_is_not_plus_variant():
    from app.brands import title_matches_query
    assert title_matches_query("apple watch series 10", "Apple Watch Series 10 GPS + Cellular 46mm Jet Siyah")
    assert not title_matches_query("galaxy s24", "Samsung Galaxy S24+ 12 GB 256 GB")


def test_console_editions_and_bundles_not_merged_in_store():
    from app.comparator import postprocess_search_products
    items = [
        {"title": "SONY Playstation 5 Slim 1 TB Resmi Distribütör Garantili Konsol Beyaz", "price": 60999.0, "source": "mediamarkt", "url": "https://m/1"},
        {"title": "SONY 2.DualSense + Şarj İstasyonu + Playstation 5 Slim Digital (İthalatçı Garantili) Oyun Konsolu", "price": 57999.0, "source": "mediamarkt", "url": "https://m/2"},
        {"title": "SONY Playstation 5 Slim Digital 825 GB (İthalatçı Garantili) Oyun Konsolu Beyaz", "price": 52999.0, "source": "mediamarkt", "url": "https://m/3"},
    ]
    titles = {p["title"] for p in postprocess_search_products("ps5 slim", items)}
    assert "SONY Playstation 5 Slim 1 TB Resmi Distribütör Garantili Konsol Beyaz" in titles


@pytest.mark.parametrize("query,title,ok", [
    ("pınar süt 1 lt", "Pınar Beyaz Peynir 180 g", False),
    ("pınar süt", "Pınar Organik Labne 180 g", False),
    ("süt", "Sütaş Ayran 1 L", True),
    ("çikolata", "Ülker Çikolatalı Gofret", True),
    ("pınar süt", "Pınar Süt 1 L", True),
])
def test_grocery_type_conflict(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


def test_pack_count_x_adet_over_48():
    from app.brands import extract_pack_count
    assert extract_pack_count("Pınar Süt Tam Yağlı 1 Lt  X 60 Adet (5 Koli)") == 60
    assert extract_pack_count("Pınar Süt Tam Yağlı 1 Lt X 24 Adet (2 Koli)") == 24
    assert extract_pack_count("Islak Mendil 90 Adet") is None


def test_outliers_use_unit_price_for_multipacks():
    from app.comparator import reject_price_outliers
    items = [{"title": "Pınar Süt 1 L", "price": 86.0}]
    items += [{"title": f"Pınar Süt 1 Lt X {n} Adet", "price": 95.0 * n} for n in (24, 36, 48, 60, 72, 84, 96)]
    kept = reject_price_outliers(items)
    assert any(p["title"] == "Pınar Süt 1 L" for p in kept)


@pytest.mark.parametrize("title,media", [
    ("Anne Sütü Mucizesi - Pınar Güler - Gelecek Atölyesi", True),
    ("Kedi Bakımı Rehberi - Can Yayınları", True),
    ("Samsung Galaxy S24 - 256 GB - Siyah", False),
])
def test_book_titles_detected_as_media(title, media):
    from app.comparator import is_media_product
    assert is_media_product({"title": title}) is media


@pytest.mark.parametrize("query,title,ok", [
    ("logitech mouse", "Logitech Speed Mini Oyuncu Mouse Pad 18 X 23 Cm", False),
    ("mouse pad", "Logitech Oyuncu Mouse Pad 40 X 30 Cm", True),
    ("xiaomi tablet", "Xiaomi Pad 6 Tablet 256 GB", True),
])
def test_mouse_pad_is_accessory(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


@pytest.mark.parametrize("query,expected", [
    ("adidas samba 42", "adidas samba"),
    ("nike air force 1 44.5", "nike air force 1"),
    ("kadın terlik 38", "kadın terlik"),
    ("samsung tv 43", "samsung tv 43"),
    ("lg 43 inç tv", "lg 43 inç tv"),
])
def test_shoe_size_stripped_from_matching_query(query, expected):
    from app.comparator import strip_size_tokens
    assert strip_size_tokens(query) == expected


@pytest.mark.parametrize("query,title,ok", [
    ("bebek arabası", "Connect³ Bebek Arabası Yağmurluk", False),
    ("bebek arabası", "TommyBaby Classic Çift Yön Bebek Arabası Tam Yatarlı", True),
    ("bebek arabası yağmurluğu", "Bebek Arabası Yağmurluğu Şeffaf", True),
    ("mama sandalyesi", "Mama Sandalyesi Minderi", False),
    ("erkek kol saati", "Erkek Çocuk Dijital Kol Saati", False),
    ("erkek kol saati", "Casio F-91W Erkek Kol Saati", True),
])
def test_accessory_tail_and_adult_queries(query, title, ok):
    from app.comparator import is_logical_product
    assert is_logical_product(query, title) is ok


def test_generic_query_keeps_multipacks():
    from app.brands import title_matches_query
    assert title_matches_query("tuvalet kağıdı", "Selpak Tuvalet Kağıdı 32'li")
    assert title_matches_query("selpak peçete", "Selpak Peçete 12li Paket")
    # Ölçü belirten sorguda tekli/paket ayrımı korunur
    assert not title_matches_query("pınar süt 1 lt", "Pınar %1 Yağlı Süt 1 Lt X 6 Adet")


@pytest.mark.parametrize("query,title,ok", [
    ("ssd 1tb", "Samsung 990 Pro MZ-V9P1T0BW 1 TB 7450/6900 MB/S M.2 NVMe SSD", True),
    ("hdd 1tb", "SanDisk Taşınabilir SSD 1 TB, 600 MB/sn Aktarım Hızı, Taşınabilir HDD'den 4 Kat Daha Hızlı", False),
    ("hdd 1tb", "WD My Passport 2.5\" 1 TB USB HDD", True),
    ("ssd 1tb", "WD My Passport 2.5\" 1 TB USB HDD", False),
])
def test_disk_type_and_speed_specs(query, title, ok):
    from app.comparator import is_logical_product
    from app.brands import title_matches_query
    assert (is_logical_product(query, title) and title_matches_query(query, title)) is ok


def test_wet_towel_alias_and_pack_dedupe():
    from app.comparator import is_logical_product, postprocess_search_products
    assert is_logical_product("ıslak mendil", "Sleepy Sensitive Islak Havlu 90 lı")
    items = [
        {"title": "Sleepy Sensitive Hipoalerjenik-Alkolsüz 90 Yaprak 1 Paket Islak Mendil", "price": 53.49, "source": "pazarama", "url": "https://p/1"},
        {"title": "Sleepy Sensitive 90 Yaprak 12'li Paket Islak Mendil", "price": 488.01, "source": "pazarama", "url": "https://p/2"},
        {"title": "Sleepy Sensitive 90 Yaprak 24'lü Paket Islak Mendil", "price": 909.19, "source": "pazarama", "url": "https://p/3"},
    ]
    assert len(postprocess_search_products("ıslak mendil", items)) == 3
