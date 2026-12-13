"""Marka veri modeli ve "aynı ürün farklı isimle" eşleştirme.

İki bağımsız parça:

1. Marka rehberi (`BRANDS`, `extract_brand`): ürün başlığından marka çıkarır,
   /marka/{slug} SEO sayfalarının veri kaynağıdır.
2. Ürün eşleştirme (`product_signature`, `same_product_score`,
   `group_same_products`): farklı mağazalarda farklı yazılmış başlıkların
   (örn. "Samsung Galaxy S24 256 GB" / "GALAXY S24 256GB Samsung") aynı ürün
   olup olmadığına karar verir. Marka, model kodu ve ölçü (GB, ml, kg ...)
   uyuşmazlığı kesin red sebebidir; bunlar uyuştuktan sonra metin benzerliği
   (FuzzyMatcher) bakılır. Bu sayede "S24" ile "S24 Ultra" veya 128 GB ile
   256 GB yanlışlıkla birleştirilmez.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.matching_engine import FuzzyMatcher
from app.text_utils import normalize_turkish

# ── Marka rehberi ────────────────────────────────────────────
# slug -> (görünen ad, iç kategori anahtarı [ALL_STORES_MAP], takma adlar, açıklama)
# Takma adlar normalize (küçük harf, ASCII) yazılır.
_BRAND_DEFS: list[tuple[str, str, str, tuple[str, ...], str]] = [
    ("apple", "Apple", "tech", ("apple", "iphone", "ipad", "macbook", "airpods"),
     "iPhone, iPad, MacBook ve AirPods fiyatlarını mağazalar arasında karşılaştır."),
    ("samsung", "Samsung", "tech", ("samsung", "galaxy"),
     "Samsung Galaxy telefon, televizyon ve beyaz eşya fiyatlarını karşılaştır."),
    ("xiaomi", "Xiaomi", "tech", ("xiaomi", "redmi", "poco"),
     "Xiaomi, Redmi ve POCO ürünlerinde en uygun fiyatı bul."),
    ("lenovo", "Lenovo", "tech", ("lenovo", "thinkpad", "ideapad", "legion"),
     "Lenovo dizüstü bilgisayar ve aksesuar fiyatlarını karşılaştır."),
    ("asus", "ASUS", "tech", ("asus", "rog", "zenbook", "vivobook"),
     "ASUS dizüstü, ekran kartı ve anakart fiyatlarını karşılaştır."),
    ("hp", "HP", "tech", ("hp", "hewlett packard", "pavilion", "omen"),
     "HP bilgisayar ve yazıcı fiyatlarını karşılaştır."),
    ("sony", "Sony", "tech", ("sony", "playstation", "bravia"),
     "Sony televizyon, kulaklık ve PlayStation fiyatlarını karşılaştır."),
    ("lg", "LG", "tech", ("lg",),
     "LG televizyon, monitör ve beyaz eşya fiyatlarını karşılaştır."),
    ("philips", "Philips", "home", ("philips",),
     "Philips küçük ev aletleri ve kişisel bakım ürünlerini karşılaştır."),
    ("arcelik", "Arçelik", "home", ("arcelik",),
     "Arçelik beyaz eşya ve küçük ev aletleri fiyatlarını karşılaştır."),
    ("beko", "Beko", "home", ("beko",),
     "Beko buzdolabı, çamaşır makinesi ve ankastre fiyatlarını karşılaştır."),
    ("vestel", "Vestel", "home", ("vestel",),
     "Vestel televizyon ve beyaz eşya fiyatlarını karşılaştır."),
    ("bosch", "Bosch", "home", ("bosch",),
     "Bosch beyaz eşya ve el aletleri fiyatlarını karşılaştır."),
    ("nike", "Nike", "fashion", ("nike",),
     "Nike ayakkabı ve spor giyim fiyatlarını karşılaştır."),
    ("adidas", "Adidas", "fashion", ("adidas",),
     "Adidas ayakkabı ve spor giyim fiyatlarını karşılaştır."),
    ("puma", "Puma", "fashion", ("puma",),
     "Puma ayakkabı ve spor giyim fiyatlarını karşılaştır."),
    ("loreal", "L'Oréal", "beauty", ("loreal", "l'oreal"),
     "L'Oréal saç ve cilt bakım ürünlerini karşılaştır."),
    ("nivea", "Nivea", "beauty", ("nivea",),
     "Nivea cilt bakımı ürünlerinde en uygun fiyatı bul."),
    ("garnier", "Garnier", "beauty", ("garnier",),
     "Garnier saç ve cilt bakım ürünlerini karşılaştır."),
    ("pinar", "Pınar", "market", ("pinar",),
     "Pınar süt, yoğurt ve şarküteri ürünlerinin market fiyatlarını karşılaştır."),
    ("ulker", "Ülker", "market", ("ulker",),
     "Ülker çikolata ve bisküvi ürünlerinin market fiyatlarını karşılaştır."),
    ("eti", "Eti", "market", ("eti",),
     "Eti bisküvi ve atıştırmalık ürünlerinin market fiyatlarını karşılaştır."),
    ("ariel", "Ariel", "market", ("ariel",),
     "Ariel deterjan fiyatlarını marketler arasında karşılaştır."),
    ("persil", "Persil", "market", ("persil",),
     "Persil deterjan fiyatlarını marketler arasında karşılaştır."),
    ("nescafe", "Nescafé", "market", ("nescafe",),
     "Nescafé kahve ürünlerinin market fiyatlarını karşılaştır."),
]

BRANDS: dict[str, dict[str, Any]] = {
    slug: {"name": name, "category": category, "aliases": aliases, "description": desc}
    for slug, name, category, aliases, desc in _BRAND_DEFS
}


def _norm(text: str) -> str:
    text = normalize_turkish(text or "")
    # "S24+" / "iPhone 15 +" ayri bir urun (Plus); "+" varyant kelimesine cevrilir.
    # "GPS + Cellular", "Sim + eSIM" gibi iki yanı boşluklu "+" bağlaçtır,
    # varyant değil: önce onu kaldır (Apple Watch Series 10 GPS + Cellular
    # "plus" sanılıp eleniyordu).
    text = re.sub(r"\s\+\s+(?=[a-z])", " ", text)
    text = re.sub(r"(?<=[a-z0-9])\s?\+", " plus", text)
    return re.sub(r"\s+", " ", text).strip()


# Takma ad -> slug; uzun takma adlar önce denensin diye uzunluğa göre sıralı.
_ALIAS_INDEX: list[tuple[re.Pattern[str], str]] = sorted(
    (
        (re.compile(rf"(?<![a-z0-9]){re.escape(_norm(alias))}(?![a-z0-9])"), slug)
        for slug, meta in BRANDS.items()
        for alias in meta["aliases"]
    ),
    key=lambda item: -len(item[0].pattern),
)

# Marka rehberinde "iphone" gibi alt-marka takma adı, başlıkta marka adı
# yazmasa da markayı belirler. Başlıkta iki farklı marka geçerse (aksesuar
# ürünleri: "iPhone 15 Samsung şarj aleti") ilk geçen kazanır.


def extract_brand(title: str) -> str | None:
    """Başlıktaki markanın slug'ını döner; tanınmıyorsa None."""
    text = _norm(title)
    if not text:
        return None
    best: tuple[int, str] | None = None
    for pattern, slug in _ALIAS_INDEX:
        m = pattern.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), slug)
    return best[1] if best else None


