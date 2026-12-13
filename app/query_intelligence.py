"""Veriden öğrenen sorgu tanıma katmanı.

Elle terim ekleme yerine üç mekanizma:

  1. correct_query() — rapidfuzz ile yazım hatası toleranslı düzeltme.
     Sorgudaki her kelime, statik kategori kelime setleri + öğrenilmiş
     kelime dağarcığından oluşan havuzdaki en yakın terimle (yeterince
     yüksek benzerlik skorunda) değiştirilir. Zayıf eşleşmelerde kelime
     olduğu gibi bırakılır (yanlış "düzeltme" riskini önlemek için).

  2. learn_from_products() / refresh_learned_vocabulary() — günlük cron
     ve katalog crawler'ında çağrılır; gerçek ürün başlıklarından kelime
     çıkarıp app/vocabulary_store.py üzerinden AYRI bir Supabase tablosuna
     (app_state blob'undan bağımsız, atomik sayaç artırma ile) kaydeder.
     Böylece kapsam elle değil, siteye gelen gerçek envanterle birlikte
     otomatik büyür.

  3. classify_from_learned_vocabulary() — classify_intent() statik
     setlerde eşleşme bulamazsa, öğrenilmiş kelime dağarcığına bakar.

Öğrenilmiş kelime dağarcığı, arama başına Supabase'e gitmemek için
process içi kısa süreli önbelleğe alınır (bkz. _VOCAB_CACHE_TTL).
"""
from __future__ import annotations

import re
import time
from collections import Counter

try:
    from rapidfuzz import process, fuzz
    _RAPIDFUZZ_AVAILABLE = True
except ImportError:
    _RAPIDFUZZ_AVAILABLE = False

_STOPWORDS = {
    "ve", "ile", "icin", "için", "bir", "bu", "su", "şu", "o", "de", "da",
    "ki", "mi", "mı", "mu", "mü", "en", "cok", "çok", "adet", "set", "takim",
    "takım", "yeni", "orijinal", "marka", "ucuz", "indirimli", "kampanya",
    "fiyat", "fiyatı", "fiyati", "satın", "satin", "al", "alma",
}

_MIN_WORD_LEN = 3
_MIN_CORRECTABLE_LEN = 5
# Kategori setlerinde olmayan ama doğru yazılmış ürün kelimeleri: düzeltici
# bunları "bilinen" sayar (sınıflandırmayı etkilemez). Ör. "kreatin" (sporcu
# takviyesi) "keratin"e (saç bakımı) çevriliyordu.
_KNOWN_CORRECT_WORDS = {
    "kreatin", "glutamin", "bcaa", "whey", "kolajen", "magnezyum", "omega",
    "gainer", "preworkout", "karnitin", "melatonin", "probiyotik",
    "termos", "matara", "scooter", "kaykay", "paten", "tripod", "powerbank",
}
_FUZZY_SCORE_CUTOFF = 84
# Bir kelimenin "öğrenilmiş" sayılıp kullanılması için gereken min. gözlem sayısı
_MIN_LEARNED_COUNT = 3
# Process içi önbellek — her arama isteğinde Supabase'e gitmemek için
_VOCAB_CACHE_TTL = 600  # saniye
_vocab_cache: dict[str, str] = {}
_vocab_cache_ts: float = 0.0


def _normalize_tr(text: str) -> str:
    tr_map = str.maketrans("şğıöüçŞĞİÖÜÇ", "sgioucSGIOUC")
    return text.lower().translate(tr_map)


def _static_vocabulary() -> set[str]:
    """Kategori anahtar kelime setlerinden tek-kelimelik terimler."""
    from app.search_orchestrator import CATEGORY_KEYWORD_SETS
    vocab = set()
    for kw_set in CATEGORY_KEYWORD_SETS.values():
        for term in kw_set:
            if " " not in term and "-" not in term:
                vocab.add(_normalize_tr(term))
    return vocab


def _learned_vocabulary() -> dict[str, str]:
    """{kelime: kategori} — ayrı vocabulary tablosundan, process içi
    önbellekle (10 dk TTL) okunur."""
    global _vocab_cache, _vocab_cache_ts
    now = time.monotonic()
    if _vocab_cache and (now - _vocab_cache_ts) < _VOCAB_CACHE_TTL:
        return _vocab_cache
    try:
        from app.vocabulary_store import fetch_learned_vocabulary
        _vocab_cache = fetch_learned_vocabulary(min_count=_MIN_LEARNED_COUNT)
        _vocab_cache_ts = now
    except Exception:
        pass
    return _vocab_cache


