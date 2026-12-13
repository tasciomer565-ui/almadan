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