def get_brand(slug: str) -> dict[str, Any] | None:
    meta = BRANDS.get((slug or "").lower())
    return {"slug": slug.lower(), **meta} if meta else None


def brands_for_category(category: str) -> list[dict[str, Any]]:
    return [
        {"slug": slug, **meta}
        for slug, meta in BRANDS.items()
        if meta["category"] == category
    ]


# ── Ürün imzası ──────────────────────────────────────────────

# Ölçü birimi -> (kanonik birim, çarpan). Hacim ml'e, ağırlık g'a, bellek GB'a.
_UNIT_CANON = {
    "gb": ("gb", 1.0), "tb": ("gb", 1024.0), "mb": ("gb", 1 / 1024),
    "ml": ("ml", 1.0), "cl": ("ml", 10.0), "l": ("ml", 1000.0), "lt": ("ml", 1000.0),
    "g": ("g", 1.0), "gr": ("g", 1.0), "kg": ("g", 1000.0),
    "mah": ("mah", 1.0), "w": ("w", 1.0),
    "inc": ("inch", 1.0), "inch": ("inch", 1.0), "cm": ("cm", 1.0),
}
_SPEC_RE = re.compile(
    # "/s" ile biten hız değerleri ("7450/6900 MB/S", "1050MB/s") ölçü değildir.
    r"(?<![a-z0-9])(\d{1,5}(?:[.,]\d{1,2})?)\s*(gb|tb|mb|ml|cl|lt|l|kg|gr|g|mah|w|inch|inc|cm)(?![a-z])(?!\s*/\s*s)"
)
# Marka dışı model kodu: hem harf hem rakam içeren belirteç (s24, a15, 65uq8000).
_MODEL_RE = re.compile(r"(?<![a-z0-9])(?=[a-z0-9-]*[a-z])(?=[a-z0-9-]*\d)[a-z0-9]+(?:-[a-z0-9]+)*(?![a-z0-9])")
# Model kodu sayılmayacak belirteçler (ölçü: 256gb, 5g, 4k, 1lt ...).
_NOT_MODEL_RE = re.compile(r"^\d+(?:gb|tb|mb|ml|cl|lt|l|kg|gr|g|mah|w|inch|inc|cm|k|x|li|lu)$")
# Anlam ayıran varyant kelimeleri: biri diğerinde yoksa farklı üründür.
_VARIANT_WORDS = frozenset({
    "pro", "max", "ultra", "plus", "mini", "lite", "fe", "air", "se",
    "zero", "diet", "light", "laktozsuz", "sekersiz", "yagsiz",
})