def classify_from_learned_vocabulary(q_lower: str, q_normalized: str) -> str | None:
    """classify_intent() statik setlerde eşleşme bulamazsa çağrılır."""
    learned = _learned_vocabulary()
    if not learned:
        return None
    words = set(re.findall(r"\w+", q_normalized))
    votes = Counter()
    for w in words:
        cat = learned.get(w)
        if cat and cat != "GENEL":
            votes[cat] += 1
    if votes:
        return votes.most_common(1)[0][0]
    return None


# ASCII yazılmış Türkçe kelimeler ("telefon kilifi", "laptop cantasi"):
# mağaza arama motorlarının çoğu "kilifi"yi "kılıfı" ile eşleştirmiyor ve 0
# sonuç dönüyordu. Kök sözlüğü + ünlü uyumuyla ek düzeltmesi.
_TR_ROOTS = (
    "kılıf", "çanta", "bulaşık", "çamaşır", "kulaklık", "şarj", "süpürge", "ütü",
    "buzdolabı", "fırın", "kızartma", "çay", "şeker", "yağ", "süt", "peynir",
    "dizüstü", "akıllı", "ayakkabı", "gömlek", "tişört", "şort", "eşofman",
    "hırka", "kadın", "erkek", "çocuk", "oyuncak", "kitaplık", "halı", "yastık",
    "kaşık", "çatal", "bıçak", "şampuan", "güneş", "diş", "fırça", "tıraş",
    "ısıtıcı", "soğutucu", "aspiratör", "çaydanlık", "öğütücü", "kağıt", "ıslak",
    "maması", "kuş", "çadır", "şişme", "çorap", "iç", "sütyen", "külot", "çizme",
    "sırt", "saç", "kırtasiye", "defter", "boyası", "çikolata", "bisküvi",
    "deterjanı", "yumuşatıcı", "sıvı", "toz", "mutfak", "temizlik", "çekiç",
    "matkap", "vidalı", "şemsiye", "cüzdan", "gözlük", "küpe", "kolye", "yüzük",
    "bileklik", "parfüm", "ruj", "fondöten", "maskara", "oje", "kremi", "losyon",
    "jel", "köpük", "tıraş", "ağız", "duş", "banyo", "havlu", "nevresim",
    "çarşaf", "yorgan", "battaniye", "perde", "lamba", "aydınlatma", "ampul",
    "priz", "uzatma", "kablosu", "şarjı", "tablet", "kılıfı", "çantası",
    "makinesi", "bilgisayar", "masaüstü", "oyuncu", "koltuk", "sandalye",
    "çekmece", "dolap", "gardırop", "ayakkabılık", "kömür", "mangal", "ızgara",
    "tencere", "tava", "düdüklü", "bardak", "fincan", "kupa", "tabak", "kase",
    "çırpıcı", "doğrayıcı", "rondo", "mikser", "kahve", "öğütücüsü", "çaycı",
    "köpek", "kedi", "kumu", "tasması", "oyuncağı", "bebek", "bezi", "emzik",
    "biberon", "puset", "arabası", "oto", "koltuğu", "gıda", "pirinç", "bulgur",
    "mercimek", "nohut", "fasulye", "un", "makarna", "salça", "ketçap", "zeytin",
    "zeytinyağı", "ayçiçek", "tereyağı", "yoğurt", "ayran", "kefir", "yumurta",
    "dondurulmuş", "içecek", "meyve", "suyu", "gazlı", "maden", "çiğköfte",
    "kuruyemiş", "fıstık", "fındık", "badem", "ceviz", "kuru", "üzüm", "kayısı",
)
_BACK_VOWELS = set("aıou")
_ASCII_SUFFIXES = {
    "i", "u", "si", "su", "yi", "yu", "in", "un", "nin", "nun", "ler", "lar",
    "leri", "lari", "li", "lu", "lik", "luk", "de", "da", "te", "ta",
}


def _fold_ascii(word: str) -> str:
    return word.translate(str.maketrans("şğıöüçâîû", "sgioucaiu"))


