"""Akıllı Niyet Algılama ve Yönlendirmeli Filtreleme (Guided Disambiguation).

Sorguları 3 sınıfa ayırır:
  1. `exact` (NET ÜRÜN / BARKOD / LİNK):
       ör. "iPhone 17 256GB", "Philips HD9650", "8690506390074", ürün URL'si
       → Doğrudan çoklu mağaza fiyat karşılaştırması açılır.
  2. `semi_specific` (YARI NET SORGU):
       ör. "Yudum ayçiçek yağı", "MAC ruj", "Mavi siyah tişört", "Philips airfryer"
       → Sonuçlar HEMEN gösterilir, üstte yalnızca eksik 1–2 kritik kırılım
         (ör. 1L / 2L / 5L veya Mat / Parlak) hızlı seçim çipi olarak sunulur.
  3. `broad` (UCU AÇIK / GENEL SORGU):
       ör. "yağ", "tişört", "ruj", "kulaklık", "süt", "telefon", "ayakkabı"
       → Akıllı Netleştirme Asistanı (adım adım çipler + bütçe + birim fiyat
         sıralaması + "Tüm sonuçları gör" erken çıkış) devreye girer.

Kategori-özellik taksonomisi (Market/Gıda, Moda/Giyim, Kozmetik, Teknoloji,
Ev/Mutfak) sayesinde yalnızca sabit örneklerde değil, genel sorguların tamamında
otomatik çalışır.
"""
from __future__ import annotations

import re
from typing import Any

from app.text_utils import normalize_turkish


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_turkish(text or "")).strip()


# ── Niyet algılama yardımcıları ────────────────────────────────────────

_URL_RE = re.compile(r"https?://|www\.|\.(?:com|net|org|com\.tr)/", re.I)
_BARCODE_RE = re.compile(r"^\d{8}$|^\d{12,14}$")
# Model kodu (HD9650, S24, A55, iPhone 17, PS5, RTX 4060, 15 Pro, MG6J4)
_MODEL_TOKEN_RE = re.compile(
    r"\b(?:[a-z]{1,4}\d{2,5}[a-z0-9/\-]*|[a-z]+\s+\d{1,2}\s*(?:pro|max|plus|ultra|mini|air|fe|se)?|\d{2,4}\s*(?:gb|tb|w|watt|inc|inç|hz))\b",
    re.I,
)
_VOLUME_SIZE_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:l|lt|litre|ml|cl|kg|gr|g|gram|adet|li|lı|lu|lü|'li|'lı|'lu|'lü|yıkama|yikama|rulo|yaprak|gb|tb|inç|inc|w|watt)\b",
    re.I,
)

# Bilinen kırılım nitelik kümeleri (yarı-net sorguda hangisi ZATEN seçilmiş tespit etmek için)
_GENDER_TOKENS = frozenset({"erkek", "kadin", "unisex", "cocuk", "bebek", "kiz", "oglan"})
_FIT_TOKENS = frozenset({"basic", "oversize", "polo", "spor", "slim", "regular", "dar", "bol", "crop", "uzun", "kisa"})
_COLOR_TOKENS = frozenset({
    "siyah", "beyaz", "bej", "lacivert", "gri", "mavi", "kirmizi", "pembe",
    "yesil", "sari", "mor", "bordo", "kahverengi", "nude", "gul", "turuncu", "krem",
})
_FINISH_TOKENS = frozenset({"mat", "parlak", "gloss", "likit", "kalici", "nemlendirici", "balm", "saten", "velvet"})
_OIL_TYPES = frozenset({"aycicek", "zeytinyagi", "sizma", "riviera", "tereyagi", "tereyag", "misirozu", "misir", "motor", "findik", "kanola"})
_MILK_TYPES = frozenset({"tam", "yarim", "laktozsuz", "organik", "yagsiz", "kakaolu", "protein", "badem", "yulaf"})

_KNOWN_BRANDS_BY_DOMAIN: dict[str, frozenset[str]] = {
    "market": frozenset({
        "yudum", "komili", "biryag", "orkide", "taris", "kirlangic", "kristal", "sutas", "pinar",
        "torku", "icim", "sek", "dost", "caykur", "lipton", "dogus", "kurukahveci", "mehmet",
        "nescafe", "jacobs", "tchibo", "starbucks", "ariel", "omo", "persil", "perwoll", "rinso",
        "fairy", "finish", "pril", "prima", "sleepy", "molfix", "selpak", "papia", "solo",
        "barilla", "filiz", "yayla", "reis", "ulker", "eti", "castrol", "motul", "mobil", "shell",
    }),
    "fashion": frozenset({
        "mavi", "lcw", "lcwaikiki", "defacto", "koton", "zara", "hm", "mango", "pullandbear",
        "bershka", "boyner", "nike", "adidas", "puma", "reebok", "newbalance", "skechers",
        "columbia", "lacoste", "tommy", "uspolo", "altinyildiz", "colins", "ltb", "vakko", "flo",
    }),
    "cosmetics": frozenset({
        "mac", "maybelline", "loreal", "golden", "flormar", "nyx", "pastel", "note", "beaulis",
        "dior", "chanel", "ysl", "estee", "clinique", "lancome", "nars", "fenty", "sephora",
        "bioderma", "garnier", "nivea", "dove", "pantene", "elidor", "head", "clear", "cerave",
        "laroche", "roche", "avene", "vichy", "farmasi", "essence", "kiko",
    }),
    "tech": frozenset({
        "apple", "iphone", "samsung", "galaxy", "xiaomi", "redmi", "poco", "huawei", "honor",
        "oppo", "realme", "asus", "lenovo", "hp", "dell", "acer", "msi", "monster", "casper",
        "sony", "lg", "philips", "jbl", "anker", "logitech", "razer", "steelseries", "corsair",
        "tcl", "vestel", "arcelik", "beko", "dyson", "roborock", "dreame", "bosch", "siemens",
    }),
    "home": frozenset({
        "philips", "tefal", "karaca", "korkmaz", "arzum", "fakir", "schafer", "emsan", "jumbo",
        "bosch", "siemens", "arcelik", "beko", "vestel", "dyson", "roborock", "xiaomi", "ikea",
        "english", "madame", "koctas", "sinbo", "braun", "delonghi", "kenwood", "kitchenaid",
    }),
}

ALL_KNOWN_BRANDS: frozenset[str] = frozenset().union(*_KNOWN_BRANDS_BY_DOMAIN.values())


# ── Kategori-Özellik (Taxonomy) Adımlı Akış Şemaları ──────────────────
# Her kural:
#   category: "market" | "fashion" | "cosmetics" | "tech" | "home"
#   search_category: /api/search `category` parametresi
#   default_sort: "unit_asc" (market/kozmetik) veya "price_asc"
#   question: İlk adım ana sorusu
#   steps: [{id, title, question, required, options: [{label, append, replace_base?, sort?, next_branch?, min_price?, max_price?}]}]
#   branches: {branch_key: {step_id: [options...]}} — Adım 1 seçimine göre Adım 2/3 dinamik değişir!
#   budget_options: [{label, min_price, max_price}]