# İçerik varyantları: model eki (pro/max/mini) değil, ürünün kendisini
# değiştiren ifadeler (Zero kola ≠ kola, laktozsuz süt ≠ süt).
_CONTENT_VARIANTS = frozenset({"zero", "diet", "light", "laktozsuz", "sekersiz", "yagsiz"})


# Çoklu paket: "4'lü", "2 li", "6 adet" (normalize sonrası ü->u, ı->i).
# "x" biçimleri bilerek dışarıda: "120x180 cm" gibi boyutlarla karışıyor;
# gerçek paketlerde neredeyse her zaman "adet" ya da "'lü" da geçiyor.
_PACK_RE = re.compile(r"(?<![a-z0-9])(\d{1,2})\s*(?:'\s*l[iu]\b|l[iu]\b|adet\b)")


def extract_pack_count(title: str) -> int | None:
    """Başlıktaki çoklu paket adedi (2-48); tekli/belirsizse None."""
    text = _norm(title)
    # "1 Lt X 60 Adet", "x 96 adet (8 koli)": "x" ile yazılan adet her zaman
    # çoklu pakettir (eskiden 48 üstü yok sayılıyor, 24'lük koli paket, 60'lık
    # koli tekli sanılıyordu).
    mx = re.search(r"(?<![a-z0-9])x\s*(\d{1,3})\s*adet\b", text)
    if mx and 2 <= int(mx.group(1)) <= 500:
        return int(mx.group(1))
    m = _PACK_RE.search(text)
    if m:
        n = int(m.group(1))
        if 2 <= n <= 48:
            return n
    # "4x1 Lt", "6 x 200 ml", "12x330ml": adet × birim ölçü (boyut "120x180 cm"
    # değil: yalnız hacim/ağırlık birimleriyle).
    mu = re.search(r"(?<![a-z0-9])(\d{1,2})\s*x\s*\d+(?:[.,]\d+)?\s*(?:lt|l|litre|ml|cl|gr|g|kg)(?![a-z])", text)
    if mu and 2 <= int(mu.group(1)) <= 48:
        return int(mu.group(1))
    return None


@dataclass(frozen=True)
class ProductSignature:
    brand: str | None
    models: frozenset[str] = field(default_factory=frozenset)
    specs: frozenset[tuple[str, float]] = field(default_factory=frozenset)
    variants: frozenset[str] = field(default_factory=frozenset)


def _parse_number(raw: str) -> float:
    return float(raw.replace(",", "."))