_TR_ROOT_MAP: dict[str, str] = {}
for _r in _TR_ROOTS:
    _f = _fold_ascii(_r)
    if _f != _r:
        _TR_ROOT_MAP.setdefault(_f, _r)


def _last_vowel(word: str) -> str:
    for ch in reversed(word):
        if ch in "aeıioöuü":
            return ch
    return "e"


def _restore_suffix(stem_tr: str, suffix: str) -> str:
    """ASCII ekin ünlülerini kökün son ünlüsüne göre Türkçeleştir:
    "çanta"+"si" → "sı", "kılıf"+"i" → "ı", "süt"+"u" → "ü"."""
    out = []
    last = _last_vowel(stem_tr)
    for ch in suffix:
        if ch == "i":
            ch = "ı" if last in _BACK_VOWELS else "i"
            last = ch
        elif ch == "u":
            ch = "u" if last in "ou" else ("ü" if last in "öü" else ch)
            last = ch
        elif ch in "aeo":
            last = ch
        out.append(ch)
    return "".join(out)


def restore_turkish_chars(query: str) -> str:
    """Tamamı ASCII yazılmış bilinen kelimeleri Türkçe biçimine çevirir;
    tanımadığı kelimeye dokunmaz. "telefon kilifi" → "telefon kılıfı",
    "laptop cantasi" → "laptop çantası"."""
    if not query:
        return query
    words = query.split()
    out = []
    changed = False
    for w in words:
        lw = w.lower()
        if not lw.isascii() or not lw.isalpha() or len(lw) < 2:
            out.append(w)
            continue
        repl = _TR_ROOT_MAP.get(lw)
        if repl is None:
            # kök + kısa ek (kilif+i, canta+si, kulaklik+lar)
            for cut in range(min(4, len(lw) - 2), 0, -1):
                stem, suf = lw[:-cut], lw[-cut:]
                # Yalnız gerçek Türkçe ekler: "disney" → "dis"+"ney" gibi
                # yabancı kelimeler "dişney" olmasın.
                if stem in _TR_ROOT_MAP and suf in _ASCII_SUFFIXES:
                    repl = _TR_ROOT_MAP[stem] + _restore_suffix(_TR_ROOT_MAP[stem], suf)
                    break
        if repl and repl != lw:
            out.append(repl)
            changed = True
        else:
            out.append(w)
    return " ".join(out) if changed else query


def _transposition_match(word: str, vocab: set[str]) -> str | None:
    """Komşu iki harfin yer değiştirmesi ("ipohne" → "iphone"): fuzz.ratio bu
    hatayı 2 düzenleme sayıp eşiğin altında bırakıyordu."""
    for i in range(len(word) - 1):
        if word[i] == word[i + 1]:
            continue
        cand = word[:i] + word[i + 1] + word[i] + word[i + 2:]
        if cand in vocab:
            return cand
    return None


_GLUED_UNIT_RE = re.compile(
    r"(?<![a-z0-9])(\d+(?:[.,]\d+)?)(gb|tb|mb|ml|lt|kg|gr|cm|mm|mah|inch|inc)(?![a-zçğıöşü])",
    re.IGNORECASE,
)


def split_glued_units(query: str) -> str:
    """"128gb" → "128 gb", "1lt" → "1 lt": başlıklar çoğunlukla ayrık yazıyor
    ("128 GB"); bitişik sorgu kelime eşleşmesinde 33 ham sonucun 32'sini
    eliyordu. "5g" (ağ), "ps5", "rtx4060" gibi model/teknoloji ifadelerine
    dokunmaz (tek harfli "g" birimi listede yok)."""
    return _GLUED_UNIT_RE.sub(lambda m: f"{m.group(1)} {m.group(2)}", query or "")