_TAXONOMY: dict[str, dict[str, Any]] = {
    # ── MARKET & GIDA ──────────────────────────────────────────────────
    "yag": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Ne tür yağ arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Hangi yağ türünü arıyorsun?",
                "options": [
                    {"label": "Ayçiçek Yağı", "append": "ayçiçek yağı", "replace_base": True, "next_branch": "liquid_oil"},
                    {"label": "Zeytinyağı (Sızma/Riviera)", "append": "sızma zeytinyağı", "replace_base": True, "next_branch": "olive_oil"},
                    {"label": "Tereyağı", "append": "tereyağı", "replace_base": True, "next_branch": "butter"},
                    {"label": "Mısırözü Yağı", "append": "mısırözü yağı", "replace_base": True, "next_branch": "liquid_oil"},
                    {"label": "Motor Yağı", "append": "motor yağı", "replace_base": True, "next_branch": "motor_oil"},
                ],
            },
            {
                "id": "size",
                "title": "Hacim / Birim",
                "question": "Hangi hacim veya ambalajı tercih ediyorsun?",
                "options": [
                    {"label": "1 L", "append": "1 L"},
                    {"label": "2 L", "append": "2 L"},
                    {"label": "5 L", "append": "5 L"},
                    {"label": "Teneke", "append": "5 L teneke"},
                ],
            },
            {
                "id": "pref",
                "title": "Tercih / Marka",
                "question": "Önceliğin veya marka tercihin nedir?",
                "options": [
                    {"label": "En Ucuz Litre Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Yudum", "append": "Yudum"},
                    {"label": "Komili", "append": "Komili"},
                    {"label": "Biryağ", "append": "Biryağ"},
                    {"label": "Orkide", "append": "Orkide"},
                ],
            },
        ],
        "branches": {
            "olive_oil": {
                "size": [
                    {"label": "1 L", "append": "1 L"},
                    {"label": "2 L", "append": "2 L"},
                    {"label": "5 L Teneke", "append": "5 L teneke"},
                ],
                "pref": [
                    {"label": "En Ucuz Litre Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Komili", "append": "Komili"},
                    {"label": "Tariş", "append": "Tariş"},
                    {"label": "Yudum Egemden", "append": "Yudum"},
                    {"label": "Kırlangıç", "append": "Kırlangıç"},
                ],
            },
            "butter": {
                "size": [
                    {"label": "250 g", "append": "250 g"},
                    {"label": "500 g", "append": "500 g"},
                    {"label": "1 kg", "append": "1 kg"},
                ],
                "pref": [
                    {"label": "En Ucuz Kg Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Sütaş", "append": "Sütaş"},
                    {"label": "Pınar", "append": "Pınar"},
                    {"label": "Torku", "append": "Torku"},
                    {"label": "İçim", "append": "İçim"},
                ],
            },
            "motor_oil": {
                "size": [
                    {"label": "5W-30 4 L", "append": "5W-30 4 L"},
                    {"label": "5W-40 4 L", "append": "5W-40 4 L"},
                    {"label": "10W-40 4 L", "append": "10W-40 4 L"},
                    {"label": "1 L", "append": "1 L"},
                ],
                "pref": [
                    {"label": "En Ucuz Litre Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Castrol", "append": "Castrol"},
                    {"label": "Motul", "append": "Motul"},
                    {"label": "Mobil 1", "append": "Mobil 1"},
                    {"label": "Shell Helix", "append": "Shell Helix"},
                ],
            },
        },
        "facets": [
            {"label": "Ayçiçek Yağı 5 L", "append": "ayçiçek 5 L"},
            {"label": "Ayçiçek Yağı 2 L", "append": "ayçiçek 2 L"},
            {"label": "Sızma Zeytinyağı 2 L", "append": "zeytinyağı 2 L"},
            {"label": "Tereyağı 1 kg", "append": "tereyağı 1 kg", "replace_base": True},
        ],
    },
    "aycicek yagi": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Hangi hacim veya markada ayçiçek yağı arıyorsun?",
        "steps": [
            {
                "id": "size",
                "title": "Hacim / Birim",
                "question": "Kaç litrelik ayçiçek yağı arıyorsun?",
                "options": [
                    {"label": "1 L", "append": "1 L"},
                    {"label": "2 L", "append": "2 L"},
                    {"label": "5 L", "append": "5 L"},
                    {"label": "5 L Teneke", "append": "5 L teneke"},
                ],
            },
            {
                "id": "pref",
                "title": "Marka / Sıralama",
                "question": "Marka seç veya en ucuz litre fiyatıyla sırala:",
                "options": [
                    {"label": "En Ucuz Litre Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Yudum", "append": "Yudum"},
                    {"label": "Komili", "append": "Komili"},
                    {"label": "Biryağ", "append": "Biryağ"},
                    {"label": "Orkide", "append": "Orkide"},
                ],
            },
        ],
        "facets": [
            {"label": "5 Litre", "append": "5 L"},
            {"label": "2 Litre", "append": "2 L"},
            {"label": "1 Litre", "append": "1 L"},
            {"label": "Yudum 5 L", "append": "Yudum 5 L"},
            {"label": "Komili 5 L", "append": "Komili 5 L"},
        ],
    },
    "zeytinyagi": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Hangi tür ve hacimde zeytinyağı arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Zeytinyağı türü:",
                "options": [
                    {"label": "Natürel Sızma", "append": "sızma"},
                    {"label": "Riviera", "append": "riviera"},
                    {"label": "Erken Hasat / Soğuk Sıkım", "append": "soğuk sıkım"},
                ],
            },
            {
                "id": "size",
                "title": "Hacim",
                "question": "Hacim seç:",
                "options": [
                    {"label": "1 L", "append": "1 L"},
                    {"label": "2 L", "append": "2 L"},
                    {"label": "5 L Teneke", "append": "5 L teneke"},
                ],
            },
            {
                "id": "pref",
                "title": "Marka / Tercih",
                "question": "Marka veya litre fiyatı önceliği:",
                "options": [
                    {"label": "En Ucuz Litre Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Komili", "append": "Komili"},
                    {"label": "Tariş", "append": "Tariş"},
                    {"label": "Yudum Egemden", "append": "Yudum"},
                ],
            },
        ],
        "facets": [
            {"label": "Sızma 2 L", "append": "sızma 2 L"},
            {"label": "Riviera 2 L", "append": "riviera 2 L"},
            {"label": "5 Litre Teneke", "append": "5 L teneke"},
        ],
    },
    "sut": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Nasıl bir süt arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Hangi süt türünü arıyorsun?",
                "options": [
                    {"label": "Tam Yağlı", "append": "tam yağlı"},
                    {"label": "Yarım Yağlı", "append": "yarım yağlı"},
                    {"label": "Laktozsuz", "append": "laktozsuz"},
                    {"label": "Organik", "append": "organik"},
                ],
            },
            {
                "id": "size",
                "title": "Hacim / Paket",
                "question": "Hacim veya çoklu paket:",
                "options": [
                    {"label": "1 L", "append": "1 L"},
                    {"label": "4x1 L Paket", "append": "4x1 L"},
                    {"label": "6x1 L Paket", "append": "6x1 L"},
                ],
            },
            {
                "id": "pref",
                "title": "Marka / Tercih",
                "question": "Marka tercihi:",
                "options": [
                    {"label": "En Ucuz Litre Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Sütaş", "append": "Sütaş"},
                    {"label": "Pınar", "append": "Pınar"},
                    {"label": "İçim", "append": "İçim"},
                    {"label": "Torku", "append": "Torku"},
                ],
            },
        ],
        "facets": [
            {"label": "Tam Yağlı 1 L", "append": "tam yağlı 1 L"},
            {"label": "Yarım Yağlı 1 L", "append": "yarım yağlı 1 L"},
            {"label": "Laktozsuz 1 L", "append": "laktozsuz 1 L"},
            {"label": "Sütaş 1 L", "append": "Sütaş 1 L"},
        ],
    },
    "kahve": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Ne tür kahve arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Kahve türü:",
                "options": [
                    {"label": "Türk Kahvesi", "append": "türk kahvesi", "replace_base": True},
                    {"label": "Filtre Kahve", "append": "filtre kahve", "replace_base": True},
                    {"label": "Granül / Hazır Kahve", "append": "granül kahve", "replace_base": True},
                    {"label": "Çekirdek Kahve", "append": "çekirdek kahve", "replace_base": True},
                ],
            },
            {
                "id": "size",
                "title": "Gramaj",
                "question": "Gramaj seç:",
                "options": [
                    {"label": "100 g", "append": "100 g"},
                    {"label": "250 g", "append": "250 g"},
                    {"label": "500 g", "append": "500 g"},
                    {"label": "1 kg", "append": "1 kg"},
                ],
            },
            {
                "id": "pref",
                "title": "Marka",
                "question": "Marka veya en ucuz kg fiyatı:",
                "options": [
                    {"label": "En Ucuz Kg Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Kurukahveci Mehmet Efendi", "append": "Mehmet Efendi"},
                    {"label": "Jacobs", "append": "Jacobs"},
                    {"label": "Nescafe", "append": "Nescafe"},
                    {"label": "Tchibo", "append": "Tchibo"},
                ],
            },
        ],
        "facets": [
            {"label": "Türk Kahvesi", "append": "türk kahvesi", "replace_base": True},
            {"label": "Filtre Kahve", "append": "filtre"},
            {"label": "Granül / Nescafe", "append": "nescafe"},
            {"label": "Çekirdek Kahve", "append": "çekirdek"},
        ],
    },
    "cay": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Hangi gramaj veya türde çay arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Çay türü:",
                "options": [
                    {"label": "Dökme Siyah Çay", "append": "siyah"},
                    {"label": "Demlik Poşet", "append": "demlik poşet"},
                    {"label": "Bitki / Yeşil Çay", "append": "yeşil"},
                ],
            },
            {
                "id": "size",
                "title": "Gramaj",
                "question": "Gramaj seç:",
                "options": [
                    {"label": "500 g", "append": "500 g"},
                    {"label": "1 kg", "append": "1 kg"},
                ],
            },
            {
                "id": "pref",
                "title": "Marka",
                "question": "Marka veya en ucuz kg fiyatı:",
                "options": [
                    {"label": "En Ucuz Kg Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Çaykur Rize", "append": "Çaykur Rize"},
                    {"label": "Çaykur Tiryaki", "append": "Çaykur Tiryaki"},
                    {"label": "Lipton", "append": "Lipton"},
                    {"label": "Doğuş", "append": "Doğuş"},
                ],
            },
        ],
        "facets": [
            {"label": "Çaykur Rize 1 Kg", "append": "çaykur rize 1 kg"},
            {"label": "Çaykur Tiryaki 1 Kg", "append": "çaykur tiryaki 1 kg"},
            {"label": "Demlik Poşet", "append": "demlik poşet"},
        ],
    },
    "deterjan": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Ne tür deterjan arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Deterjan türü:",
                "options": [
                    {"label": "Toz Çamaşır Deterjanı", "append": "toz çamaşır"},
                    {"label": "Sıvı Çamaşır Deterjanı", "append": "sıvı çamaşır"},
                    {"label": "Bulaşık Makinesi Tableti", "append": "bulaşık makinesi tableti", "replace_base": True},
                ],
            },
            {
                "id": "pref",
                "title": "Marka / Tercih",
                "question": "Marka veya en ucuz yıkama maliyeti:",
                "options": [
                    {"label": "En Ucuz Birim Fiyat", "append": "", "sort": "unit_asc"},
                    {"label": "Ariel", "append": "Ariel"},
                    {"label": "Omo", "append": "Omo"},
                    {"label": "Persil", "append": "Persil"},
                    {"label": "Fairy / Finish", "append": "Finish"},
                ],
            },
        ],
        "facets": [
            {"label": "Toz Çamaşır Deterjanı", "append": "toz çamaşır"},
            {"label": "Sıvı Çamaşır Deterjanı", "append": "sıvı çamaşır"},
            {"label": "Bulaşık Tableti", "append": "bulaşık tableti"},
        ],
    },
    "bebek bezi": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "question": "Hangi marka ve beden bebek bezi arıyorsun?",
        "steps": [
            {
                "id": "size",
                "title": "Beden",
                "question": "Beden seç:",
                "options": [
                    {"label": "2-3 Beden", "append": "3 beden"},
                    {"label": "4 Beden", "append": "4 beden"},
                    {"label": "5 Beden", "append": "5 beden"},
                    {"label": "6 Beden", "append": "6 beden"},
                ],
            },
            {
                "id": "pref",
                "title": "Marka",
                "question": "Marka veya en ucuz adet fiyatı:",
                "options": [
                    {"label": "En Ucuz Adet Fiyatı", "append": "", "sort": "unit_asc"},
                    {"label": "Prima", "append": "Prima"},
                    {"label": "Sleepy", "append": "Sleepy"},
                    {"label": "Molfix", "append": "Molfix"},
                ],
            },
        ],
        "facets": [
            {"label": "Prima 4 Beden", "append": "prima 4"},
            {"label": "Prima 5 Beden", "append": "prima 5"},
            {"label": "Sleepy 4 Beden", "append": "sleepy 4"},
            {"label": "Molfix", "append": "molfix"},
        ],
    },

    # ── MODA & GİYİM ───────────────────────────────────────────────────
    "tisort": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "question": "Kimin için ve nasıl bir tişört arıyorsun?",
        "steps": [
            {
                "id": "gender",
                "title": "Kime",
                "question": "Kimin için tişört arıyorsun?",
                "options": [
                    {"label": "Erkek", "append": "erkek"},
                    {"label": "Kadın", "append": "kadın"},
                    {"label": "Unisex", "append": "unisex"},
                    {"label": "Çocuk", "append": "çocuk"},
                ],
            },
            {
                "id": "fit",
                "title": "Kalıp / Tarz",
                "question": "Hangi kalıp veya tarzı tercih ediyorsun?",
                "options": [
                    {"label": "Basic", "append": "basic"},
                    {"label": "Oversize", "append": "oversize"},
                    {"label": "Polo Yaka", "append": "polo yaka"},
                    {"label": "Spor / Nefes Alan", "append": "spor"},
                ],
            },
            {
                "id": "color",
                "title": "Renk & Bütçe",
                "question": "Renk seç (istersen aşağıdan bütçe de belirleyebilirsin):",
                "options": [
                    {"label": "Siyah", "append": "siyah"},
                    {"label": "Beyaz", "append": "beyaz"},
                    {"label": "Bej", "append": "bej"},
                    {"label": "Lacivert", "append": "lacivert"},
                    {"label": "Gri", "append": "gri"},
                    {"label": "Fark Etmez", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "400 TL altı", "min_price": None, "max_price": 400},
            {"label": "400 – 900 TL", "min_price": 400, "max_price": 900},
            {"label": "900 TL+", "min_price": 900, "max_price": None},
        ],
        "facets": [
            {"label": "Erkek Basic", "append": "erkek basic"},
            {"label": "Kadın Basic", "append": "kadın basic"},
            {"label": "Unisex Oversize", "append": "unisex oversize"},
            {"label": "Çocuk", "append": "çocuk"},
        ],
    },
    "ayakkabi": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "question": "Kimin için ve nasıl bir ayakkabı arıyorsun?",
        "steps": [
            {
                "id": "gender",
                "title": "Kime",
                "question": "Kimin için ayakkabı arıyorsun?",
                "options": [
                    {"label": "Erkek", "append": "erkek"},
                    {"label": "Kadın", "append": "kadın"},
                    {"label": "Unisex", "append": "unisex"},
                    {"label": "Çocuk", "append": "çocuk"},
                ],
            },
            {
                "id": "type",
                "title": "Tarz / Kullanım",
                "question": "Hangi tarz ayakkabı arıyorsun?",
                "options": [
                    {"label": "Günlük Sneaker", "append": "sneaker"},
                    {"label": "Koşu / Spor", "append": "spor"},
                    {"label": "Klasik / Loafer", "append": "klasik"},
                    {"label": "Outdoor / Bot", "append": "outdoor"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka & Bütçe",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Nike", "append": "Nike"},
                    {"label": "Adidas", "append": "Adidas"},
                    {"label": "Puma", "append": "Puma"},
                    {"label": "New Balance", "append": "New Balance"},
                    {"label": "Skechers", "append": "Skechers"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "1.500 TL altı", "min_price": None, "max_price": 1500},
            {"label": "1.500 – 3.500 TL", "min_price": 1500, "max_price": 3500},
            {"label": "3.500 TL+", "min_price": 3500, "max_price": None},
        ],
        "facets": [
            {"label": "Spor Ayakkabı", "append": "spor"},
            {"label": "Erkek", "append": "erkek"},
            {"label": "Kadın", "append": "kadın"},
            {"label": "Çocuk", "append": "çocuk"},
        ],
    },
    "pantolon": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "question": "Kimin için ve ne tür pantolon arıyorsun?",
        "steps": [
            {
                "id": "gender",
                "title": "Kime",
                "question": "Kimin için?",
                "options": [
                    {"label": "Erkek", "append": "erkek"},
                    {"label": "Kadın", "append": "kadın"},
                    {"label": "Çocuk", "append": "çocuk"},
                ],
            },
            {
                "id": "fit",
                "title": "Model",
                "question": "Pantolon türü:",
                "options": [
                    {"label": "Jean / Kot", "append": "jean"},
                    {"label": "Kumaş / Chino", "append": "kumaş"},
                    {"label": "Kargo", "append": "kargo"},
                    {"label": "Eşofman", "append": "eşofman"},
                ],
            },
            {
                "id": "color",
                "title": "Renk",
                "question": "Renk seç:",
                "options": [
                    {"label": "Siyah", "append": "siyah"},
                    {"label": "Mavi", "append": "mavi"},
                    {"label": "Bej", "append": "bej"},
                    {"label": "Fark Etmez", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "800 TL altı", "min_price": None, "max_price": 800},
            {"label": "800 – 1.800 TL", "min_price": 800, "max_price": 1800},
            {"label": "1.800 TL+", "min_price": 1800, "max_price": None},
        ],
        "facets": [
            {"label": "Erkek", "append": "erkek"},
            {"label": "Kadın", "append": "kadın"},
            {"label": "Jean", "append": "jean"},
        ],
    },
    "elbise": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "question": "Ne tarz bir elbise arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tarz",
                "question": "Elbise tarzı:",
                "options": [
                    {"label": "Günlük", "append": "günlük"},
                    {"label": "Abiye / Gece", "append": "abiye"},
                    {"label": "Midi / Triko", "append": "midi"},
                    {"label": "Çocuk", "append": "çocuk"},
                ],
            },
            {
                "id": "color",
                "title": "Renk",
                "question": "Renk seç:",
                "options": [
                    {"label": "Siyah", "append": "siyah"},
                    {"label": "Beyaz", "append": "beyaz"},
                    {"label": "Kırmızı", "append": "kırmızı"},
                    {"label": "Bej", "append": "bej"},
                    {"label": "Fark Etmez", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "1.000 TL altı", "min_price": None, "max_price": 1000},
            {"label": "1.000 – 2.500 TL", "min_price": 1000, "max_price": 2500},
        ],
        "facets": [
            {"label": "Günlük", "append": "günlük"},
            {"label": "Abiye", "append": "abiye"},
            {"label": "Çocuk", "append": "çocuk"},
        ],
    },
    "ceket": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "question": "Kimin için ve nasıl bir ceket arıyorsun?",
        "steps": [
            {
                "id": "gender",
                "title": "Kime",
                "question": "Kimin için?",
                "options": [
                    {"label": "Erkek", "append": "erkek"},
                    {"label": "Kadın", "append": "kadın"},
                    {"label": "Unisex", "append": "unisex"},
                ],
            },
            {
                "id": "type",
                "title": "Tür",
                "question": "Ceket türü:",
                "options": [
                    {"label": "Blazer", "append": "blazer"},
                    {"label": "Deri / Biker", "append": "deri"},
                    {"label": "Kot / Denim", "append": "kot"},
                    {"label": "Bomber / Mevsimlik", "append": "bomber"},
                ],
            },
        ],
        "facets": [
            {"label": "Erkek", "append": "erkek"},
            {"label": "Kadın", "append": "kadın"},
        ],
    },
    "mont": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "question": "Kimin için ve nasıl bir mont arıyorsun?",
        "steps": [
            {
                "id": "gender",
                "title": "Kime",
                "question": "Kimin için?",
                "options": [
                    {"label": "Erkek", "append": "erkek"},
                    {"label": "Kadın", "append": "kadın"},
                    {"label": "Çocuk", "append": "çocuk"},
                ],
            },
            {
                "id": "type",
                "title": "Tarz",
                "question": "Mont türü:",
                "options": [
                    {"label": "Şişme Mont", "append": "şişme"},
                    {"label": "Su Geçirmez / Outdoor", "append": "su geçirmez"},
                    {"label": "Parka / Kaşe", "append": "parka"},
                ],
            },
        ],
        "facets": [
            {"label": "Erkek", "append": "erkek"},
            {"label": "Kadın", "append": "kadın"},
            {"label": "Şişme Mont", "append": "şişme"},
        ],
    },
    "canta": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "question": "Ne tür çanta arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Çanta türü:",
                "options": [
                    {"label": "Sırt Çantası", "append": "sırt"},
                    {"label": "Kadın Omuz / El Çantası", "append": "kadın omuz"},
                    {"label": "Laptop Çantası", "append": "laptop"},
                    {"label": "Spor / Seyahat Çantası", "append": "spor"},
                ],
            },
            {
                "id": "color",
                "title": "Renk",
                "question": "Renk seç:",
                "options": [
                    {"label": "Siyah", "append": "siyah"},
                    {"label": "Bej / Kahverengi", "append": "bej"},
                    {"label": "Fark Etmez", "append": ""},
                ],
            },
        ],
        "facets": [
            {"label": "Sırt Çantası", "append": "sırt"},
            {"label": "Kadın El Çantası", "append": "kadın el"},
            {"label": "Laptop Çantası", "append": "laptop"},
        ],
    },

    # ── KOZMETİK & KİŞİSEL BAKIM ───────────────────────────────────────
    "ruj": {
        "category": "cosmetics",
        "search_category": "cosmetics",
        "default_sort": "unit_asc",
        "question": "Hangi form ve tonda ruj arıyorsun?",
        "steps": [
            {
                "id": "finish",
                "title": "Form / Bitiş",
                "question": "Hangi form veya bitişi tercih ediyorsun?",
                "options": [
                    {"label": "Mat", "append": "mat"},
                    {"label": "Parlak / Gloss", "append": "parlak gloss"},
                    {"label": "Likit Kalıcı", "append": "likit kalıcı"},
                    {"label": "Nemlendirici / Balm", "append": "nemlendirici balm"},
                ],
            },
            {
                "id": "tone",
                "title": "Ton",
                "question": "Hangi renk tonunu arıyorsun?",
                "options": [
                    {"label": "Nude", "append": "nude"},
                    {"label": "Kırmızı", "append": "kırmızı"},
                    {"label": "Pembe / Gül Kurusu", "append": "gül kurusu pembe"},
                    {"label": "Bordo / Kahve", "append": "bordo kahve"},
                    {"label": "Tüm Tonlar", "append": ""},
                ],
            },
            {
                "id": "brand",
                "title": "Marka / Bütçe",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Maybelline", "append": "Maybelline"},
                    {"label": "L'Oréal Paris", "append": "L'Oréal"},
                    {"label": "Golden Rose", "append": "Golden Rose"},
                    {"label": "MAC", "append": "MAC"},
                    {"label": "Flormar", "append": "Flormar"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "300 TL altı", "min_price": None, "max_price": 300},
            {"label": "300 – 750 TL", "min_price": 300, "max_price": 750},
            {"label": "750 TL+", "min_price": 750, "max_price": None},
        ],
        "facets": [
            {"label": "Mat Ruj", "append": "mat"},
            {"label": "Likit Kalıcı", "append": "likit mat"},
            {"label": "Maybelline", "append": "Maybelline"},
            {"label": "MAC", "append": "MAC"},
            {"label": "Golden Rose", "append": "Golden Rose"},
        ],
    },
    "sampuan": {
        "category": "cosmetics",
        "search_category": "cosmetics",
        "default_sort": "unit_asc",
        "question": "Ne için şampuan arıyorsun?",
        "steps": [
            {
                "id": "need",
                "title": "Saç İhtiyacı",
                "question": "Hangi saç ihtiyacına göre arıyorsun?",
                "options": [
                    {"label": "Saç Dökülmesine Karşı", "append": "dökülme karşıtı"},
                    {"label": "Kepeğe Karşı", "append": "kepek karşıtı"},
                    {"label": "Onarıcı / Kuru Saç", "append": "onarıcı"},
                    {"label": "Bebek", "append": "bebek"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka / Birim Fiyat",
                "question": "Marka veya en ucuz litre/ml fiyatı:",
                "options": [
                    {"label": "En Ucuz Birim Fiyat", "append": "", "sort": "unit_asc"},
                    {"label": "Pantene", "append": "Pantene"},
                    {"label": "Head & Shoulders", "append": "Head Shoulders"},
                    {"label": "Elidor", "append": "Elidor"},
                    {"label": "Clear", "append": "Clear"},
                ],
            },
        ],
        "facets": [
            {"label": "Saç Dökülmesine Karşı", "append": "dökülme karşıtı"},
            {"label": "Kepeğe Karşı", "append": "kepek karşıtı"},
            {"label": "Bebek", "append": "bebek"},
        ],
    },
    "parfum": {
        "category": "cosmetics",
        "search_category": "cosmetics",
        "default_sort": "unit_asc",
        "question": "Kimin için parfüm arıyorsun?",
        "steps": [
            {
                "id": "gender",
                "title": "Kime",
                "question": "Kimin için?",
                "options": [
                    {"label": "Kadın", "append": "kadın"},
                    {"label": "Erkek", "append": "erkek"},
                    {"label": "Unisex", "append": "unisex"},
                ],
            },
            {
                "id": "size",
                "title": "Hacim",
                "question": "Şişe boyutu:",
                "options": [
                    {"label": "50 ml", "append": "50 ml"},
                    {"label": "100 ml", "append": "100 ml"},
                    {"label": "Fark Etmez (₺/ml kıyasla)", "append": "", "sort": "unit_asc"},
                ],
            },
        ],
        "budget_options": [
            {"label": "1.000 TL altı", "min_price": None, "max_price": 1000},
            {"label": "1.000 – 3.500 TL", "min_price": 1000, "max_price": 3500},
            {"label": "3.500 TL+", "min_price": 3500, "max_price": None},
        ],
        "facets": [
            {"label": "Kadın", "append": "kadın"},
            {"label": "Erkek", "append": "erkek"},
            {"label": "Unisex", "append": "unisex"},
        ],
    },
    "maskara": {
        "category": "cosmetics",
        "search_category": "cosmetics",
        "default_sort": "unit_asc",
        "question": "Nasıl bir maskara arıyorsun?",
        "steps": [
            {
                "id": "effect",
                "title": "Etki",
                "question": "Beklediğin etki:",
                "options": [
                    {"label": "Uzatıcı", "append": "uzatıcı"},
                    {"label": "Hacim Veren", "append": "hacim"},
                    {"label": "Suya Dayanıklı (Waterproof)", "append": "waterproof"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka seç:",
                "options": [
                    {"label": "Maybelline Sky High", "append": "Maybelline Sky High"},
                    {"label": "L'Oréal Telescopic", "append": "L'Oréal Telescopic"},
                    {"label": "Essence", "append": "Essence"},
                    {"label": "Flormar", "append": "Flormar"},
                ],
            },
        ],
        "facets": [
            {"label": "Maybelline Sky High", "append": "maybelline sky high"},
            {"label": "L'Oréal Telescopic", "append": "loreal telescopic"},
            {"label": "Essence", "append": "essence"},
        ],
    },
    "fondoten": {
        "category": "cosmetics",
        "search_category": "cosmetics",
        "default_sort": "unit_asc",
        "question": "Hangi bitiş ve markada fondöten arıyorsun?",
        "steps": [
            {
                "id": "finish",
                "title": "Bitiş / Cilt Tipi",
                "question": "Cilt tipin veya bitiş tercihin:",
                "options": [
                    {"label": "Mat / Yağlı Cilt", "append": "mat"},
                    {"label": "Nemlendirici / Işıltılı", "append": "nemlendirici"},
                    {"label": "Yüksek Kapatıcı", "append": "yüksek kapatıcı"},
                    {"label": "BB / CC Krem", "append": "bb krem", "replace_base": True},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka seç:",
                "options": [
                    {"label": "L'Oréal True Match", "append": "L'Oréal True Match"},
                    {"label": "Maybelline Fit Me", "append": "Maybelline Fit Me"},
                    {"label": "Estée Lauder", "append": "Estee Lauder"},
                    {"label": "Flormar", "append": "Flormar"},
                ],
            },
        ],
        "facets": [
            {"label": "L'Oréal True Match", "append": "loreal true match"},
            {"label": "Maybelline Fit Me", "append": "maybelline fit me"},
            {"label": "Estée Lauder", "append": "estee lauder"},
            {"label": "BB / CC Krem", "append": "bb krem"},
        ],
    },
    "gunes kremi": {
        "category": "cosmetics",
        "search_category": "cosmetics",
        "default_sort": "unit_asc",
        "question": "Hangi cilt tipi ve markada güneş kremi arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Kullanım",
                "question": "Güneş kremi türü:",
                "options": [
                    {"label": "Yüz (SPF 50+)", "append": "yüz spf 50"},
                    {"label": "Yağlı / Karma Cilt", "append": "yağlı cilt spf 50"},
                    {"label": "Leke Karşıtı", "append": "leke karşıtı spf 50"},
                    {"label": "Bebek / Çocuk", "append": "bebek spf 50"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka veya en ucuz ml fiyatı:",
                "options": [
                    {"label": "En Ucuz ₺/ml", "append": "", "sort": "unit_asc"},
                    {"label": "La Roche-Posay", "append": "La Roche Posay"},
                    {"label": "Bioderma", "append": "Bioderma"},
                    {"label": "Garnier", "append": "Garnier"},
                ],
            },
        ],
        "facets": [
            {"label": "La Roche-Posay", "append": "la roche posay"},
            {"label": "Bioderma", "append": "bioderma"},
            {"label": "Garnier", "append": "garnier"},
            {"label": "Bebek / Çocuk", "append": "bebek"},
        ],
    },

    # ── TEKNOLOJİ ──────────────────────────────────────────────────────
    "telefon": {
        "category": "tech",
        "search_category": "electronics",
        "default_sort": "price_asc",
        "question": "Hangi marka ve kapasitede telefon arıyorsun?",
        "steps": [
            {
                "id": "brand",
                "title": "Marka",
                "question": "Hangi marka telefon arıyorsun?",
                "options": [
                    {"label": "Apple iPhone", "append": "iPhone", "replace_base": True},
                    {"label": "Samsung Galaxy", "append": "Samsung Galaxy", "replace_base": True},
                    {"label": "Xiaomi / Redmi", "append": "Xiaomi Redmi", "replace_base": True},
                    {"label": "Honor / Oppo", "append": "Honor telefon", "replace_base": True},
                ],
            },
            {
                "id": "storage",
                "title": "Depolama",
                "question": "Depolama kapasitesi:",
                "options": [
                    {"label": "128 GB", "append": "128 GB"},
                    {"label": "256 GB", "append": "256 GB"},
                    {"label": "512 GB", "append": "512 GB"},
                    {"label": "Fark Etmez", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "15.000 TL altı", "min_price": None, "max_price": 15000},
            {"label": "15.000 – 40.000 TL", "min_price": 15000, "max_price": 40000},
            {"label": "40.000 TL+", "min_price": 40000, "max_price": None},
        ],
        "facets": [
            {"label": "iPhone", "append": "iphone"},
            {"label": "Samsung", "append": "samsung"},
            {"label": "Xiaomi", "append": "xiaomi"},
        ],
    },
    "kulaklik": {
        "category": "tech",
        "search_category": "electronics",
        "default_sort": "price_asc",
        "question": "Nasıl bir kulaklık arıyorsun?",
        "steps": [
            {
                "id": "form",
                "title": "Form",
                "question": "Kulaklık tipi:",
                "options": [
                    {"label": "Kablosuz Kulak İçi (TWS)", "append": "bluetooth kulak içi"},
                    {"label": "Kulak Üstü Bluetooth", "append": "bluetooth kulak üstü"},
                    {"label": "Oyuncu (Gaming)", "append": "oyuncu"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Apple AirPods", "append": "AirPods", "replace_base": True},
                    {"label": "JBL", "append": "JBL"},
                    {"label": "Sony", "append": "Sony"},
                    {"label": "Samsung Buds", "append": "Samsung Buds", "replace_base": True},
                    {"label": "Anker Soundcore", "append": "Anker"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "1.500 TL altı", "min_price": None, "max_price": 1500},
            {"label": "1.500 – 5.000 TL", "min_price": 1500, "max_price": 5000},
            {"label": "5.000 TL+", "min_price": 5000, "max_price": None},
        ],
        "facets": [
            {"label": "Kablosuz", "append": "kablosuz bluetooth"},
            {"label": "Kulak İçi", "append": "kulak içi"},
            {"label": "Kulak Üstü", "append": "kulak üstü"},
        ],
    },
    "klavye": {
        "category": "tech",
        "search_category": "electronics",
        "default_sort": "price_asc",
        "question": "Nasıl bir klavye arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Klavye türü:",
                "options": [
                    {"label": "Kablosuz / Ofis", "append": "kablosuz"},
                    {"label": "Mekanik", "append": "mekanik"},
                    {"label": "Oyuncu (RGB)", "append": "oyuncu"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Logitech", "append": "Logitech"},
                    {"label": "Razer", "append": "Razer"},
                    {"label": "SteelSeries", "append": "SteelSeries"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "facets": [
            {"label": "Kablosuz", "append": "kablosuz"},
            {"label": "Mekanik", "append": "mekanik"},
            {"label": "Oyuncu", "append": "oyuncu"},
        ],
    },
    "laptop": {
        "category": "tech",
        "search_category": "electronics",
        "default_sort": "price_asc",
        "question": "Ne için laptop arıyorsun?",
        "steps": [
            {
                "id": "use",
                "title": "Kullanım",
                "question": "Kullanım amacı:",
                "options": [
                    {"label": "Oyun (Gaming)", "append": "oyuncu"},
                    {"label": "Ofis / Günlük", "append": "ofis 16 GB"},
                    {"label": "MacBook", "append": "MacBook", "replace_base": True},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Lenovo", "append": "Lenovo"},
                    {"label": "Asus", "append": "Asus"},
                    {"label": "HP", "append": "HP"},
                    {"label": "MSI", "append": "MSI"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "25.000 TL altı", "min_price": None, "max_price": 25000},
            {"label": "25.000 – 50.000 TL", "min_price": 25000, "max_price": 50000},
            {"label": "50.000 TL+", "min_price": 50000, "max_price": None},
        ],
        "facets": [
            {"label": "Oyun", "append": "oyuncu"},
            {"label": "Ofis / Günlük", "append": "ofis"},
            {"label": "Öğrenci", "append": "ekonomik"},
        ],
    },
    "televizyon": {
        "category": "tech",
        "search_category": "electronics",
        "default_sort": "price_asc",
        "question": "Hangi ekran boyutunda televizyon arıyorsun?",
        "steps": [
            {
                "id": "size",
                "title": "Ekran Boyutu",
                "question": "Ekran boyutu:",
                "options": [
                    {"label": "43 İnç 4K", "append": "43 inç 4k"},
                    {"label": "50 İnç 4K", "append": "50 inç 4k"},
                    {"label": "55 İnç 4K", "append": "55 inç 4k"},
                    {"label": "65 İnç 4K", "append": "65 inç 4k"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Samsung", "append": "Samsung"},
                    {"label": "LG", "append": "LG"},
                    {"label": "Philips", "append": "Philips"},
                    {"label": "TCL", "append": "TCL"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "facets": [
            {"label": "55 İnç 4K", "append": "55 inç 4k"},
            {"label": "65 İnç 4K", "append": "65 inç 4k"},
            {"label": "50 İnç 4K", "append": "50 inç 4k"},
        ],
    },
    "kamera": {
        "category": "tech",
        "search_category": "electronics",
        "default_sort": "price_asc",
        "question": "Nasıl bir kamera arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Kamera türü:",
                "options": [
                    {"label": "Aksiyon Kamerası", "append": "aksiyon"},
                    {"label": "DSLR / Aynasız", "append": "aynasız"},
                    {"label": "Güvenlik Kamerası", "append": "güvenlik"},
                ],
            },
        ],
        "facets": [
            {"label": "Aksiyon Kamerası", "append": "aksiyon"},
            {"label": "DSLR", "append": "dslr"},
            {"label": "Güvenlik Kamerası", "append": "güvenlik"},
        ],
    },

    # ── EV & MUTFAK ────────────────────────────────────────────────────
    "supurge": {
        "category": "home",
        "search_category": "home",
        "default_sort": "price_asc",
        "question": "Nasıl bir süpürge arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Süpürge türü:",
                "options": [
                    {"label": "Dikey Şarjlı Süpürge", "append": "dikey şarjlı"},
                    {"label": "Robot Süpürge", "append": "robot"},
                    {"label": "Toz Torbasız Elektrikli", "append": "toz torbasız"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Dyson", "append": "Dyson"},
                    {"label": "Philips", "append": "Philips"},
                    {"label": "Roborock", "append": "Roborock"},
                    {"label": "Xiaomi", "append": "Xiaomi"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "facets": [
            {"label": "Dikey Şarjlı Süpürge", "append": "dikey şarjlı"},
            {"label": "Robot Süpürge", "append": "robot"},
            {"label": "Toz Torbasız Süpürge", "append": "toz torbasız"},
        ],
    },
    "airfryer": {
        "category": "home",
        "search_category": "home",
        "default_sort": "price_asc",
        "question": "Hangi kapasite ve markada airfryer arıyorsun?",
        "steps": [
            {
                "id": "size",
                "title": "Kapasite",
                "question": "Hazne kapasitesi:",
                "options": [
                    {"label": "4 – 5 L (1–2 Kişilik)", "append": "5 L"},
                    {"label": "XXL 6 – 7+ L (Aile Boy)", "append": "XXL"},
                    {"label": "Çift Hazneli", "append": "çift hazneli"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Philips", "append": "Philips"},
                    {"label": "Xiaomi", "append": "Xiaomi"},
                    {"label": "Cosori", "append": "Cosori"},
                    {"label": "Tefal", "append": "Tefal"},
                    {"label": "Tüm Markalar", "append": ""},
                ],
            },
        ],
        "facets": [
            {"label": "Philips XXL", "append": "Philips XXL"},
            {"label": "Xiaomi Airfryer", "append": "Xiaomi"},
            {"label": "Çift Hazneli", "append": "çift hazneli"},
        ],
    },
    "tencere": {
        "category": "home",
        "search_category": "home",
        "default_sort": "price_asc",
        "question": "Nasıl bir tencere arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Tür",
                "question": "Tencere türü:",
                "options": [
                    {"label": "Tencere Seti", "append": "seti"},
                    {"label": "Düdüklü Tencere", "append": "düdüklü"},
                    {"label": "Granit / Döküm", "append": "granit"},
                    {"label": "Çelik", "append": "çelik"},
                ],
            },
            {
                "id": "brand",
                "title": "Marka",
                "question": "Marka tercihin:",
                "options": [
                    {"label": "Karaca", "append": "Karaca"},
                    {"label": "Korkmaz", "append": "Korkmaz"},
                    {"label": "Tefal", "append": "Tefal"},
                    {"label": "Schafer", "append": "Schafer"},
                ],
            },
        ],
        "facets": [
            {"label": "Tencere Seti", "append": "seti"},
            {"label": "Düdüklü", "append": "düdüklü"},
            {"label": "Granit", "append": "granit"},
        ],
    },
    "hali": {
        "category": "home",
        "search_category": "home",
        "default_sort": "price_asc",
        "question": "Ne tür halı arıyorsun?",
        "steps": [
            {
                "id": "type",
                "title": "Oda / Tür",
                "question": "Kullanım alanı:",
                "options": [
                    {"label": "Salon Halısı", "append": "salon"},
                    {"label": "Yolluk / Koridor", "append": "yolluk"},
                    {"label": "Çocuk Odası", "append": "çocuk odası"},
                    {"label": "Makinede Yıkanabilir", "append": "yıkanabilir"},
                ],
            },
            {
                "id": "size",
                "title": "Ebat",
                "question": "Ölçü seç:",
                "options": [
                    {"label": "160x230 cm", "append": "160x230"},
                    {"label": "200x290 cm", "append": "200x290"},
                    {"label": "80x300 cm Yolluk", "append": "80x300"},
                ],
            },
        ],
        "facets": [
            {"label": "Salon Halısı", "append": "salon"},
            {"label": "Çocuk Odası Halısı", "append": "çocuk odası"},
            {"label": "Yolluk", "append": "yolluk"},
        ],
    },
}

# Geriye dönük uyumluluk: eski isimle erişen modüller/testler için alias
_CLARIFICATIONS = _TAXONOMY


# ── Kategori-Genel Taksonomi Yedeği ───────────────────────────────────
# Sabit sözlükte olmayan herhangi bir tek kelimelik genel sorgu (ör. "peynir",
# "gömlek", "serum", "monitör", "blender") için otomatik adım üreteci.

_GENERIC_CATEGORY_FALLBACK: dict[str, dict[str, Any]] = {
    "GIDA": {
        "category": "market",
        "search_category": "grocery",
        "default_sort": "unit_asc",
        "steps": [
            {
                "id": "size",
                "title": "Gramaj / Hacim",
                "question": "Hangi gramaj veya boyutu arıyorsun?",
                "options": [
                    {"label": "Küçük Boy (250g / 500ml)", "append": "500 g"},
                    {"label": "Standart (1 kg / 1 L)", "append": "1 kg"},
                    {"label": "Ekonomik Boy (2+ kg/L)", "append": "2 kg"},
                ],
            },
            {
                "id": "pref",
                "title": "Sıralama",
                "question": "Nasıl karşılaştıralım?",
                "options": [
                    {"label": "En Ucuz Birim Fiyat (₺/kg · ₺/L)", "append": "", "sort": "unit_asc"},
                    {"label": "En Ucuz Paket Fiyatı", "append": "", "sort": "price_asc"},
                ],
            },
        ],
    },
    "MODA": {
        "category": "fashion",
        "search_category": "fashion",
        "default_sort": "price_asc",
        "steps": [
            {
                "id": "gender",
                "title": "Kime",
                "question": "Kimin için arıyorsun?",
                "options": [
                    {"label": "Erkek", "append": "erkek"},
                    {"label": "Kadın", "append": "kadın"},
                    {"label": "Unisex", "append": "unisex"},
                    {"label": "Çocuk", "append": "çocuk"},
                ],
            },
            {
                "id": "color",
                "title": "Renk",
                "question": "Renk tercihin:",
                "options": [
                    {"label": "Siyah", "append": "siyah"},
                    {"label": "Beyaz", "append": "beyaz"},
                    {"label": "Bej", "append": "bej"},
                    {"label": "Lacivert", "append": "lacivert"},
                    {"label": "Fark Etmez", "append": ""},
                ],
            },
        ],
        "budget_options": [
            {"label": "500 TL altı", "min_price": None, "max_price": 500},
            {"label": "500 – 1.500 TL", "min_price": 500, "max_price": 1500},
            {"label": "1.500 TL+", "min_price": 1500, "max_price": None},
        ],
    },
    "KOZMETİK": {
        "category": "cosmetics",
        "search_category": "cosmetics",
        "default_sort": "unit_asc",
        "steps": [
            {
                "id": "pref",
                "title": "Tercih",
                "question": "Nasıl daraltmak istersin?",
                "options": [
                    {"label": "En Ucuz ₺/ml Birim Fiyat", "append": "", "sort": "unit_asc"},
                    {"label": "Nemlendirici / Hassas", "append": "nemlendirici"},
                    {"label": "Mat / Kalıcı", "append": "mat"},
                ],
            },
        ],
        "budget_options": [
            {"label": "300 TL altı", "min_price": None, "max_price": 300},
            {"label": "300 – 800 TL", "min_price": 300, "max_price": 800},
        ],
    },
    "TEKNOLOJİ": {
        "category": "tech",
        "search_category": "electronics",
        "default_sort": "price_asc",
        "steps": [
            {
                "id": "tier",
                "title": "Kullanım / Seviye",
                "question": "Kullanım amacın nedir?",
                "options": [
                    {"label": "Günlük / Fiyat-Performans", "append": ""},
                    {"label": "Oyuncu / Yüksek Performans", "append": "oyuncu"},
                    {"label": "Kablosuz / Taşınabilir", "append": "kablosuz"},
                ],
            },
        ],
        "budget_options": [
            {"label": "2.500 TL altı", "min_price": None, "max_price": 2500},
            {"label": "2.500 – 10.000 TL", "min_price": 2500, "max_price": 10000},
            {"label": "10.000 TL+", "min_price": 10000, "max_price": None},
        ],
    },
    "EV": {
        "category": "home",
        "search_category": "home",
        "default_sort": "price_asc",
        "steps": [
            {
                "id": "pref",
                "title": "Özellik",
                "question": "Tercih ettiğin özellik:",
                "options": [
                    {"label": "Set / Çoklu", "append": "seti"},
                    {"label": "Paslanmaz Çelik / Granit", "append": "çelik"},
                    {"label": "En Ucuz Seçenekler", "append": "", "sort": "price_asc"},
                ],
            },
        ],
    },
}

# Tek kelimeyken broad olarak ele alınacak ek kategori terimleri
_EXTRA_BROAD_SINGLE_WORDS = frozenset({
    "peynir", "yogurt", "makarna", "pirinc", "bulgur", "zeytin", "bal", "salca", "un", "seker", "yumurta", "tereyagi",
    "gomlek", "kazak", "sweatshirt", "hirka", "sort", "etek", "bot", "terlik", "corap", "esofman",
    "serum", "nemlendirici", "krem", "allik", "eyeliner", "oje", "deodorant", "rimel", "tonik",
    "monitor", "tablet", "mouse", "hoparlor", "yazici", "powerbank", "modem", "saat",
    "blender", "kettle", "mikser", "tava", "nevresim", "yastik", "havlu", "utu", "tost",
})


def _compose_query(base: str, append: str, replace_base: bool = False) -> str:
    if replace_base and append:
        return append.strip()
    if not append:
        return base.strip()
    b_norm = _norm(base)
    a_norm = _norm(append)
    if a_norm in b_norm:
        return base.strip()
    # Hacim/birim/tip ekleri sona, marka/cinsiyet öne veya mantıklı sıraya
    return f"{base.strip()} {append.strip()}".strip()


def _build_guided_payload(raw_query: str, entry: dict[str, Any], *, intent: str, missing_steps: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    term = raw_query.strip()
    steps_src = missing_steps if missing_steps is not None else entry.get("steps", [])
    steps_out: list[dict[str, Any]] = []
    for st in steps_src:
        opts_out = []
        for opt in st.get("options", []):
            append = opt.get("append", "")
            rep = bool(opt.get("replace_base", False))
            opts_out.append({
                "label": opt["label"],
                "append": append,
                "replace_base": rep,
                "query": _compose_query(term, append, replace_base=rep),
                "sort": opt.get("sort"),
                "next_branch": opt.get("next_branch"),
            })
        steps_out.append({
            "id": st["id"],
            "title": st["title"],
            "question": st["question"],
            "options": opts_out,
        })

    # Düz geriye dönük uyumlu options listesi
    flat_facets = entry.get("facets") or (steps_src[0].get("options", []) if steps_src else [])
    options_out = [
        {
            "label": f["label"],
            "query": _compose_query(term, f.get("append", ""), replace_base=bool(f.get("replace_base", False))),
        }
        for f in flat_facets
    ]

    return {
        "intent": intent,
        "term": term,
        "category": entry.get("category", "general"),
        "search_category": entry.get("search_category", "general"),
        "default_sort": entry.get("default_sort", "price_asc"),
        "question": entry.get("question") or (steps_out[0]["question"] if steps_out else f'"{term}" aramanı nasıl daraltalım?'),
        "options": options_out,
        "steps": steps_out,
        "branches": entry.get("branches") or {},
        "budget_options": entry.get("budget_options") or [],
        "allow_skip": True,
    }


def _find_taxonomy_root(normalized: str) -> tuple[str | None, dict[str, Any] | None]:
    """Yarı-net sorgularda ('Yudum ayçiçek yağı', 'MAC ruj', 'Mavi siyah tişört')
    kök taksonomi anahtarını bulur."""
    if normalized in _TAXONOMY:
        return normalized, _TAXONOMY[normalized]
    # Çok kelimeli anahtarları önce dene ("aycicek yagi", "gunes kremi", "bebek bezi")
    words = set(normalized.split())
    padded = f" {normalized} "
    for key in sorted(_TAXONOMY.keys(), key=lambda k: -len(k)):
        if " " in key:
            if f" {key} " in padded:
                return key, _TAXONOMY[key]
        else:
            if key in words:
                return key, _TAXONOMY[key]
            # Türkçe iyelik eki ("yagi", "tisortu", "ruju", "sutu", "ayakkabisi")
            if any(w.startswith(key) and len(w) <= len(key) + 3 for w in words):
                return key, _TAXONOMY[key]
    return None, None


def _filter_missing_steps(normalized: str, entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Yarı-net sorguda zaten belirtilmiş adımları eler, yalnızca eksik 1–2 kritik kırılımı döner."""
    words = set(normalized.split())
    has_brand = bool(words & ALL_KNOWN_BRANDS)
    has_volume = bool(_VOLUME_SIZE_RE.search(normalized))
    has_gender = bool(words & _GENDER_TOKENS)
    has_fit = bool(words & _FIT_TOKENS)
    has_color = bool(words & _COLOR_TOKENS)
    has_finish = bool(words & _FINISH_TOKENS)
    has_oil_type = bool(words & _OIL_TYPES)
    has_milk_type = bool(words & _MILK_TYPES)

    missing: list[dict[str, Any]] = []
    for step in entry.get("steps", []):
        sid = step["id"]
        if sid in ("size", "storage") and has_volume:
            continue
        if sid == "gender" and has_gender:
            continue
        if sid == "fit" and has_fit:
            continue
        if sid in ("color", "tone") and has_color:
            continue
        if sid == "finish" and has_finish:
            continue
        if sid == "brand" and has_brand:
            continue
        if sid == "pref" and has_brand:
            continue
        if sid == "type" and (has_oil_type or has_milk_type):
            continue
        # Adım içindeki bir seçenek zaten sorguda geçiyorsa bu adım dolu sayılır
        if any(
            opt.get("append") and _norm(opt["append"]) in normalized
            for opt in step.get("options", [])
        ):
            continue
        missing.append(step)
    # Yarı-net sorguda en fazla 2 kritik kırılım göster (kullanıcıyı boğma)
    return missing[:2]


def classify_query_intent(raw_query: str, category: str = "general") -> dict[str, Any]:
    """Sorguyu 3 sınıftan birine ayırır: `exact`, `semi_specific`, `broad`.

    Dönüş:
      {
        "intent": "exact" | "semi_specific" | "broad",
        "needs_clarification": bool,  # yalnızca broad için True
        "default_sort": "unit_asc" | "price_asc",
        "guided_filter": dict | None,
        "refinement_chips": list[dict],  # semi_specific sonuçlarının üstünde tek tık çipler
      }
    """
    q = (raw_query or "").strip()
    if not q or "\u200b" in q:
        return {
            "intent": "exact",
            "needs_clarification": False,
            "default_sort": "price_asc",
            "guided_filter": None,
            "refinement_chips": [],
        }

    # 1. URL veya Barkod -> kesinlikle EXACT
    digits_only = re.sub(r"[\s\-]", "", q)
    if _URL_RE.search(q) or _BARCODE_RE.match(digits_only):
        return {
            "intent": "exact",
            "needs_clarification": False,
            "default_sort": "price_asc",
            "guided_filter": None,
            "refinement_chips": [],
        }

    normalized = _norm(q)
    words = normalized.split()

    # 2. Tam ucu açık (BROAD) eşleşme: taksonomide birebir kayıtlı
    if normalized in _TAXONOMY:
        entry = _TAXONOMY[normalized]
        guided = _build_guided_payload(q, entry, intent="broad")
        return {
            "intent": "broad",
            "needs_clarification": True,
            "default_sort": entry.get("default_sort", "price_asc"),
            "guided_filter": guided,
            "refinement_chips": [],
        }

    # 2b. Taksonomide tekil olarak geçmeyen ama genel tek kelimelik kategori terimi
    if len(words) == 1 and normalized in _EXTRA_BROAD_SINGLE_WORDS:
        from app.search_orchestrator import classify_intent
        cat = classify_intent(q)
        fb = _GENERIC_CATEGORY_FALLBACK.get(cat)
        if fb:
            entry = {
                **fb,
                "question": f'"{q}" aramanı 1 dokunuşla netleştir:',
            }
            guided = _build_guided_payload(q, entry, intent="broad")
            return {
                "intent": "broad",
                "needs_clarification": True,
                "default_sort": entry.get("default_sort", "price_asc"),
                "guided_filter": guided,
                "refinement_chips": [],
            }

    # 3. Model kodu veya açık hacim/boyut + birden fazla kelime -> EXACT
    root_key, root_entry = _find_taxonomy_root(normalized)
    default_sort = (
        root_entry.get("default_sort", "price_asc")
        if root_entry
        else ("unit_asc" if category in ("grocery", "cosmetics") else "price_asc")
    )

    if _MODEL_TOKEN_RE.search(normalized):
        return {
            "intent": "exact",
            "needs_clarification": False,
            "default_sort": default_sort,
            "guided_filter": None,
            "refinement_chips": [],
        }

    # 4. Yarı net sorgu (SEMI_SPECIFIC): bilinen kök ürün + 1-2 özellik/marka var ama
    #    kritik 1-2 kırılım hâlâ eksik (örn. "Yudum ayçiçek yağı", "MAC ruj", "Mavi siyah tişört")
    if root_entry and 2 <= len(words) <= 4:
        missing = _filter_missing_steps(normalized, root_entry)
        if missing:
            guided = _build_guided_payload(q, root_entry, intent="semi_specific", missing_steps=missing)
            refinement_chips = [
                {
                    "group": st["title"],
                    "step_id": st["id"],
                    "options": st["options"],
                }
                for st in guided["steps"]
            ]
            return {
                "intent": "semi_specific",
                "needs_clarification": False,  # Sonuçları HEMEN göster, engelleme!
                "default_sort": default_sort,
                "guided_filter": guided,
                "refinement_chips": refinement_chips,
            }

    # 5. Varsayılan -> EXACT
    return {
        "intent": "exact",
        "needs_clarification": False,
        "default_sort": default_sort,
        "guided_filter": None,
        "refinement_chips": [],
    }


def get_clarification(raw_query: str) -> dict[str, Any] | None:
    """Geriye dönük uyumlu yardımcı: yalnızca BROAD sorgularda daraltma şemasını döner."""
    info = classify_query_intent(raw_query)
    if info["intent"] == "broad" and info["guided_filter"]:
        return info["guided_filter"]
    return None