def product_signature(title: str) -> ProductSignature:
    text = _norm(title)
    specs: set[tuple[str, float]] = set()
    for num, unit in _SPEC_RE.findall(text):
        canon, factor = _UNIT_CANON[unit]
        specs.add((canon, round(_parse_number(num) * factor, 3)))
    pack = extract_pack_count(title)
    if pack:
        specs.add(("adet", float(pack)))
    stripped = _SPEC_RE.sub(" ", text)
    models = {
        m for m in _MODEL_RE.findall(stripped) if not _NOT_MODEL_RE.match(m)
    }
    words = set(re.findall(r"[a-z]+", stripped))
    return ProductSignature(
        brand=extract_brand(title),
        models=frozenset(models),
        specs=frozenset(specs),
        variants=frozenset(words & _VARIANT_WORDS),
    )


# ── Eşleştirme ───────────────────────────────────────────────

_matcher = FuzzyMatcher()
SAME_PRODUCT_THRESHOLD = 0.6


def _specs_conflict(a: ProductSignature, b: ProductSignature, ignore_pack: bool = False) -> bool:
    """Aynı ölçü türü iki tarafta da varsa değerleri birebir uymalı.

    "adet" (çoklu paket) özel: bir tarafta 4'lü paket varken diğer tarafta
    paket bilgisi yoksa tekli kabul edilir ve ÇATIŞIR -- 4'lü 1 L süt, tekli
    1 L sütle aynı ürün değildir ("En Yüksek" istatistiğini ve birim fiyatı
    bozuyordu)."""
    if ignore_pack:
        a = ProductSignature(a.brand, a.models, frozenset(x for x in a.specs if x[0] != "adet"), a.variants)
        b = ProductSignature(b.brand, b.models, frozenset(x for x in b.specs if x[0] != "adet"), b.variants)
    if any(k == "adet" for k, _ in a.specs) != any(k == "adet" for k, _ in b.specs):
        return True
    kinds_a = {kind: set() for kind, _ in a.specs}
    kinds_b = {kind: set() for kind, _ in b.specs}
    for kind, val in a.specs:
        kinds_a[kind].add(val)
    for kind, val in b.specs:
        kinds_b[kind].add(val)
    # Kapsama: bir taraf diğerinin değerlerini içeriyorsa çatışma yok
    # ("8 GB 128 GB" ~ "128 GB"); ikisi de farklı değer taşıyorsa çatışır
    # (128 GB vs 256 GB, "8 GB 128 GB" vs "8 GB 256 GB").
    return any(
        not (kinds_a[k] <= kinds_b[k] or kinds_b[k] <= kinds_a[k])
        for k in kinds_a.keys() & kinds_b.keys()
    )


def same_product_score(title_a: str, title_b: str) -> float:
    """İki başlığın aynı ürün olma skoru (0–1). Kesin uyuşmazlıkta 0.0."""
    sig_a, sig_b = product_signature(title_a), product_signature(title_b)

    if sig_a.brand and sig_b.brand and sig_a.brand != sig_b.brand:
        return 0.0
    if _specs_conflict(sig_a, sig_b):
        return 0.0
    # Model kodları iki tarafta da varsa en az biri ortak olmalı ve kümeler
    # birbirini kapsamalı ("s24" vs "s24" tamam; "s24" vs "s23" red).
    if sig_a.models and sig_b.models:
        if not (sig_a.models <= sig_b.models or sig_b.models <= sig_a.models):
            return 0.0
    if sig_a.variants != sig_b.variants:
        return 0.0

    # Ölçüler yukarıda birebir doğrulandı; metin benzerliğini ölçüsüz
    # çekirdek başlık üzerinden hesapla ("256 GB" / "256GB" yazım farkı skoru bozmasın).
    core_a = _SPEC_RE.sub(" ", _norm(title_a))
    core_b = _SPEC_RE.sub(" ", _norm(title_b))
    score = _matcher.score(core_a, core_b)
    # Aynı model kodu güçlü kanıt: sırası/yazımı farklı başlıklarda skoru yükselt.
    if sig_a.models and sig_b.models and sig_a.models & sig_b.models:
        score = min(1.0, score + 0.15)
    # Aynı marka + aynı ölçü küçük bir güven artışıdır.
    if sig_a.brand and sig_a.brand == sig_b.brand:
        score = min(1.0, score + 0.05)
    return round(score, 4)


def are_same_product(title_a: str, title_b: str, threshold: float = SAME_PRODUCT_THRESHOLD) -> bool:
    return same_product_score(title_a, title_b) >= threshold