def correct_query(query: str) -> str:
    """Sorgudaki kelimeleri bilinen kelime dağarcığına göre yazım-hatası
    toleranslı biçimde düzeltir. Zaten bilinen ya da kısa kelimelere
    dokunmaz; sadece iyi bir eşleşme bulunursa değiştirir."""
    if not query or not query.strip():
        return query
    if not _RAPIDFUZZ_AVAILABLE:
        return split_glued_units(restore_turkish_chars(query))

    static_vocab = _static_vocabulary()
    learned_vocab = set(_learned_vocabulary().keys())
    full_vocab = static_vocab | learned_vocab | _KNOWN_CORRECT_WORDS
    if not full_vocab:
        return split_glued_units(restore_turkish_chars(query))

    vocab_list = list(full_vocab)
    words = query.split()
    changed = False
    corrected_words = []

    for raw_word in words:
        word_norm = _normalize_tr(raw_word.strip(".,!?;:()[]\"'"))
        # 5 harften kısa kelimelerde tek harf eklemek bile eşiği geçiyor
        # ("kol"→"kola" %85.7, "kask"→"kasik"): "ps5 kol" kola, "kask"
        # kaşık arıyordu. Gerçek yazım hataları (samsng, iphne, telfon)
        # 5+ harfli. Rakamlı model kodlarına (s24, a55, rtx4060) da dokunma.
        if (
            len(word_norm) < _MIN_CORRECTABLE_LEN
            or any(ch.isdigit() for ch in word_norm)
            or word_norm in _STOPWORDS
        ):
            corrected_words.append(raw_word)
            continue
        if word_norm in full_vocab:
            # zaten bilinen kelime, dokunma
            corrected_words.append(raw_word)
            continue
        # Bilinen kök + iyelik/çoğul eki ("saati", "kremi", "deterjani",
        # "ayakkabisi", "kulakliklar") doğru yazılmıştır; bulanık eşleşme
        # eki silip "kol saat", "güneş krem" yapıyordu.
        if any(
            word_norm.endswith(suf) and word_norm[: -len(suf)] in full_vocab
            for suf in ("si", "su", "i", "u", "leri", "lari", "ler", "lar", "sini", "sunu")
            if len(word_norm) - len(suf) >= 3
        ):
            corrected_words.append(raw_word)
            continue
        swapped = _transposition_match(word_norm, full_vocab)
        if swapped:
            corrected_words.append(swapped)
            changed = True
            continue
        match = process.extractOne(
            word_norm, vocab_list, scorer=fuzz.ratio, score_cutoff=_FUZZY_SCORE_CUTOFF
        )
        if match:
            corrected_words.append(match[0])
            changed = True
        else:
            corrected_words.append(raw_word)

    result = " ".join(corrected_words) if changed else query
    return split_glued_units(restore_turkish_chars(result))


def learn_from_products(products: list[dict], category: str) -> int:
    """Gerçek ürün başlıklarından kelime dağarcığını büyüt. Tek bir toplu
    (batch) istekle app/vocabulary_store.py üzerinden ayrı tabloya yazılır.
    Döner: gönderilen benzersiz kelime sayısı.
    """
    if not products or not category or category == "GENEL":
        return 0

    word_counts = Counter()
    for p in products:
        title = p.get("title", "") if isinstance(p, dict) else ""
        if not title:
            continue
        for raw in re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ0-9]+", title.lower()):
            w = _normalize_tr(raw)
            if len(w) >= _MIN_WORD_LEN and w not in _STOPWORDS and not w.isdigit():
                word_counts[w] += 1

    if not word_counts:
        return 0

    try:
        from app.vocabulary_store import increment_words
        return increment_words(dict(word_counts), category)
    except Exception:
        return 0


async def refresh_learned_vocabulary(sample_size: int = 200) -> dict:
    """Günlük cron: Supabase product_cache'teki en son taranan gerçek
    sonuçlardan kelime dağarcığını büyütür (elle terim eklemeye alternatif,
    envanterle birlikte kendiliğinden ölçeklenir)."""
    from app.cache import SUPABASE_URL, CACHE_TABLE, _enabled, _headers
    import requests

    if not _enabled():
        return {"learned_words": 0, "rows_scanned": 0, "reason": "supabase_disabled"}

    try:
        url = (
            f"{SUPABASE_URL}/rest/v1/{CACHE_TABLE}"
            f"?select=products,category"
            f"&order=created_at.desc"
            f"&limit={sample_size}"
        )
        resp = requests.get(url, headers=_headers(), timeout=8)
        rows = resp.json() if resp.ok else []
    except Exception as exc:
        return {"learned_words": 0, "rows_scanned": 0, "error": str(exc)}

    total_updated = 0
    for row in rows:
        products = row.get("products") or []
        category = row.get("category") or "GENEL"
        total_updated += learn_from_products(products, category)

    return {"learned_words": total_updated, "rows_scanned": len(rows)}