def group_same_products(
    items: Iterable[dict[str, Any]],
    title_key: str = "title",
    threshold: float = SAME_PRODUCT_THRESHOLD,
) -> list[list[dict[str, Any]]]:
    """Ürün sözlüklerini aynı ürün kümelerine ayırır (açgözlü, ilk-uyan küme).

    Küme temsilcisi ilk eleman başlığıdır; girdi sırası korunur. Aynı mağazanın
    iki ürünü de aynı kümeye girebilir -- mağaza ayrımı çağıran tarafın işi.
    """
    groups: list[list[dict[str, Any]]] = []
    for item in items:
        title = str(item.get(title_key) or "")
        placed = False
        for group in groups:
            if are_same_product(str(group[0].get(title_key) or ""), title, threshold):
                group.append(item)
                placed = True
                break
        if not placed:
            groups.append([item])
    return groups


# ── Marka sayfası ürün özeti ─────────────────────────────────

def summarize_brand_products(
    rows: Iterable[dict[str, Any]],
    slug: str,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """price_history satırlarından (yeniden eskiye sıralı) marka ürün özeti çıkarır.

    Her ürün anahtarının en güncel fiyatı alınır, markaya ait olanlar süzülür,
    farklı mağazalardaki aynı ürünler `group_same_products` ile tek satırda
    toplanır. Dönen her öğe: title, min_price, min_source, store_count, offers
    (mağaza başına en ucuz teklif). Çok mağazada bulunan ürünler önce gelir.
    """
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        key, price, title = row.get("product_key"), row.get("price"), row.get("title")
        if not key or not title or price is None or key in latest:
            continue
        try:
            price_f = float(price)
        except (TypeError, ValueError):
            continue
        if price_f <= 0 or extract_brand(title) != slug:
            continue
        latest[key] = {"title": title, "price": price_f, "source": row.get("source") or "", "url": row.get("url") or ""}

    result = []
    for group in group_same_products(latest.values()):
        by_source: dict[str, dict[str, Any]] = {}
        for item in group:
            cur = by_source.get(item["source"])
            if cur is None or item["price"] < cur["price"]:
                by_source[item["source"]] = item
        offers = sorted(by_source.values(), key=lambda o: o["price"])
        best = offers[0]
        result.append({
            "title": best["title"],
            "min_price": best["price"],
            "min_source": best["source"],
            "store_count": len(offers),
            "offers": offers,
        })
    result.sort(key=lambda g: (-g["store_count"], g["min_price"]))
    return result[:limit]


# ── Sorguya göre alaka süzgeci ───────────────────────────────
# Mağaza arama motorları "iphone 15" için iPhone 14/17, kılıf, kablo ve "AirPods
# görünümlü" taklitleri de döndürüyor; en ucuz etiketi bunlara düşünce kullanıcı
# güveni bozuluyor. Model/numara içeren (spesifik) sorgularda başlık da aynı
# modeli, aynı varyantı ve uyumlu ölçüleri taşımalıdır.

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_NOISE_TOKENS = frozenset({
    "uyumlu", "gorunumlu", "benzeri", "muadil", "yedek", "uclari", "ucu",
    "kilif", "kilifi", "kablo", "kablosu", "adaptor", "koruyucu", "tutucu",
    "standi", "aparat", "aparati", "sticker", "etiket",
})


def _title_tokens(title: str) -> list[str]:
    return _TOKEN_RE.findall(_SPEC_RE.sub(" ", _norm(title)))


def _query_numbers(query: str) -> set[str]:
    """Sorguda tek başına duran 1-4 haneli sayılar ("iphone 15" -> {"15"},
    "rtx 4060" -> {"4060"}). 4 haneli model numaraları eskiden yok sayılıyordu:
    "rtx 4060" aramasında RTX 3050/5050 kartları da "eşleşme" sayılıyordu."""
    return {t for t in _title_tokens(query) if t.isdigit() and len(t) <= 4}


def _glued_number_tokens(query: str) -> set[str]:
    """Sorguda ayrı yazılan önek+sayı çiftlerinin bitişik biçimi:
    "rtx 4060" → {"rtx4060"}, "galaxy s 24" değil (yalnız harf+sayı)."""
    toks = _title_tokens(query)
    return {
        f"{a}{b}" for a, b in zip(toks, toks[1:])
        if a.isalpha() and b.isdigit()
    }


def is_specific_query(query: str) -> bool:
    sig = product_signature(query)
    return bool(sig.models or _query_numbers(query))


_STORAGE_SIZES = frozenset({"16", "32", "64", "128", "256", "512", "1024"})


def title_matches_query(query: str, title: str, allow_packs: bool = False) -> bool:
    """Başlık, sorgunun istediği model/varyant/ölçüyü taşıyor mu.

    allow_packs=True: aynı ürünün çoklu paketi de ("1 lt" sorgusuna "1 Lt
    4'lü") kabul edilir -- tekli sonuç azken yedek olarak kullanılır."""
    q_sig, t_sig = product_signature(query), product_signature(title)
    q_numbers = _query_numbers(query)
    tokens = set(_title_tokens(title))

    # Başlık yalnızca marka adından ibaretse (ör. "Nike") doğrulanamaz.
    if len(tokens) <= 1 and extract_brand(title):
        return False

    if q_sig.brand and t_sig.brand and q_sig.brand != t_sig.brand:
        return False
    # Sorgu hiçbir ölçü belirtmiyorsa ("tuvalet kağıdı", "selpak peçete")
    # tekli/paket asimetrisi uygulanmaz: aksi halde paketsiz TEK bir başlık
    # bulunca 32'li/40'lı bütün paketler eleniyordu (47 → 1 sonuç).
    if q_sig.specs and _specs_conflict(q_sig, t_sig, ignore_pack=allow_packs):
        return False

    specific = bool(q_sig.models or q_numbers)
    if not specific:
        # Ölçülü ama modelsiz sorgu ("coca cola 1 lt"): sorguda olmayan
        # varyant (Zero/Light/şekersiz) başka üründür.
        if q_sig.specs and (t_sig.variants & _CONTENT_VARIANTS) - q_sig.variants:
            return False
        return True  # genel sorgu ("nike air max"): mevcut süzgeçlere bırak

    # Birimsiz depolama boyutu ("iphone 16 pro max 256"): başlıktaki "256 GB"
    # ifadesi _SPEC_RE ile token'lardan çıkarıldığı için eşleşmiyordu (46 ham
    # sonuçtan 1'i kalıyordu). Yalnız tipik depolama boyutları ve GB/TB için:
    # "iphone 15" sorgusu "15 W" gibi ölçülerle eşleşmesin.
    storage_vals = {str(int(v)) for kind, v in t_sig.specs if kind in ("gb", "tb") and float(v).is_integer()}
    # Birimsiz gramaj/hacim ("nutella 750", "pınar süt 500"): başlıktaki
    # "750 gr" token'lardan çıkarıldığı için 38 ham sonucun tamamı eleniyordu.
    # Ekran boyutu da ("samsung tv 55" → '55 inch'). Küçük sayılar (< 40)
    # model numarasıyla karışmasın diye dışarıda ("iphone 15" ≠ "15 ml").
    measure_vals = {
        str(int(v)) for kind, v in t_sig.specs
        if kind in ("g", "ml", "inch") and float(v).is_integer() and v >= 40
    }
    glued = _glued_number_tokens(query)
    numbers_ok = all(
        n in tokens
        or (n in _STORAGE_SIZES and n in storage_vals)
        or n in measure_vals
        or any(g.endswith(n) and g in tokens for g in glued)
        for n in q_numbers
    )
    if not q_sig.models <= tokens or not numbers_ok:
        return False
    if q_sig.variants != t_sig.variants:
        return False
    query_tokens = set(_title_tokens(query))
    if (tokens & _NOISE_TOKENS) - query_tokens:
        return False
    return True


def filter_relevant_products(
    query: str,
    products: list[dict[str, Any]],
    title_key: str = "title",
) -> list[dict[str, Any]]:
    """Sorguya uymayan ürünleri eler.

    Spesifik (model/numara içeren) sorguda hiçbir ürün uymazsa boş liste döner:
    "galaxy s24" için S25/A37 göstermek ve birine "En Ucuz" demek, "bulunamadı"
    demekten daha kötü. Genel sorguda (marka + tür) hiçbiri uymazsa liste
    olduğu gibi kalır; orada karar mevcut süzgeçlerindir."""
    kept = [p for p in products if title_matches_query(query, str(p.get(title_key) or ""))]
    if kept:
        return kept
    return [] if is_specific_query(query) else products
