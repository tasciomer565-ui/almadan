import urllib.parse
import re
import json
import logging
import requests
def BeautifulSoup(markup, features="html.parser", **kwargs):
    from bs4 import BeautifulSoup as _BS
    return _BS(markup, features, **kwargs)

from app.parser import parse_product_url, detect_source, USER_AGENT
from app.storage import load_db, save_db
from app.text_utils import normalize_turkish

YAHOO_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0"

_STD_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
    "Accept-Language": "tr-TR,tr;q=0.9",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
}


_PRICE_RE = re.compile(r"(\d{1,3}(?:[.\s]\d{3})*(?:,\d{2})?)\s*(?:TL|₺)")

# "100TL üzeri alışverişe özel", "150 TL üzeri kargo bedava" gibi kargo/kampanya
# esik metinleri de _PRICE_RE ile eslesiyor -- gercek urun fiyati sanilip yanlis
# fiyat gosterilmesine yol aciyordu (orn. Rossmann'da gercek fiyat 329 TL iken
# sayfadaki "100TL uzeri..." rozeti urun fiyati sanilip 100 TL gosterilmisti).
_PRICE_THRESHOLD_CONTEXT_RE = re.compile(
    r"üzeri|üzerinde|ve üzeri|kargo\s*bedava|ücretsiz\s*kargo|indirim\s*kod",
    re.IGNORECASE,
)


def _heuristic_price_card_scan(soup: "BeautifulSoup", source: str, base_url: str) -> list[dict]:
    """JSON-LD bulunamadığında son çare: fiyat deseni (₺/TL) içeren ve içinde
    bir link barındıran en küçük tekrarlayan konteynerleri ürün kartı olarak
    dener. JS-render edilen modern SPA'larda (Vue/React) JSON-LD hiç olmayabilir
    ama render sonrası HTML'de fiyatlar düz metin olarak bulunur."""
    results = []
    seen_urls = set()
    price_nodes = [
        el for el in soup.find_all(string=_PRICE_RE)
        if el.strip()
    ]
    for text_node in price_nodes[:40]:
        price_match = _PRICE_RE.search(text_node)
        if not price_match:
            continue
        if _PRICE_THRESHOLD_CONTEXT_RE.search(text_node):
            continue
        try:
            price = float(price_match.group(1).replace(".", "").replace(" ", "").replace(",", "."))
        except Exception:
            continue
        if price <= 0:
            continue
        # En yakın atadan (üst) bir <a href> ve makul uzunlukta bir başlık bul
        container = text_node.parent
        link_el = None
        title = ""
        for _ in range(6):
            if container is None:
                break
            if link_el is None:
                link_el = container.find("a", href=True)
            img_el = container.find("img")
            candidate_title = (
                (img_el.get("alt", "").strip() if img_el else "")
                or (link_el.get("title", "").strip() if link_el else "")
            )
            if candidate_title and len(candidate_title) > len(title):
                title = candidate_title
            container = container.parent
        if not link_el or not title or len(title) < 3:
            continue
        href = link_el.get("href", "")
        if not href:
            continue
        prod_url = href if href.startswith("http") else urllib.parse.urljoin(base_url, href)
        if prod_url in seen_urls:
            continue
        seen_urls.add(prod_url)
        img_el = link_el.find("img") or (link_el.parent.find("img") if link_el.parent else None)
        img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
        results.append({
            "title": title, "price": price, "original_price": None,
            "image_url": img, "source": source, "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            "verified": False,  # sezgisel (heuristik) fiyat tahmini -- JSON-LD yok
        })
        if len(results) >= 10:
            break

    if results:
        return results

    # İkinci geçiş: bazı sitelerde fiyat tek bir metin düğümünde değil,
    # birden fazla küçük etikete bölünmüş oluyor (ör. <span>18</span>
    # <span>,90</span><span>TL</span>). Bu durumda küçük konteynerlerin
    # birleşik metnini (join ile) tarıyoruz.
    for el in soup.find_all(["div", "li", "article", "a", "span", "p"]):
        if len(el.find_all()) > 15:
            continue  # çok büyük konteyner, ürün kartı değil
        text = el.get_text(" ", strip=True)
        price_match = _PRICE_RE.search(text)
        if not price_match:
            continue
        if _PRICE_THRESHOLD_CONTEXT_RE.search(text):
            continue
        try:
            price = float(price_match.group(1).replace(".", "").replace(" ", "").replace(",", "."))
        except Exception:
            continue
        if price <= 0:
            continue
        link_el = el if el.name == "a" and el.get("href") else el.find("a", href=True)
        title = ""
        if not link_el:
            # Link fiyat elemanının altında değilse üst atalarda ara
            container = el.parent
            for _ in range(6):
                if container is None:
                    break
                if link_el is None:
                    link_el = container.find("a", href=True)
                img_el = container.find("img")
                candidate_title = (img_el.get("alt", "").strip() if img_el else "") or (
                    link_el.get("title", "").strip() if link_el else ""
                )
                if candidate_title and len(candidate_title) > len(title):
                    title = candidate_title
                if link_el and title:
                    break
                container = container.parent
        if not link_el:
            continue
        if not title:
            img_el = el.find("img")
            title = (img_el.get("alt", "").strip() if img_el else "") or link_el.get("title", "").strip()
        if not title or len(title) < 3:
            continue
        href = link_el.get("href", "")
        prod_url = href if href.startswith("http") else urllib.parse.urljoin(base_url, href)
        if prod_url in seen_urls:
            continue
        seen_urls.add(prod_url)
        img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
        results.append({
            "title": title, "price": price, "original_price": None,
            "image_url": img, "source": source, "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            "verified": False,  # sezgisel (heuristik) fiyat tahmini -- JSON-LD yok
        })
        if len(results) >= 10:
            break
    return results


def _jsonld_products(soup: "BeautifulSoup", source: str, page_url: str = "") -> list[dict]:
    """Sayfadaki JSON-LD'den ürünleri çıkarır: ItemList, @graph ve tekil/çoklu
    Product blokları. Fiyat merkezi ayrıştırıcıdan geçer ("1.299,90" eskiden
    float() ile okunamayıp ürün atlanıyordu)."""
    from app.price_utils import parse_price_strict

    def _iter_nodes(data):
        if isinstance(data, list):
            for d in data:
                yield from _iter_nodes(d)
            return
        if not isinstance(data, dict):
            return
        if "@graph" in data:
            yield from _iter_nodes(data["@graph"])
        t = data.get("@type")
        types = t if isinstance(t, list) else [t]
        if "ItemList" in types:
            for el in data.get("itemListElement", []) or []:
                node = el.get("item", el) if isinstance(el, dict) else None
                if isinstance(node, dict):
                    yield node
        elif "Product" in types:
            yield data

    out: list[dict] = []
    seen: set[str] = set()
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            # strict=False: bazi magazalar (orn. madamecoco) JSON-LD icine
            # kacissiz kontrol karakteri (ham newline/tab) gomuyor.
            data = json.loads(script.string or script.get_text() or "{}", strict=False)
        except Exception:
            continue
        for prod in _iter_nodes(data):
            name = " ".join(str(prod.get("name") or "").split())
            if not name:
                continue
            offers = prod.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            if not isinstance(offers, dict):
                continue
            raw_price = offers.get("price", offers.get("lowPrice"))
            price = parse_price_strict(raw_price)
            if not price:
                continue
            prod_url = prod.get("url") or offers.get("url") or ""
            if prod_url and prod_url.startswith("/") and page_url:
                prod_url = urllib.parse.urljoin(page_url, prod_url)
            if not prod_url or prod_url in seen:
                continue
            seen.add(prod_url)
            img = prod.get("image", "")
            if isinstance(img, list):
                img = img[0] if img else ""
            if isinstance(img, dict):
                img = img.get("url", "")
            avail = str(offers.get("availability") or "").lower()
            out.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": source, "url": prod_url,
                "labels": ["Önerilen"],
                "extra_info": {"out_of_stock": "outofstock" in avail or "soldout" in avail},
                "verified": True,  # JSON-LD -- mağazanın kendi yapılandırılmış verisi
            })
            if len(out) >= 12:
                return out
    return out


def _scrape_jsonld_itemlist(url: str, source: str, render_js: bool = False, timeout: int = 10) -> list[dict]:
    """JSON-LD ItemList olan sayfalardan ürün çeker. ScrapingBee varsa proxy kullanır.
    JSON-LD bulunamazsa (modern JS-SPA'larda sık) fiyat-deseni sezgisel taramasına düşer."""
    from app.scraping_proxy import proxy_get, proxy_enabled
    html = None
    if proxy_enabled():
        html = proxy_get(url, render_js=render_js, timeout=timeout + 5)
    if not html:
        try:
            r = requests.get(url, headers=_STD_HEADERS, timeout=timeout)
            html = r.text if r.ok else None
        except Exception:
            return []
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    results = _jsonld_products(soup, source, url)
    if not results:
        try:
            results = _heuristic_price_card_scan(soup, source, url)
        except Exception:
            results = []
    return results

def _scrape_jsonld_helper(query: str, source: str, url_pattern: str, render_js: bool = False, timeout: int = 10) -> list[dict]:
    """Helper to reduce repetitive JSON-LD itemlist scraper calls."""
    url = url_pattern.format(urllib.parse.quote_plus(query))
    return _scrape_jsonld_itemlist(url, source, render_js=render_js, timeout=timeout)


def clean_product_title(title: str) -> str:
    # Remove suffix patterns
    text = title.split(" - ")[0].split(" | ")[0]
    # Remove non-alphanumeric except spaces, dots, percent and hyphens
    text = re.sub(r"[^\w\s\.\-]", " ", text)
    return " ".join(text.split())

def extract_yahoo_url(href: str) -> str | None:
    if not href:
        return None
    try:
        if "/RU=" in href:
            parts = href.split("/RU=", 1)[1].split("/", 1)
            if parts:
                return urllib.parse.unquote(parts[0])
    except Exception:
        pass
    return href

def is_valid_product_url(url: str, store: str) -> bool:
    if not url:
        return False
    try:
        parsed = urllib.parse.urlparse(url)
        path = parsed.path.strip("/")
        
        # Homepage or empty path
        if not path:
            return False
            
        # Search page or generic list page
        if path in ("s", "search", "ara", "kategori", "c"):
            return False
            
        # Specific stores check to avoid category/brand list/homepage pages
        if store == "trendyol":
            return "-p-" in url or "/p-" in url
        elif store == "hepsiburada":
            return "-p-" in url or "-pm-" in url or "/p-" in url or "/pm-" in url
        elif store == "n11":
            return "-p-" in url or "/urun/" in url or path.startswith("urun")
        elif store == "amazon":
            return "/dp/" in url or "/gp/product/" in url or "/gp/" in url
        elif store == "supplementler":
            return "/urun/" in url
        elif store == "proteinocean":
            return "/urun/" in url or "/products/" in url
        elif store == "gratis" or store == "rossmann":
            return "/p/" in url or "/urun/" in url or "-p-" in url
        elif store == "vatanbilgisayar" or store == "itopya":
            return "/urun/" in url or "-p-" in url or ".html" in url
        elif store in {"karaca", "lcwaikiki", "defacto", "mediamarkt", "teknosa", "zara", "migros", "boyner", "koton", "mavi", "bim", "a101", "sok", "file", "metro", "carrefoursa"}:
            return "/p/" in url or "-p-" in url or "/p-" in url or "/urun/" in url or "/product/" in url or ".html" in url or "/dp/" in url or "/gida/" in url or "/urunler/" in url
    except Exception:
        pass
    return True

def _query_yahoo(query: str, exclude_source: str) -> dict[str, str]:
    url = f"https://search.yahoo.com/search?q={urllib.parse.quote_plus(query)}"
    headers = {
        "User-Agent": YAHOO_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    }
    
    links = {}
    try:
        response = requests.get(url, headers=headers, timeout=12)
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, "html.parser")
            results = soup.select(".algo-srch") or soup.select(".compTitle") or soup.select("h3.title a")
            
            for result in results:
                link_el = result.find("a") if hasattr(result, "find") else result
                if not link_el:
                    continue
                href = link_el.get("href")
                actual_url = extract_yahoo_url(href)
                if not actual_url:
                    continue
                    
                store = detect_source(actual_url)
                if store != "manual" and store != exclude_source and store not in links:
                    if is_valid_product_url(actual_url, store):
                        links[store] = actual_url
    except Exception:
        pass
    return links

def get_target_stores(exclude_source: str) -> list[str]:
    store_to_category = {
        "supplementler": "supplement",
        "proteinocean": "supplement",
        "vatanbilgisayar": "electronics",
        "itopya": "electronics",
        "mediamarkt": "electronics",
        "teknosa": "electronics",
        "gratis": "personal_care",
        "rossmann": "personal_care",
        "lcwaikiki": "fashion",
        "defacto": "fashion",
        "zara": "fashion",
        "boyner": "fashion",
        "koton": "fashion",
        "mavi": "fashion",
        "karaca": "home",
        "migros": "grocery",
        "bim": "grocery",
        "a101": "grocery",
        "sok": "grocery",
        "file": "grocery",
        "metro": "grocery",
        "carrefoursa": "grocery",
        "trendyol": "general",
        "hepsiburada": "general",
        "amazon": "general",
        "n11": "general"
    }
    
    source_cat = store_to_category.get(exclude_source, "general")
    
    general_stores = ["trendyol", "hepsiburada", "amazon", "n11"]
    targets = []
    
    if source_cat == "general":
        targets.extend(list(store_to_category.keys()))
    elif source_cat == "supplement":
        targets.extend(["supplementler", "proteinocean"])
        targets.extend(general_stores)
    elif source_cat == "electronics":
        targets.extend(["vatanbilgisayar", "itopya", "mediamarkt", "teknosa"])
        targets.extend(general_stores)
    elif source_cat == "personal_care":
        targets.extend(["gratis", "rossmann"])
        targets.extend(general_stores)
    elif source_cat == "fashion":
        targets.extend(["lcwaikiki", "defacto", "zara", "boyner", "koton", "mavi"])
        targets.extend(general_stores)
    elif source_cat == "home":
        targets.extend(["karaca"])
        targets.extend(general_stores)
    elif source_cat == "grocery":
        targets.extend(["migros"])
        targets.extend(general_stores)
    
    unique_targets = []
    for t in targets:
        if t != exclude_source and t not in unique_targets:
            unique_targets.append(t)
            
    return unique_targets

def format_yahoo_query(query: str) -> str:
    # 1. Suffix cleaning and normalization to make it easier for search engines
    word_replacements = {
        "telefonu": "telefon",
        "kulaklığı": "kulaklık",
        "kulakligi": "kulaklık",
        "yağı": "yağ",
        "yagi": "yağ",
        "tozu": "toz",
        "makinesi": "makine",
        "makinası": "makine",
        "televizyonu": "televizyon",
        "deterjanı": "deterjan",
        "şampuanı": "şampuan",
        "sampuanı": "şampuan",
        "bilgisayarı": "bilgisayar",
        "saati": "saat",
    }
    
    words = query.split()
    formatted_words = []
    for w in words:
        clean_w = w.strip('"\'')
        lower_clean = clean_w.lower()
        if lower_clean in word_replacements:
            clean_w = word_replacements[lower_clean]
            
        # If the word 'matrix' (case-insensitive) is in the query, wrap it in double quotes to prevent Yahoo 500 errors.
        if clean_w.lower().startswith("matri"):
            formatted_words.append(f'"{clean_w}"')
        else:
            formatted_words.append(clean_w)
    return " ".join(formatted_words)

def find_comparison_links(title: str, exclude_source: str) -> dict[str, str]:
    clean_title = clean_product_title(title)
    formatted_title = format_yahoo_query(clean_title)
    
    # 1. Try search with quoted title for high accuracy product matching (no site query to avoid blocks)
    query_quoted = f'"{formatted_title}"'
    links = _query_yahoo(query_quoted, exclude_source)
    
    # 2. If no valid links found, fall back to unquoted title search
    if not links:
        links = _query_yahoo(formatted_title, exclude_source)
        
    return links

def titles_match(original_title: str, candidate_title: str) -> bool:
    if not original_title or not candidate_title:
        return False
    def get_words(t: str) -> set[str]:
        t_clean = re.sub(r"[^\w\s]", " ", t.lower())
        return {w for w in t_clean.split() if len(w) > 1}
        
    orig_words = get_words(original_title)
    cand_words = get_words(candidate_title)
    
    if not orig_words:
        return True
        
    overlap = orig_words.intersection(cand_words)
    ratio = len(overlap) / len(orig_words)
    return ratio >= 0.50

def _product_tokens(title: str) -> set[str]:
    # "128GB" ile "128 GB" ayni token'lara dussun diye sayi/harf sinirinda bol.
    t = normalize_turkish(title or "")
    t = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", t)
    return {w for w in re.findall(r"\w+", t) if len(w) > 1 or w.isdigit()}


_MEASURE_UNITS = {
    "gb", "tb", "mb", "l", "lt", "litre", "ml", "cl", "gr", "g", "gram", "kg", "mg",
    "w", "watt", "mah", "cm", "mm", "m", "inc", "inch", "hz", "v", "adet", "li", "lu",
}


def _model_codes(title: str) -> set[str]:
    """Rakam iceren butun token'lar (a55, ko1501, xb13, 15) -- olcu/kapasite
    degerleri (128gb, "128 gb", "1.7 l", "2300 gr") haric."""
    tokens = re.findall(r"\w+", normalize_turkish(title or ""))
    codes: set[str] = set()
    for i, tok in enumerate(tokens):
        if not any(ch.isdigit() for ch in tok):
            continue
        unit_suffix = re.fullmatch(r"\d+([a-z]+)", tok)
        if unit_suffix and unit_suffix.group(1) in _MEASURE_UNITS:
            continue
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if tok.isdigit() and nxt in _MEASURE_UNITS:
            continue
        codes.add(tok)
    return codes


def same_product(title_a: str, title_b: str, ignore_words: set[str] | None = None) -> bool:
    """Iki ilan AYNI urun mu (tekrar eleme icin).

    titles_match "aday, kaynagin kelimelerinin yarisini iceriyor mu" diye
    bakar -- urun dogrulamada (compare_prices) dogru, ama tekrar elemede
    markali aramalarda her baslik marka + urun turunu paylastigi icin farkli
    modelleri birlestiriyordu ("JBL Go 3" = "JBL Flip 6", "Tefal Kettle
    KO1501" = "KI2008"), kullaniciya sadece en ucuzu gosteriliyordu.

    - Arama kelimeleri (ignore_words: marka/urun turu) benzerlige sayilmaz.
    - Benzerlik simetrik: ortak / kisa baslik >= 0.6.
    - Iki tarafta da model kodu (rakam iceren token, olcu/kapasite haric:
      a55, ko1501, xb13) varsa en az biri ortak olmali.
    - Arama kelimeleri cikinca bir taraf bos kaliyorsa ayirt edici bilgi yok
      -- birlestirme (fazladan bir urun gostermek, farkli urunu gizlemekten
      daha az zararli).
    """
    ignore = {normalize_turkish(w) for w in (ignore_words or set())}
    a = _product_tokens(title_a) - ignore
    b = _product_tokens(title_b) - ignore
    if not a or not b:
        return False
    a_codes = _model_codes(title_a) - ignore
    b_codes = _model_codes(title_b) - ignore
    if a_codes and b_codes and not (a_codes & b_codes):
        return False
    return len(a & b) / min(len(a), len(b)) >= 0.6


def compare_prices(title: str, exclude_source: str) -> list[dict]:
    links = find_comparison_links(title, exclude_source)
    
    results = []
    for store, url in links.items():
        try:
            parsed = parse_product_url(url)
            if parsed.price and parsed.title:
                # Verify that the parsed product title matches the original query title
                if titles_match(title, parsed.title):
                    results.append({
                        "store": store,
                        "title": parsed.title,
                        "price": parsed.price,
                        "url": parsed.canonical_url,
                        "image_url": parsed.image_url
                    })
        except Exception:
            pass
            
    # Sort cheapest first
    results.sort(key=lambda x: x["price"])
    return results

def update_product_comparison(product_id: str) -> None:
    db = load_db()
    product = next((p for p in db["products"] if p["id"] == product_id), None)
    if not product:
        return
        
    comparison = compare_prices(product["title"], product["source"])
    product["price_comparison"] = comparison
    save_db(db)

def _fetch_yahoo_urls(query: str) -> list[str]:
    url = f"https://search.yahoo.com/search?q={urllib.parse.quote_plus(query)}"
    headers = {
        "User-Agent": YAHOO_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    }
    found_urls = []
    try:
        response = requests.get(url, headers=headers, timeout=12)
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, "html.parser")
            results = soup.select(".algo-srch") or soup.select(".compTitle") or soup.select("h3.title a")
            for result in results:
                link_el = result.find("a") if hasattr(result, "find") else result
                if not link_el:
                    continue
                href = link_el.get("href")
                actual_url = extract_yahoo_url(href)
                if not actual_url:
                    continue
                store = detect_source(actual_url)
                if store != "manual" and is_valid_product_url(actual_url, store):
                    if actual_url not in found_urls:
                        found_urls.append(actual_url)
    except Exception:
        pass
    return found_urls

def detect_query_category(query: str) -> str:
    query_lower = query.lower()
    grocery_keywords = {"yağ", "yag", "seker", "şeker", "un", "bakliyat", "makarna", "pirinc", "pirinç", "mercimek", "salca", "salça", "cay", "çay", "kahve", "sut", "süt", "peynir", "zeytin", "yumurta", "deterjan", "sampuan", "şampuan", "sabun", "market", "gida", "gıda", "zeytinyağı", "ayçiçek", "sivi", "sıvı"}
    electronics_keywords = {"tv", "televizyon", "telefon", "kulaklik", "kulaklık", "laptop", "bilgisayar", "ekran", "kart", "gpu", "cpu", "islemci", "işlemci", "anakart", "ram", "ssd", "klavye", "mouse", "fare", "tablet", "kamera", "fotograf", "fotoğraf", "kulaklık"}
    fashion_keywords = {"elbise", "pantolon", "gomlek", "gömlek", "tshirt", "tişört", "ceket", "mont", "kaban", "hırka", "hirka", "kazak", "yelek", "ayakkabi", "ayakkabı", "bot", "cizme", "çizme", "terlik", "corap", "çorap", "pantolon", "etek", "sort", "şort", "takim", "takım"}
    supplement_keywords = {"whey", "protein", "creatine", "kreatin", "gainer", "bcaa", "arginine", "arjinin", "supplement", "takviye", "karbonhidrat", "glutamine", "glutamin"}
    
    words = set(re.findall(r"\w+", query_lower))
    if words.intersection(grocery_keywords):
        return "grocery"
    if words.intersection(electronics_keywords):
        return "electronics"
    if words.intersection(fashion_keywords):
        return "fashion"
    if words.intersection(supplement_keywords):
        return "supplement"
    return "general"



# "2. el" / "2.el" / "ikinci el" gibi varyantlar dahil; kelime sınırına
# dikkat ("outlet" bir mağaza adında geçebilir ama başlıkta geçiyorsa
# genelde teşhir/outlet ürünüdür, kabul edilebilir sinyal).
_REFURB_PATTERNS = (
    "yenilenmis", "refurbished", "refurbish", "teshir", "outlet",
    "2. el", "2.el", "ikinci el", "2 el", "yenilio", "a kalite", "b kalite",
    "c kalite", "a+ kalite", "kozmetik kusurlu", "kutusu hasarli",
    "kutu hasarli", "renewed", "yenilendi",
)


_OFFICIAL_WARRANTY_RE = re.compile(
    r"(?:apple|samsung|xiaomi|huawei|sony|lg|türkiye|turkiye|tr)\s+garantil|"
    r"resmi\s+(?:distrib[üu]t[öo]r|türkiye|turkiye)?\s*garantil|"
    r"resmi\s+distrib[üu]t[öo]r|distrib[üu]t[öo]r\s+garantil|yetkili\s+(?:satıcı|satici|bayi)"
)
_IMPORTER_WARRANTY_RE = re.compile(r"ithalat[çc][ıi]\s+garantil|ithalat[çc][ıi]\s+firma\s+garantil")


def extract_warranty_type(title: str) -> str | None:
    """Başlıktaki garanti ifadesi: "official" (Türkiye/resmi distribütör
    garantili, yetkili satıcı), "importer" (ithalatçı garantili) ya da None.
    Yalnız mağazanın başlıkta yazdığına dayanır; satıcı doğrulaması değildir."""
    t = _lower_variants(title or "")
    if _IMPORTER_WARRANTY_RE.search(t):
        return "importer"
    if _OFFICIAL_WARRANTY_RE.search(t):
        return "official"
    return None


_COLOR_WORDS = {
    "siyah": "Siyah", "black": "Siyah", "beyaz": "Beyaz", "white": "Beyaz",
    "mavi": "Mavi", "blue": "Mavi", "lacivert": "Lacivert", "navy": "Lacivert",
    "kırmızı": "Kırmızı", "kirmizi": "Kırmızı", "red": "Kırmızı", "bordo": "Bordo",
    "yeşil": "Yeşil", "yesil": "Yeşil", "green": "Yeşil", "haki": "Haki",
    "sarı": "Sarı", "sari": "Sarı", "yellow": "Sarı", "turuncu": "Turuncu", "orange": "Turuncu",
    "pembe": "Pembe", "pink": "Pembe", "mor": "Mor", "purple": "Mor", "lila": "Lila",
    "gri": "Gri", "gray": "Gri", "grey": "Gri", "füme": "Füme", "fume": "Füme",
    "gümüş": "Gümüş", "gumus": "Gümüş", "silver": "Gümüş", "altın": "Altın", "gold": "Altın",
    "bej": "Bej", "krem": "Krem", "ekru": "Ekru", "kahverengi": "Kahverengi",
    "titanyum": "Titanyum", "lavanta": "Lavanta", "turkuaz": "Turkuaz",
}
_SIZE_RE = re.compile(r"(?<![a-z0-9])(xxs|xs|s|m|l|xl|xxl|xxxl|2xl|3xl|4xl)\s+beden\b|beden[:\s]+(xxs|xs|s|m|l|xl|xxl|xxxl|2xl|3xl|\d{2})\b|(?<![a-z0-9])(\d{2})\s+(?:numara|beden)\b")
_STORAGE_RE = re.compile(r"(?<![\d/.,])(\d{1,4})\s*(gb|tb)\b(?!\s*ram)")


def extract_variant_attrs(title: str) -> dict:
    """Başlıktan varyant özellikleri: renk, beden/numara, depolama.
    Örn. "Apple iPhone 15 128 GB Siyah" → {"color": "Siyah", "storage": "128 GB"}.
    Yalnız açıkça yazılanı döndürür; tahmin yok."""
    t = _lower_variants(title or "")
    out: dict = {}
    for w in re.findall(r"[a-zçğıöşü]+", t):
        if w in _COLOR_WORDS:
            out["color"] = _COLOR_WORDS[w]
            break
    m = _SIZE_RE.search(t)
    if m:
        out["size"] = (m.group(1) or m.group(2) or m.group(3) or "").upper()
    ms = [x for x in _STORAGE_RE.finditer(t) if not (x.group(2) == "gb" and int(x.group(1)) < 32)]
    if ms:
        best = max(ms, key=lambda x: int(x.group(1)) * (1024 if x.group(2) == "tb" else 1))
        out["storage"] = f"{best.group(1)} {best.group(2).upper()}"
    return out


def is_refurbished_title(title: str) -> bool:
    """Baslik yenilenmis/teshir/outlet/ikinci el urun sinyali iceriyor mu?

    Turkce karakter varyantlarina (yenilenmiş/YENILENMIS...) ve buyuk/kucuk
    harfe duyarsizdir.
    """
    if not title:
        return False
    norm = normalize_turkish(title)
    return any(pat in norm for pat in _REFURB_PATTERNS)


# Sayi token'i bir olcu birimiyle takip ediliyorsa model numarasi degildir
# ("128 GB", "12 Ay Garantili", "6.1 inç" vb.).
_MODEL_UNIT_WORDS = {
    "gb", "tb", "mb", "ml", "lt", "l", "kg", "gr", "g", "mg", "cm", "mm", "m",
    "w", "kw", "hz", "mah", "inc", "inch", "ay", "yil", "adet", "li", "lu",
    "lü", "kisi", "watt", "volt", "v", "amper", "mp", "hp", "fps", "gun",
    "parca", "cift", "renk", "beden", "numara", "no", "yas", "kat",
}


def extract_model_numbers(title: str) -> set[str]:
    """Basliktan bagimsiz model-numarasi adaylarini cikarir.

    Muhafazakar kurallar (yanlis pozitif eleme riskini dusuk tutmak icin):
    - Sadece 2 haneli sayi + opsiyonel tek harf token'lari ("15", "16e",
      "24"); tek haneliler ("3 lu paket") ve 3+ haneliler (128, 256 gibi
      kapasiteler) model sayilmaz.
    - Token'dan sonra bir olcu/birim kelimesi geliyorsa elenir
      ("12 Ay Garantili" -> 12 model degildir).
    """
    import re as _re
    if not title:
        return set()
    norm = normalize_turkish(title)
    tokens = _re.findall(r"\w+", norm)
    models: set[str] = set()
    for i, tok in enumerate(tokens):
        if not _re.fullmatch(r"\d{2}[a-z]?", tok):
            continue
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if nxt in _MODEL_UNIT_WORDS:
            continue
        models.add(tok)
        # "16e" hem kendisi hem cekirdek sayisiyla ("16") eslesebilsin
        if tok[-1].isalpha():
            models.add(tok[:-1])
    return models


def has_model_conflict(source_title: str, candidate_title: str) -> bool:
    """Aday baslikta kaynaktan FARKLI bir model numarasi var mi?

    Muhafazakar: sadece her iki baslikta da model numarasi adayi varken ve
    hicbiri ortusmuyorken True doner (orn. kaynak "iPhone 15 128 GB",
    aday "iPhone 16e" -> True). Suphede kalirsa urun tutulur (False).
    """
    src = extract_model_numbers(source_title)
    if not src:
        return False
    cand = extract_model_numbers(candidate_title)
    if not cand:
        return False
    return not (src & cand)


_STORAGE_UNIT_TO_GB = {"tb": 1024, "gb": 1, "mb": 1 / 1024}


def extract_storage_capacity(title: str) -> float | None:
    """Basliktan depolama kapasitesini (GB cinsinden) cikarir -- "128 GB",
    "1 TB", "256GB" gibi. Birden fazla farkli deger varsa (orn. hem RAM hem
    depolama yaziyorsa, "8 GB RAM 128 GB Depolama" gibi) muhafazakar davranip
    None doner -- yanlis pozitif eleme riskini almamak icin.
    """
    import re as _re
    if not title:
        return None
    norm = normalize_turkish(title)
    # "8/256GB", "12+512 GB": RAM/depolama kısa yazımı -> depolama ikinci değer.
    slash = _re.search(r"\b(\d{1,2})\s*[/+]\s*(\d{2,4})\s*(gb|tb)\b", norm)
    if slash and int(slash.group(1)) <= 24:
        return round(float(slash.group(2)) * _STORAGE_UNIT_TO_GB[slash.group(3)], 3)
    all_matches = _re.findall(r"(\d+(?:[.,]\d+)?)\s*(tb|gb|mb)\b", norm)
    # "8 GB RAM" açıkça RAM'dir; depolama değeri sayılmaz.
    matches = _re.findall(r"(\d+(?:[.,]\d+)?)\s*(tb|gb|mb)\b(?!\s*(?:ram|lpddr|ddr))", norm)
    if not matches:
        return None
    if len(matches) < len(all_matches) and len(matches) == 1:
        val = float(matches[0][0].replace(",", ".")) * _STORAGE_UNIT_TO_GB[matches[0][1]]
        return round(val, 3) if val >= 32 else None
    values = set()
    for num, unit in matches:
        try:
            val = float(num.replace(",", ".")) * _STORAGE_UNIT_TO_GB[unit]
        except ValueError:
            continue
        values.add(round(val, 3))
    if len(values) == 1:
        return values.pop()
    # "8 GB 256 GB", "12 GB RAM 512 GB": telefon/tablet/laptop başlıklarında
    # küçük değer(ler) RAM'dir. Eskiden belirsiz sayılıp None dönüyordu ve
    # aynı mağazanın 128 GB ile 256 GB modelleri tek ürün gibi birleşiyordu.
    big = [v for v in values if v >= 32]
    small = [v for v in values if v <= 24]
    if len(big) == 1 and len(big) + len(small) == len(values):
        return big[0]
    return None


_DIGITAL_EDITION_RE = re.compile(r"\b(digital|dijital|disksiz|diskless)\b")
_BUNDLE_RE = re.compile(
    r"(\+\s*\d?\.?\s*(kol|dualsense|controller|şarj|sarj|oyun|ps5|fc\s?\d|gta|kulaklık|kulaklik|lexar|ssd))"
    r"|\b(bundle|paketi|paket|set)\b|\b\d\.\s?(kol|dualsense)\b|çift kol|cift kol"
)


def has_edition_conflict(a: str, b: str) -> bool:
    """Dijital/CD'li sürüm ya da paket (konsol + kol/oyun) / tekil ürün farkı.

    Aynı mağazada "PS5 Slim 1 TB" (CD'li) ile "2. DualSense + Şarj İstasyonu +
    PS5 Slim Digital" paketi tek ürün sayılıp birleşiyordu; CD'li konsol
    listeden kayboluyordu."""
    la, lb = _tr_lower(a), _tr_lower(b)
    if bool(_DIGITAL_EDITION_RE.search(la)) != bool(_DIGITAL_EDITION_RE.search(lb)):
        return True
    if bool(_BUNDLE_RE.search(la)) != bool(_BUNDLE_RE.search(lb)):
        return True
    # Paket adedi (yoksa 1): "90 Yaprak 1 Paket" ile "90 Yaprak 12'li Paket"
    # aynı mağazada tek ürüne birleşip 12'li/24'lü paketler kayboluyordu.
    from app.brands import extract_pack_count
    if (extract_pack_count(a) or 1) != (extract_pack_count(b) or 1):
        return True
    return False


def has_capacity_conflict(source_title: str, candidate_title: str) -> bool:
    """Aday baslikta kaynaktan FARKLI bir depolama kapasitesi var mi?

    Muhafazakar: sadece ikisinden de TEK VE NET bir kapasite degeri
    cikarilabiliyorsa ve degerler farkliysa True doner (orn. kaynak
    "iPhone 15 128 GB", aday "iPhone 15 512 GB" -> True). Herhangi bir
    tarafta kapasite belirsizse/yoksa urun tutulur (False).
    """
    src = extract_storage_capacity(source_title)
    if src is None:
        return False
    cand = extract_storage_capacity(candidate_title)
    if cand is None:
        return False
    return src != cand


def extract_volume_weight_count(text: str) -> dict[str, float | None]:
    """Extracts volume (ml), weight (g), and count (pcs) from text."""
    import re as _re
    if not text:
        return {"volume": None, "weight": None, "count": None}
    text = text.lower()
    
    # 1. Volume: L / ml / cl
    volume = None
    vol_match = _re.search(r"(\d+(?:[.,]\d+)?)\s*(lt|l|ml|cl)\b", text)
    if vol_match:
        val = float(vol_match.group(1).replace(",", "."))
        unit = vol_match.group(2)
        if unit in ("l", "lt"):
            volume = val * 1000.0
        elif unit == "ml":
            volume = val
        elif unit == "cl":
            volume = val * 10.0

    # 2. Weight: kg / g / gr
    weight = None
    weight_match = _re.search(r"(\d+(?:[.,]\d+)?)\s*(kg|gr|g)\b", text)
    if weight_match:
        val = float(weight_match.group(1).replace(",", "."))
        unit = weight_match.group(2)
        if unit == "kg":
            weight = val * 1000.0
        elif unit in ("g", "gr"):
            weight = val

    # 3. Count / Pack: "3'lü", "3 adet", "3x", "x3", "tekli"
    count = None
    count_match = _re.search(r"\b(\d+)\s*'?\s*(?:l[iıuü]|adet|ad|x)\b|\b(?:x|\*)\s*(\d+)\b", text)
    if count_match:
        val_str = count_match.group(1) or count_match.group(2)
        if val_str:
            try:
                count = float(val_str)
            except ValueError:
                pass
    else:
        if _re.search(r"\b(?:tekli|tek)\b", text):
            count = 1.0
            
    return {"volume": volume, "weight": weight, "count": count}


def has_physical_conflict(title1: str, title2: str) -> bool:
    """Checks if there is a volume, weight, or count conflict between two titles."""
    p1 = extract_volume_weight_count(title1)
    p2 = extract_volume_weight_count(title2)
    
    if p1["volume"] is not None and p2["volume"] is not None:
        if abs(p1["volume"] - p2["volume"]) > 0.01:
            return True
            
    if p1["weight"] is not None and p2["weight"] is not None:
        if abs(p1["weight"] - p2["weight"]) > 0.01:
            return True
            
    if p1["count"] is not None and p2["count"] is not None:
        if abs(p1["count"] - p2["count"]) > 0.01:
            return True
            
    return False


def extract_ram_and_tv_size(text: str) -> dict[str, float | None]:
    """Extracts RAM (GB) and TV size (inches) from text."""
    import re as _re
    if not text:
        return {"ram": None, "tv_size": None}
    text = text.lower()
    
    ram = None
    ram_match = _re.search(r"\b(\d+)\s*gb\s*ram\b", text)
    if ram_match:
        ram = float(ram_match.group(1))
        
    tv_size = None
    tv_match = _re.search(r"\b(\d{2,3})\s*(?:inç|inc|inch|ekran|cm\b|\")", text)
    if tv_match:
        val = float(tv_match.group(1))
        if val > 80:
            if 100 <= val <= 115:
                tv_size = 43.0
            elif 120 <= val <= 130:
                tv_size = 50.0
            elif 135 <= val <= 145:
                tv_size = 55.0
            elif 155 <= val <= 170:
                tv_size = 65.0
            else:
                tv_size = round(val / 2.54, 0)
        else:
            tv_size = val
            
    return {"ram": ram, "tv_size": tv_size}


def has_tech_conflict(title1: str, title2: str) -> bool:
    """Checks if there is a RAM or TV screen size conflict."""
    p1 = extract_ram_and_tv_size(title1)
    p2 = extract_ram_and_tv_size(title2)
    
    if p1["ram"] is not None and p2["ram"] is not None:
        if p1["ram"] != p2["ram"]:
            return True
            
    if p1["tv_size"] is not None and p2["tv_size"] is not None:
        if abs(p1["tv_size"] - p2["tv_size"]) > 1.5:
            return True
            
    return False


_TR_SOFTENING = {"k": "ğ", "p": "b", "ç": "c", "t": "d"}


def _soften_tr(word: str) -> str | None:
    """Türkçe ünsüz yumuşaması kökü: kaşık→kaşığ, kitap→kitab, ağaç→ağac."""
    if len(word) >= 4 and word[-1] in _TR_SOFTENING:
        soft = _TR_SOFTENING[word[-1]]
        if soft == "ğ" and word.isascii():
            soft = "g"  # normalize edilmiş (ASCII) token: kasik→kasig(i)
        return word[:-1] + soft
    return None


# Giyim türleri (audit #3/#4/#5): "erkek jeans" aramasında bere/tişört/eşofman,
# "pembe elbise" aramasında çocuk elbisesi çıkmasın.
_GARMENT_TYPES: dict[str, tuple[str, ...]] = {
    "jean": ("jean", "jeans", "denim", "kot"),
    "pantolon": ("pantolon", "chino", "jogger"),
    "tisort": ("tişört", "tisort", "t-shirt", "tshirt", "polo yaka", "atlet"),
    "gomlek": ("gömlek", "gomlek", "bluz"),
    "elbise": ("elbise",),
    "etek": ("etek",),
    "ceket": ("ceket", "blazer"),
    "mont": ("mont", "kaban", "parka", "yağmurluk", "pardösü", "trençkot"),
    "kazak": ("kazak", "hırka", "hirka", "süveter", "triko"),
    "sweatshirt": ("sweatshirt", "hoodie", "kapüşonlu"),
    "esofman": ("eşofman", "esofman"),
    "sort": ("şort", "bermuda"),
    "bere": ("bere", "şapka", "sapka", "kasket"),
    "atki": ("atkı", "atki", "boyunluk", "eldiven"),
    "tayt": ("tayt",),
    "yelek": ("yelek",),
    "pijama": ("pijama", "gecelik"),
    "mayo": ("mayo", "bikini"),
    "corap": ("çorap", "corap"),
    "ic": ("külot", "boxer", "sütyen", "fanila"),
    "ayakkabi": ("ayakkabı", "ayakkabi", "sneaker", "spor ayakkabı", "bot", "çizme", "terlik", "sandalet", "babet", "loafer"),
    "canta": ("çanta", "canta", "sırt çantası", "cüzdan"),
}
# Ürün türünü taşıyan marka adları: "Mavi Jeans Tişört" bir jean değildir.
_BRAND_PHRASES_WITH_TYPE = (
    "mavi jeans", "pepe jeans", "ltb jeans", "loft jeans", "lee cooper",
    "jack & jones", "jack and jones", "calvin klein jeans", "tommy jeans",
    "guess jeans", "levi's", "levis", "u.s. polo assn", "us polo assn",
    "u.s. polo", "polo garage", "dockers",
)
_MATERIAL_GARMENTS = {"jean"}
_KID_TERMS_RE = re.compile(
    r"\b(çocuk|cocuk|bebek|kız|kiz|kids|kid|junior|baby|toddler|genç kız|erkek çocuk)\b"
    r"|\b\d{1,2}\s*-\s*\d{1,2}\s*(yaş|yas|ay)\b|\b\d{1,2}\s*(yaş|yas)\b"
)
_ADULT_TERMS_RE = re.compile(r"\b(kadın|kadin|bayan|erkek|yetişkin|yetiskin)\b")


def _garment_types(text: str) -> set[str]:
    t = " " + re.sub(r"\s+", " ", (text or "").lower()) + " "
    found = set()
    for key, words in _GARMENT_TYPES.items():
        for w in words:
            if re.search(r"(?<![a-zçğıöşü])" + re.escape(w) + r"(?:[a-zçğıöşü]{0,4})(?![a-zçğıöşü])", t):
                found.add(key)
                break
    return found


def _strip_type_brands(title: str) -> str:
    t = (title or "").lower()
    for b in _BRAND_PHRASES_WITH_TYPE:
        t = t.replace(b, " ")
    return t


def has_garment_conflict(query: str, title: str) -> bool:
    """Sorgudaki giyim türüyle başlıktaki giyim türü uyuşmuyorsa True."""
    q_types = _garment_types(query)
    if not q_types:
        return False
    t_types = _garment_types(_strip_type_brands(title))
    if not t_types:
        return False
    compat = set(q_types)
    if q_types <= _MATERIAL_GARMENTS:
        compat.add("pantolon")
    if not (t_types & compat):
        return True
    # "Jean ceket" bir ceket: sorguda olmayan asıl giysi türü varsa reddet.
    extra = (t_types - _MATERIAL_GARMENTS) - compat
    if extra and not ((q_types - _MATERIAL_GARMENTS) & t_types):
        return True
    return False


def has_age_group_conflict(query: str, title: str) -> bool:
    """Yetişkin giyim/ayakkabı aramasında çocuk/bebek ürünü (ve tersi)."""
    q = (query or "").lower()
    t = (title or "").lower()
    if not _garment_types(q):
        # Giyim dışı ama yetişkin cinsiyeti belirten aramalar ("erkek kol
        # saati", "kadın parfüm"): çocuk ürünü elenir.
        if _ADULT_TERMS_RE.search(q) and not _KID_TERMS_RE.search(q):
            return bool(re.search(r"\b(çocuk|cocuk|kids|junior|erkek çocuk|kız çocuk)\b", t))
        return False
    q_kid = bool(_KID_TERMS_RE.search(q))
    t_kid = bool(_KID_TERMS_RE.search(t))
    if not q_kid and t_kid:
        return True
    if q_kid and not t_kid and _ADULT_TERMS_RE.search(t):
        return True
    return False


# Bir eşyanın kendisi değil onu tutan/saklayan ürün: kaşık→kaşıklık,
# tuz→tuzluk, kalem→kalemlik, ekmek→ekmeklik (audit #7).
_HOLDER_SUFFIXES = ("lık", "lik", "luk", "lük", "lığı", "liği", "luğu", "lüğü")
_HOLDER_WORDS = (
    "organizer", "organizeri", "organizatör", "düzenleyici", "duzenleyici",
    "altlık", "altlığı", "altlik", "altligi",
    "standı", "standi", "askılık", "askilik", "sepeti", "rafı", "rafi",
)


_TR_HARDEN = {"d": "t", "b": "p", "c": "ç", "ğ": "k", "g": "k"}


def _tr_noun_stems(word: str) -> set[str]:
    """Sorgu kelimesinin olası yalın kökleri: "kağıdı" → {kağıdı, kağıd,
    kağıt}; "kalemi" → {kalemi, kalem}. Türkçe iyelik eki (-ı/-i/-u/-ü,
    -sı/-si…) ve ünsüz yumuşaması (t→d, k→ğ, p→b, ç→c) nedeniyle
    "tuvalet kağıdı" ile "Tuvalet Kağıtlığı" eşleşmiyordu."""
    stems = {word}
    base = word
    if len(word) > 4 and word[-2:] in ("sı", "si", "su", "sü"):
        base = word[:-2]
    elif len(word) > 3 and word[-1] in "ıiuü":
        base = word[:-1]
    stems.add(base)
    if base and base[-1] in _TR_HARDEN:
        stems.add(base[:-1] + _TR_HARDEN[base[-1]])
    return {st for st in stems if len(st) >= 3}


# "X'in Y'si" kalıbındaki parça/aksesuar kelimeleri (iyelik ekli): "Çamaşır
# Makinesi Dolabı", "TV İçin Kablosuz Kulaklık Adaptörü", "Süpürge Filtresi".
# Sorgu bu kelimeyi ya da kökünü (dolap, kablo, filtre…) içermiyorsa ürünün
# kendisi değil parçası/aksesuarıdır.
_PART_WORDS = (
    "dolabı", "dolabi", "adaptörü", "adaptoru", "kılıfı", "kilifi", "kablosu",
    "süngeri", "sungeri", "süngerleri", "pedi", "pedleri", "örtüsü", "ortusu",
    "hortumu", "filtresi", "kapağı", "kapagi", "yedek", "aparatı", "aparati",
    "başlığı", "basligi", "ucu", "uçları", "uclari", "torbası", "torbasi",
)


def is_part_or_accessory(query: str, title: str) -> bool:
    q_tokens = re.findall(r"[a-zçğıöşü]+", _tr_lower(query))
    t_tokens = set(re.findall(r"[a-zçğıöşü]+", _lower_variants(title)))
    if not q_tokens:
        return False
    for pw in _PART_WORDS:
        if pw not in t_tokens:
            continue
        # Sorgu bu parçayı istiyor mu? ("dolap" → "dolabı", "kablo" →
        # "kablosu", "süpürge filtresi") -- ilk n-1 harf ortaklığı yeter.
        if any(len(qt) >= 4 and pw.startswith(qt[: len(qt) - 1]) for qt in q_tokens):
            continue
        if pw in q_tokens:
            continue
        return True
    return False


# Sorgu ifadesinin HEMEN ardından gelen aksesuar ismi: "Bebek Arabası
# Yağmurluk", "Bebek Arabası Cibinliği", "Mama Sandalyesi Minderi".
_ACCESSORY_TAILS = (
    "yağmurluk", "yağmurluğu", "yagmurluk", "cibinlik", "cibinliği", "minder",
    "minderi", "tentesi", "tente", "ayak örtüsü", "ayak tulumu", "organizer",
    "organizeri", "çanta", "çantası", "askısı", "kancası", "bardaklık",
    "bardaklığı", "kılıf", "kılıfı", "örtüsü", "tekerleği", "tekerlek",
    "yedek", "aparatı", "bağlantı aparatı", "adaptörü", "kemeri", "askılığı",
    "düğmesi", "yaması", "fırçası", "spreyi", "boyası", "kalıbı",
)


def is_query_followed_by_accessory(query: str, title: str) -> bool:
    q = re.sub(r"\s+", " ", _tr_lower(query)).strip()
    if len(q.split()) < 2:
        return False
    t = re.sub(r"\s+", " ", _lower_variants(title))
    words = q.split()
    # Sorgunun tamamı ya da sondaki ürün adı ("erkek kot pantolon" →
    # "kot pantolon", "pantolon") + aksesuar eki: "Kot Pantolon Kemeri".
    phrases = [" ".join(words[i:]) for i in range(len(words))]
    for tail in _ACCESSORY_TAILS:
        if tail in q:
            continue
        for ph in phrases:
            single = " " not in ph
            if single and (len(ph) < 5 or tail not in _SAFE_SINGLE_TAILS):
                continue
            if re.search(r"(?<![\wçğıöşü])" + re.escape(ph) + r" " + re.escape(tail) + r"(?![\wçğıöşü])", t):
                return True
    return False


# Tek kelimelik ürün adından sonra gelince kesin aksesuar olan ekler
# ("pantolon kemeri", "telefon kılıfı"); "boyası/spreyi/fırçası" gibi tek
# başına ürün de olabilenler ("duvar boyası") burada yok.
_SAFE_SINGLE_TAILS = frozenset({
    "kemeri", "kılıfı", "çantası", "askısı", "minderi", "yağmurluğu", "kancası",
    "düğmesi", "yaması", "tekerleği", "adaptörü", "aparatı", "organizeri",
    "örtüsü", "askılığı", "cibinliği", "tentesi", "bardaklığı",
})


def is_holder_or_organizer(query: str, title: str) -> bool:
    q_tokens = re.findall(r"[a-zçğıöşü]+", (query or "").lower())
    t_tokens = re.findall(r"[a-zçğıöşü]+", (title or "").lower())
    if not q_tokens or not t_tokens:
        return False
    tl = " ".join(t_tokens)
    ql = " ".join(q_tokens)
    if any(w in t_tokens for w in _HOLDER_WORDS) and not any(w in q_tokens for w in _HOLDER_WORDS):
        return True
    for qt in q_tokens:
        if len(qt) < 3:
            continue
        holders = {stem + suf for stem in _tr_noun_stems(qt) for suf in _HOLDER_SUFFIXES}
        if any(tt in holders for tt in t_tokens) and not any(h in ql for h in holders):
            # Başlıkta eşyanın kendisi de ayrı kelime olarak geçiyorsa
            # (ör. "Kaşıklık ve 6'lı Kaşık Seti") set kabul edilir.
            soft = _soften_tr(qt)
            plain = [tt for tt in t_tokens if tt == qt or (soft and tt.startswith(soft)) or tt in {qt + "ı", qt + "i", qt + "u", qt + "ü", qt + "lar", qt + "ler"}]
            if not plain:
                return True
    return False


def has_gender_conflict(query: str, title: str) -> bool:
    """Checks if there is a gender mismatch between query and title (e.g. erkek vs kadın)."""
    import re as _re
    q_lower = query.lower()
    t_lower = title.lower()

    if "erkek" in q_lower and ("kadın" in t_lower or "kadin" in t_lower or "bayan" in t_lower or "kız" in t_lower or "kiz" in t_lower):
        return True
    if ("kadın" in q_lower or "kadin" in q_lower or "bayan" in q_lower) and ("erkek" in t_lower or _re.search(r"\bbay\b", t_lower)):
        return True
    return False


_TITLE_SAFE_TRAILING_TOKENS = {
    "s", "m", "l", "xl", "xs", "xxl", "xxs", "2xl", "3xl", "4xl",
}


# Türkçe yerelde yanlış büyük/küçük harf dönüşümünden bozulan yaygın
# kelimeler (audit #19): "DISNEY".lower() Türkçe kuralla "dısney" olur.
_CASE_FIXES = {
    "dısney": "Disney", "lılo": "Lilo", "stıtch": "Stitch", "mınecraft": "Minecraft",
    "nıke": "Nike", "adıdas": "adidas", "prıma": "Prima", "phılıps": "Philips",
    "nıvea": "Nivea", "sılver": "Silver", "whıte": "White", "pınk": "Pink",
    "black": "Black", "blıss": "Bliss", "mını": "Mini", "maxı": "Maxi", "kıds": "Kids",
    "classıc": "Classic", "orıgınal": "Original", "orıgınals": "Originals",
    "edıtıon": "Edition", "lımıted": "Limited", "premıum": "Premium", "ıphone": "iPhone",
    "ıpad": "iPad", "aırpods": "AirPods", "maırpods": "AirPods", "xıaomı": "Xiaomi",
    "vıtamın": "Vitamin", "chıno": "Chino", "marvel": "Marvel", "spıderman": "Spiderman", "frozen": "Frozen",
}
_CASE_FIX_RE = re.compile(r"(?<![\wçğıöşü])(" + "|".join(map(re.escape, _CASE_FIXES)) + r")(?![\wçğıöşü])", re.I)


_CAMEL_KEEP = {w.casefold() for w in (
    "PlayStation", "MacBook", "AirPods", "AirTag", "SmartWatch", "PowerBank", "ThinkPad",
    "IdeaPad", "ThinkBook", "TravelMate", "KitchenAid", "PowerShot", "SuperStep", "MagSafe",
    "FaceTime", "WhatsApp", "YouTube", "OnePlus", "BabyLiss", "CoolMax", "DryFit", "AquaFresh",
    "GoPro", "ZenBook", "VivoBook", "ProBook", "EliteBook", "PlayStation5", "SmartTV",
    "PowerAde", "HomePod", "AppleCare", "SteelSeries", "HyperX", "ROGStrix", "RedMagic",
    "SoundCore", "PowerCore", "LiveWire", "TurboFlex", "EcoBoost", "SilverCrest", "PureVac",
    "Purevac", "MultiCooker", "AirFryer", "CrossFit", "FlexFit", "SoftTouch", "SuperFlex",
    "BlackFriday", "TrueTone", "DualSense", "DualShock", "NutriBullet", "BioNatural",
)}


# Çok kelimeli tekrar her yerde ("U.S. Polo Assn. U.S. Polo Assn."); tek
# kelimelik tekrar yalnız sonda ("Bot Taba Taba") -- "Bora Bora" gibi gerçek
# isimler korunur.
_W = r"[\wçğıöşüÇĞİÖŞÜ.&-]+"
_REPEATED_PHRASE_RE = re.compile(
    r"(?<![\wçğıöşüÇĞİÖŞÜ])([A-Za-zÇĞİÖŞÜçğıöşü]" + _W[:-1] + r"*(?: " + _W + r"){1,3}) \1(?![\wçğıöşüÇĞİÖŞÜ])",
    re.IGNORECASE,
)
_REPEATED_TAIL_WORD_RE = re.compile(r"(?<= )([A-Za-zÇĞİÖŞÜçğıöşü]{3,}) \1$", re.IGNORECASE)


def sanitize_product_title(title: str) -> str:
    """Mağaza HTML'inden gelen başlıkları normalize eder (audit #18, #19).

    - fazla boşluk / görünmez karakterler
    - yapışık kelimeler: "SportswearIndigo" → "Sportswear Indigo",
      "Tişört%100" → "Tişört %100", "Dri-FITErkek" → "Dri-FIT Erkek"
    - bozuk Türkçe büyük/küçük harf: "Dısney Lılo & Stıtch" → "Disney Lilo & Stitch",
      "U.s. Polo Assn." → "U.S. Polo Assn.", "2'Li" → "2'li"
    """
    if not title:
        return title
    t = str(title).replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    t = re.sub(r"\s+", " ", t).strip()
    # küçük harf + Büyük harf yapışması: "SportswearIndigo". CamelCase marka/
    # ürün adları (PlayStation, MacBook, SmartWatch...) korunur.
    def _split_camel(m: "re.Match") -> str:
        word = m.group(0)
        if word.casefold() in _CAMEL_KEEP:
            return word
        return re.sub(r"(?<=[a-zçğıöşü]{5})(?=[A-ZÇĞİÖŞÜ][a-zçğıöşü]{2,})", " ", word)
    t = re.sub(r"[A-Za-zÇĞİÖŞÜçğıöşü]+", _split_camel, t)
    # tamamen büyük kısaltma + Kelime: "Dri-FITErkek" → "Dri-FIT Erkek"
    t = re.sub(r"(?<=[A-ZÇĞİÖŞÜ]{3})(?=[A-ZÇĞİÖŞÜ][a-zçğıöşü]{2,})", " ", t)
    # harf + % : "Tişört%100" → "Tişört %100"
    t = re.sub(r"(?<=[A-Za-zçğıöşüÇĞİÖŞÜ])%(?=\d)", " %", t)
    t = _CASE_FIX_RE.sub(lambda m: _CASE_FIXES[m.group(1).lower().replace("i̇", "i")] if m.group(1).lower() in _CASE_FIXES else m.group(1), t)
    t = re.sub(r"\bU\.s\. Polo", "U.S. Polo", t)
    t = re.sub(r"(\d)\s*'\s*(Li|Lı|Lu|Lü|LI|LU)\b", lambda m: f"{m.group(1)}'{m.group(2).lower().replace('ı', 'ı')}", t)
    t = re.sub(r"\s+", " ", t).strip()
    # Ardışık tekrar: "U.S. Polo Assn. U.S. Polo Assn. Kadın…", "Bot Taba
    # Taba" (mağaza marka/renk alanını başlığa iki kez ekliyor).
    t = _REPEATED_PHRASE_RE.sub(r"\1", t)
    t = _REPEATED_TAIL_WORD_RE.sub(r"\1", t)
    return t


def _clean_scraped_title(title: str) -> str:
    """Kaynak mağazadan (n11 vb.) gelen, listeleme kartında kendi kırpma
    limitleriyle yarım kelimede kesilmiş başlıkları temizler (ör. "...İki A").

    Bizim tarafımızda karakter sayısıyla kırpma yapmıyoruz -- kaynağın kendi
    HTML'inde zaten kesilmiş geliyor. Burada sadece açıkça yarım kalmış tek
    harflik son token'ı (bilinen beden/varyant kodları hariç) atıyoruz; agresif
    tahmin yürütmüyoruz ki gerçek "L", "XL" gibi bedenler yanlışlıkla silinmesin.
    """
    if not title:
        return title
    title = sanitize_product_title(title)
    tokens = title.split(" ")
    if len(tokens) > 1 and len(tokens[-1]) == 1 and tokens[-1].isalpha():
        # "Makarna 500 g" / "Su 5 L": sayidan sonra gelen tek harf olcu
        # birimidir, yarim kalmis kelime degil (eskiden "g" siliniyor,
        # birim fiyat hesabi da bu yuzden bozuluyordu).
        prev = tokens[-2].replace(",", "").replace(".", "")
        if prev.isdigit():
            return title
        if tokens[-1].lower() not in _TITLE_SAFE_TRAILING_TOKENS:
            title = " ".join(tokens[:-1]).rstrip(" -,")
    return title


_IRRELEVANT_OVERLAP_STOPWORDS = {
    "gr", "gram", "g", "kg", "ml", "lt", "litre", "l", "cm", "mm", "adet",
    "paket", "pk", "kutu", "kutusu", "li", "lu", "lı", "lü", "ve", "ile",
    "icin", "için", "bir", "the",
}

# Urun formu/tur belirten genel kelimeler -- tek basina eslesme icin yeterli
# sayilmaz (orn. "persil jel" aramasinda "jel kalem" ya da "jel camasir
# suyu" sadece "jel" ortak diye eslesmemeli; marka/urun adi da gecmeli).
_GENERIC_DESCRIPTOR_TOKENS = {
    "jel", "krem", "toz", "sivi", "sprey", "losyon", "sabun", "sise",
    "banyo", "yuzey", "genel", "sut", "yag", "su", "kagit", "mendil",
    "deterjan", "sampuan", "solusyon",
}


# 2 harfli ama ürün türü belirten kelimeler ("samsung tv", "oyuncu pc").
_SHORT_MEANINGFUL_TOKENS = {"tv", "pc"}


def _meaningful_tokens(text: str) -> set[str]:
    norm = normalize_turkish(text or "")
    tokens = re.findall(r"[a-z0-9şğıöüç]+", norm)
    return {t for t in tokens
            if (len(t) >= 3 or t in _SHORT_MEANINGFUL_TOKENS)
            and t not in _IRRELEVANT_OVERLAP_STOPWORDS and not t.isdigit()}


def has_meaningful_overlap(query: str, title: str) -> bool:
    """Sorgudaki en az bir anlamli kelime (marka/urun adi) baslikta gecmiyorsa
    False doner. Magaza siteleri kendi arama motorlarinin dondurdugu
    (bazen alakasiz -- orn. "jel" aramasinda "jel kalem") sonuclari hicbir
    filtre uygulamadan bize geri veriyor; bu, o gurultuyu eleyen son bir
    genel-amacli kontrol (bkz. is_logical_product).

    Genel tanimlayici kelimeler (jel, krem, deterjan vb.) sorguda baska
    ayirt edici kelime varken tek basina eslesme icin yeterli sayilmaz --
    aksi halde marka adi hic kontrol edilmemis olur."""
    q_tokens = _meaningful_tokens(query)
    if not q_tokens:
        return True  # filtrelenecek anlamli kelime yok, ele gecir

    distinctive_tokens = q_tokens - _GENERIC_DESCRIPTOR_TOKENS
    check_tokens = distinctive_tokens if distinctive_tokens else q_tokens

    title_tokens = _meaningful_tokens(alias_augmented_title(title))
    for qt in check_tokens:
        if qt in title_tokens:
            return True
        if any(qt in tt or tt in qt for tt in title_tokens):
            return True
        # Ünsüz yumuşaması + iyelik eki: "kaşık"~"kaşığı", "kitap"~"kitabı"
        if _token_in_title(qt, title_tokens):
            return True
    return False


def _token_in_title(qt: str, title_tokens: set[str]) -> bool:
    """Turkce ek toleransli kelime eslesmesi: "makinesi"~"makine"~"makinasi",
    "yumurta"~"yumurtasi", "sut"~"sutu"."""
    if qt in title_tokens:
        return True
    soft = _soften_tr(qt)
    if soft and any(tt.startswith(soft) for tt in title_tokens):
        return True
    for tt in title_tokens:
        if len(qt) >= 3 and (qt in tt or (len(tt) >= 4 and tt in qt)):
            return True
        common = 0
        for a, b in zip(qt, tt):
            if a != b:
                break
            common += 1
        if common >= 4 and common >= min(len(qt), len(tt)) - 3:
            return True
    return False


# Aynı ürünün mağazalarda farklı adlarla yazılması: başlığa sorgu tarafının
# kullandığı eş adı ekleyerek eşleşmeyi sağlar ("ps5" ↔ "PlayStation 5",
# "tv" ↔ "Televizyon", "laptop" ↔ "Dizüstü Bilgisayar"). Yalnız eşleşme için
# kullanılır, gösterilen başlık değişmez.
_TITLE_ALIASES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"play\s?station\s?5|\bps\s5\b", re.I), "ps5"),
    (re.compile(r"play\s?station\s?4|\bps\s4\b", re.I), "ps4"),
    (re.compile(r"\bps5\b", re.I), "playstation 5"),
    (re.compile(r"\bps4\b", re.I), "playstation 4"),
    (re.compile(r"televizyon", re.I), "tv"),
    (re.compile(r"(?<![\wçğıöşü])(smart\s)?tv(?![\wçğıöşü])", re.I), "televizyon"),
    (re.compile(r"diz[uü]st[uü]|notebook", re.I), "laptop"),
    (re.compile(r"\blaptop\b", re.I), "dizüstü bilgisayar notebook"),
    (re.compile(r"fritöz|fritoz|fastfryer|air\s?fryer", re.I), "airfryer"),
    (re.compile(r"\bairfryer\b", re.I), "fritöz"),
    (re.compile(r"cep telefonu|akıllı telefon|akilli telefon|smartphone", re.I), "telefon"),
    (re.compile(r"\bkulakl[ıi]k\b|earbuds|headphone|kulaküstü|kulak içi", re.I), "kulaklık"),
    # "Islak Havlu" / "Islak Bebek Havlusu" = ıslak mendil
    (re.compile(r"[ıiIİ]slak\s+(bebek\s+)?(bak[ıi]m\s+)?havlu", re.I), "ıslak mendil"),
    (re.compile(r"[ıiIİ]slak\s+mendil", re.I), "ıslak havlu"),
    (re.compile(r"\bsneaker\b", re.I), "spor ayakkabı"),
    (re.compile(r"\bpowerbank\b|power bank|taşınabilir şarj", re.I), "powerbank taşınabilir şarj cihazı"),
]


def alias_augmented_title(title: str) -> str:
    t = title or ""
    extra = [alias for pat, alias in _TITLE_ALIASES if pat.search(t)]
    return f"{t} {' '.join(extra)}" if extra else t


def query_token_coverage(query: str, title: str) -> float:
    """Sorgudaki ayirt edici kelimelerin basliktaki karsilanma orani (0..1).

    Genel tanimlayicilar (sut, yag, deterjan...) ayirt edici kelime varken
    sayilmaz; sorguda hic anlamli kelime yoksa 1.0 doner."""
    q_tokens = _meaningful_tokens(query)
    if not q_tokens:
        return 1.0
    distinctive = q_tokens - _GENERIC_DESCRIPTOR_TOKENS
    check = distinctive or q_tokens
    title_tokens = _meaningful_tokens(alias_augmented_title(title))
    hit = sum(1 for qt in check if _token_in_title(qt, title_tokens))
    return hit / len(check)


# Sorguda gecmiyorsa urunun kendisi degil, ona ait aksesuar/yan urun oldugunu
# gosteren ifadeler -- elenmez ama siralamada geriye itilir (PS5 aramasinda
# sarj istasyonu, kahve aramasinda filtre kagidi en ustte "En Ucuz" olmasin).
_SECONDARY_ITEM_TERMS = (
    "şarj istasyonu", "sarj istasyonu", "oyun kolu", "controller", "kumanda",
    "yedek", "filtre kağıdı", "filtre kagidi", "zamanlayıcı", "zamanlayici",
    "dilimleyici", "kalıbı", "kalibi", "sürpriz", "surpriz", "süpriz", "supriz",
    "oyuncak", "oyuncaklı", "oyuncakli", "sticker", "etiket", "poster",
    "kapsül tutucu", "kapsul tutucu", "temizleme tableti", "kireç çözücü",
    "kirec cozucu", "parlatıcı", "parlatici", "tutucu", "fincan",
    "bardak", "kupa", "magnet", "anahtarlık", "anahtarlik", "tişört", "tisort",
    "kupa bardak", "hediyelik",
)


# Gida urun turu isimleri: sorgu bir turu ararken baslik baska bir ture
# aitse (orn. "tam yagli sut" -> "...Sutunden Lor Peynir") yan urundur.
_GROCERY_PRODUCT_NOUNS = (
    "peynir", "yogurt", "ayran", "kefir", "tereyag", "cikolata", "gofret",
    "biskuvi", "krema", "puding", "dondurma", "kahve", "cay", "sut", "makarna",
    "yumurta", "ekmek", "cips", "kraker", "sabun", "deterjan", "sampuan",
    "labne",
)


def has_grocery_type_conflict(query: str, title: str) -> bool:
    """Sorgu bir gıda türü istiyor (süt), başlık BAŞKA bir türde ve sorgudaki
    türü hiç anmıyor (Pınar Beyaz Peynir, Pınar Labne) -> alakasız.
    "Sütlü Çikolata" gibi sorgu türünü de içeren başlıklar elenmez (yalnız
    sıralamada geriye düşer, bkz. is_secondary_item)."""
    qn, tn = normalize_turkish(query or ""), normalize_turkish(title or "")
    q_nouns = _grocery_nouns(qn)
    if not q_nouns:
        return False
    t_nouns = _grocery_nouns(tn)
    return bool(t_nouns) and not (t_nouns & q_nouns)


def _grocery_head_noun(text_norm: str) -> str | None:
    """Basliktaki SON gida urun turu ismi (Turkcede ana isim sonda gelir:
    "Sutlu Cikolata" -> cikolata, "Sutunden ... Lor Peynir" -> peynir)."""
    head = None
    for w in re.findall(r"[a-z0-9]+", text_norm):
        for n in _GROCERY_PRODUCT_NOUNS:
            if w.startswith(n):
                head = n
                break
    return head


def _grocery_nouns(text_norm: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text_norm)
    return {n for n in _GROCERY_PRODUCT_NOUNS for w in words if w.startswith(n)}


def is_secondary_item(query: str, title: str) -> bool:
    try:
        from app.search_orchestrator import _is_appliance_query, _normalize_tr
    except Exception:
        return False
    # Normalize (ş->s, İ->i ...): Python'un "İ".lower() sonucu "i̇" oldugu
    # icin ham lower() ile "Şarj İstasyonu" hic eslesmiyordu.
    qn, tn = _normalize_tr(query or ""), _normalize_tr(title or "")
    tn = tn.replace("\u0307", "")
    # Sorgu bu yan ürünü zaten istiyorsa ("ps5 kol" → oyun kolu/controller)
    # geriye itilmez; yoksa kolların hepsi "ikincil" sayılıp 54 bin TL'lik
    # konsol paketi listenin başına çıkıyordu.
    q_stems = {w for w in re.findall(r"[a-z0-9]+", qn) if len(w) >= 3}
    wants_controller = bool(q_stems & {"kol", "kolu", "gamepad", "joystick", "controller", "dualsense"})
    if wants_controller and re.search(r"(?<![a-z0-9])konsol", tn) and "konsol" not in qn:
        return True  # kol aranırken konsol paketi asıl ürün değil
    for term in _SECONDARY_ITEM_TERMS:
        term_n = _normalize_tr(term)
        if wants_controller and term_n in ("oyun kolu", "controller", "kumanda"):
            continue
        if any(w.startswith(qs) for qs in q_stems for w in term_n.split() if len(qs) >= 4):
            continue
        # kelime basinda eslesme ("tutucu" evet, "standart" icindeki "stand" hayir)
        if re.search(r"(?<![a-z0-9])" + re.escape(term_n), tn) and term_n not in qn:
            return True
    # Gida/temel urun aramasinda o urunle ilgili cihaz (yumurta pisirici,
    # kahve degirmeni makinesi...) asil urun degildir.
    if not _is_appliance_query(query) and _is_appliance_query(title):
        return True
    for term in ("pisirici", "organizer", "rafi"):
        if term in tn and term[:3] not in qn:
            return True
    q_nouns = _grocery_nouns(qn)
    if q_nouns:
        head = _grocery_head_noun(tn)
        if head and head not in q_nouns:
            return True
    return False


_CONSOLE_ACCESSORY_RE = re.compile(
    r"(?<![\wçğıöşü])(oyun kolu|kolu|kol|kollar|dualsense|dualshock|controller|gamepad|joystick|kulaklık|kulaklığı|"
    r"kulaklik|kulakligi|headset|şarj istasyonu|sarj istasyonu|charging station|oyunu|oyun|oyun cd|game|"
    r"direksiyon|stand|standı|kılıf|kılıfı|kapak|skin|sticker|çanta|çantası|kamera|remote|kumanda)(?![\wçğıöşü])"
)


# Ürün serisi → başlıkta bulunması gereken marka (orijinal ürün için).
_BRAND_LOCKED_LINES = (
    ("airpods", "apple"),
    ("apple watch", "apple"),
    ("galaxy buds", "samsung"),
    ("galaxy watch", "samsung"),
)


# Tüketim ürünü sorgusu (mama, süt, kahve…) → ürünün kendisi istenir; aynı
# kelimeyi taşıyan aparat/aksesuar ("Mama Koltuğu", "Bebek Maması
# Hazırlayıcı", "Süt Pompası", "Kahve Makinesi") sorgu bunu açıkça
# istemedikçe elenir. Canlı: "bebek maması" 5 sonucun 4'ü aparattı.
_CONSUMABLE_QUERY_RE = re.compile(
    r"(?<![\wçğıöşü])(mama|maması|mamasi|süt|sütü|sut|sutu|kahve|kahvesi|çay|çayı|cay|su|bal|deterjan|deterjanı)(?![\wçğıöşü])"
)
_CONSUMABLE_APPARATUS_RE = re.compile(
    r"(?<![\wçğıöşü])(koltuk|koltuğu|koltugu|oturak|oturağı|oturagi|sandalye|sandalyesi|termos|termosu|"
    r"hazırlayıcı|hazırlayıcısı|hazirlayici|pişirici|pisirici|mikser|blender|saklama|kabı|kabi|kasesi|"
    r"önlüğü|onlugu|makinesi|makinası|makinasi|makine|dispenser|dispenseri|sebil|sebili|kaşığı|kasigi|"
    r"ısıtıcı|ısıtıcısı|isitici|sterilizatör|sterilizator|köpürtücü|kopurtucu|pompası|pompasi|pompa|"
    r"demlik|demliği|çaydanlık|caydanlik|kupa|kupası|fincan|fincanı|bardak|bardağı|matara|arıtma|aritma|"
    r"filtresi|öğütücü|ogutucu|değirmeni|degirmeni|dozaj|topu|kutusu)(?![\wçğıöşü])"
)


def _tr_lower(text: str) -> str:
    # Python lower() "I"yı "i" yapar; Türkçede "ı" olmalı ("Isıtıcı" → "ısıtıcı").
    return (text or "").replace("I", "ı").replace("İ", "i").lower()


def _lower_variants(text: str) -> str:
    # Hem standart hem Türkçe küçük harf: "Isıtıcı" (Türkçe) ve "IPHONE"
    # (İngilizce) aynı anda doğru eşleşsin.
    return f"{(text or '').lower()} {_tr_lower(text)}"


def has_consumable_apparatus_conflict(query: str, title: str) -> bool:
    ql = _lower_variants(query)
    tl = _lower_variants(title)
    if not _CONSUMABLE_QUERY_RE.search(ql) or _CONSUMABLE_APPARATUS_RE.search(ql):
        return False
    return bool(_CONSUMABLE_APPARATUS_RE.search(tl))


# Tüketim ürünü aramasında ("bebek maması", "bebek şampuanı", "kedi
# maması") oyuncak/figür sonuçları: "bebek" kelimesi yüzünden D&R'dan
# "Monster High ... Bebek" oyuncak bebeği geliyordu. (Son kelimeyi zorunlu
# tutan genel kural denendi; "Aptamil Bebek Sütü", "Royal Canin Kitten" gibi
# doğru ürünleri de elediği için bilerek uygulanmadı.)
_CONSUMABLE_HEADS = {
    "mama", "bez", "kagit", "mendil", "sampuan", "deterjan", "parfum", "krem",
    "sut", "yag", "sabun", "macun", "losyon", "kolonya", "ped", "kum", "yagi",
}
_TOY_TITLE_RE = re.compile(
    r"(?<![\wçğıöşü])(oyuncak|oyuncağı|figür|figur|koleksiyon|barbie|monster high|lol surprise|"
    r"peluş|pelus|puzzle|yapboz|lego|playmobil|hot wheels)(?![\wçğıöşü])"
)


def is_toy_for_consumable_query(query: str, title: str) -> bool:
    words = re.findall(r"[a-zçğıöşü]+", (query or "").lower())
    if not words:
        return False
    stems = {_normalize_tr_simple(st) for st in _tr_noun_stems(words[-1])}
    if not stems & _CONSUMABLE_HEADS:
        return False
    if _TOY_TITLE_RE.search(_lower_variants(query)):
        return False
    return bool(_TOY_TITLE_RE.search(_lower_variants(title)))


def _normalize_tr_simple(text: str) -> str:
    return (text or "").translate(str.maketrans("şğıöüçŞĞİÖÜÇ", "sgioucsgiouc")).lower()


_IRRELEVANT_TERM_PATTERNS: dict[str, "re.Pattern[str]"] = {}


def is_logical_product(query: str, product_title: str) -> bool:
    if has_physical_conflict(query, product_title):
        return False
    if has_consumable_apparatus_conflict(query, product_title):
        return False
    if is_toy_for_consumable_query(query, product_title):
        return False
    if has_tech_conflict(query, product_title):
        return False
    if has_gender_conflict(query, product_title):
        return False
    if has_garment_conflict(query, product_title):
        return False
    if has_age_group_conflict(query, product_title):
        return False
    if is_holder_or_organizer(query, product_title):
        return False
    if is_part_or_accessory(query, product_title):
        return False
    if is_query_followed_by_accessory(query, product_title):
        return False
    # Disk türü: "hdd" araması SSD'yi, "ssd" araması HDD'yi getirmesin.
    _ql, _tl = _tr_lower(query), _tr_lower(product_title)
    _q_hdd = bool(re.search(r"\b(hdd|harddisk|hard disk|sabit disk)\b", _ql))
    _q_ssd = bool(re.search(r"\bssd\b", _ql))
    if _q_hdd and not _q_ssd and re.search(r"\bssd\b", _tl):
        return False
    if _q_ssd and not _q_hdd and re.search(r"\bhdd\b(?!')", _tl) and not re.search(r"\bssd\b", _tl):
        return False
    if has_grocery_type_conflict(query, product_title):
        return False

    query_lower = query.lower()
    title_lower = product_title.lower()
    
    # Prevent cooking oils and motor oils from mismatching
    cooking_oil_terms = {
        "yudum", "biryağ", "biryag", "komili", "orkide", "evin", "abalı", "abali", 
        "salat", "safya", "sole", "vera", "ayçiçek", "aycicek", "zeytinyağı", 
        "zeytinyagi", "mısırözü", "misirozu", "kırlangıç", "kirlangic", "sıvı yağ", "sivi yag"
    }
    motor_oil_terms = {
        "motor yağı", "motor yagi", "şanzıman", "sanziman", "sentetik", "5w-30", 
        "5w30", "10w-40", "10w40", "5w-40", "5w40", "castrol", "motul", "mobil 1", 
        "shell helix", "liqui moly", "lubex"
    }
    
    # Temizlik/kozmetik urunler yemeklik yag adiyla pazarlaniyor olabilir
    # (orn. "zeytinyagli sivi sabun") -- bu, yemeklik yag aramasinda alakasiz
    # sonuc olarak cikmamali.
    cleaning_cosmetic_terms = {
        "sabun", "deterjan", "şampuan", "sampuan", "losyon", "krem",
        "duş jeli", "dus jeli", "saç bakım", "sac bakim", "vücut yağı", "vucut yagi",
    }

    has_cooking_query = any(t in query_lower for t in cooking_oil_terms)
    has_motor_query = any(t in query_lower for t in motor_oil_terms)
    has_cleaning_query = any(t in query_lower for t in cleaning_cosmetic_terms)

    if has_cooking_query:
        if any(t in title_lower for t in motor_oil_terms) and not has_motor_query:
            return False
        if any(t in title_lower for t in cleaning_cosmetic_terms) and not has_cleaning_query:
            return False

    if has_motor_query:
        if any(t in title_lower for t in cooking_oil_terms) and not has_cooking_query:
            return False

    # Cihaz aramasinda (orn. "laptop") o cihaz icin canta/kilif gibi bir
    # aksesuar cikmamali -- baslikta hem cihaz adi hem aksesuar kelimesi
    # AYRI AYRI geciyorsa (tam ifade degil, AliExpress tarzi basliklarda
    # "Women's Laptop & Briefcase" gibi) bu genelde asil cihaz degildir.
    device_terms = {"laptop", "notebook", "telefon", "phone", "tablet"}
    accessory_terms = {
        "bag", "case", "sleeve", "briefcase", "backpack",
        "çanta", "canta", "kılıf", "kilif",
    }
    has_device_query = any(t in query_lower for t in device_terms)
    has_accessory_query = any(t in query_lower for t in accessory_terms)
    if has_device_query and not has_accessory_query:
        if any(t in title_lower for t in device_terms) and any(t in title_lower for t in accessory_terms):
            return False

    # Konsol aramasında ("ps5", "xbox series x") oyun, kol, kulaklık, şarj
    # istasyonu gibi aksesuarlar konsolun önüne geçmesin. Sorgu bunlardan
    # birini açıkça istiyorsa ("ps5 oyun kolu") filtre devreye girmez.
    console_terms = ("ps5", "ps4", "playstation", "xbox", "nintendo switch", "switch oled", "steam deck")
    if any(t in query_lower for t in console_terms) and not _CONSOLE_ACCESSORY_RE.search(query_lower):
        if _CONSOLE_ACCESSORY_RE.search(title_lower) and "konsol" not in title_lower:
            return False
    # Tersi: "ps5 kol", "xbox kulaklık" aranırken konsolun kendisi (başlıkta
    # aksesuar kelimesi yok ama "konsol" ya da "825 GB"/"1 TB" depolama var)
    # sonuçlara girmesin.
    elif any(t in query_lower for t in console_terms) and _CONSOLE_ACCESSORY_RE.search(query_lower):
        if not _CONSOLE_ACCESSORY_RE.search(title_lower) and (
            "konsol" in title_lower or re.search(r"\b\d+\s?(gb|tb)\b", title_lower)
        ):
            return False

    # Marka adını taşıyan taklit/uyumlu ürünler: "Movenchy Airpods Tesna Pro 2",
    # "AirPods Pro Uyumlu ..." gibi başlıklar orijinal ürün araması için
    # elenir. Sorgu "uyumlu"/"muadil" istiyorsa filtre çalışmaz.
    if not any(w in query_lower for w in ("uyumlu", "muadil", "replika", "compatible")):
        for line_word, brand_word in _BRAND_LOCKED_LINES:
            if line_word in query_lower and line_word in title_lower:
                if brand_word not in title_lower or any(w in title_lower for w in ("uyumlu", "muadil", "replika", "compatible", "görünümlü")):
                    return False

    # Balıkçılık yemleri "kaşık" adıyla satılıyor (Lüfer Kaşığı, Jig Kaşık).
    fishing_terms = ("jig", "lüfer", "lufer", "olta", "rapala", "sahte yem", "suni yem", "spin ", "balıkçı", "balikci", "levrek")
    if not any(t in query_lower for t in fishing_terms) and "balık" not in query_lower and "balik" not in query_lower:
        if any(t in title_lower for t in fishing_terms):
            return False

    irrelevant_terms = [
        "bezi", "spreyi", "solüsyonu", "temizleme seti", "temizleme kiti",
        "temizleme spreyi", "temizleme jeli", "temizleme köpüğü",
        "kılıfı", "kutusu", "kabı", "kılıf", "kapak",
        "ipi", "askı", "askısı", "zinciri", "aparat", "aparatı", "standı",
        "cam koruyucu", "ekran koruyucu", "kırılmaz cam",
        "şarj kablosu", "yedek parça", "aksesuar",
        "tornavida", "yedek cam", "vidası", "vida",
        "temizleyici", "koruyucu", "kutusu", "çantası", "çanta",
        "kordonu", "kordon", "kılıfı", "askı aparatı", "temizleme mendili",
        "taşıyıcı", "taşıyıcısı", "vantuz",
        "mouse pad", "mousepad", "mouse padi", "bileklik destekli pad",
        "klavye kılıfı", "tuş takımı sticker",
        "aksesuarı", "aksesuarları", "aksesuar seti", "ızgara teli", "izgara teli",
        "pişirme kağıdı", "pisirme kagidi", "yağlı kağıt",
    ]
    
    # Kelime sınırıyla: eskiden alt dize eşleşmesiydi -- "kapak" "kapaklı"
    # (kapaklı saklama kabı/dolap), "askı" "askılı" (askılı elbise), "vida"
    # "vidalı" (bot), "kordon" "kordonlu" (akıllı saat) içinde bulunup doğru
    # ürünleri eliyordu.
    title_words = _lower_variants(product_title)
    query_words_lv = _lower_variants(query)
    for term in irrelevant_terms:
        pat = _IRRELEVANT_TERM_PATTERNS.get(term)
        if pat is None:
            pat = re.compile(r"(?<![\wçğıöşü])" + re.escape(term) + r"(?![\wçğıöşü])")
            _IRRELEVANT_TERM_PATTERNS[term] = pat
        if pat.search(title_words) and not pat.search(query_words_lv):
            return False

    if is_compat_accessory(query, product_title):
        return False

    if not has_meaningful_overlap(query, product_title):
        return False

    return True


_COMPAT_RE = re.compile(r"(?<![\wçğıöşü])(?:ile\s+)?(?:uyumlu|uyumludur|compatible)(?![\wçğıöşü])")


def is_compat_accessory(query: str, title: str) -> bool:
    """"Philips HD9257 XL Uyumlu Airfryer Izgara Teli", "Galaxy S24 ile Uyumlu
    Kılıf": aranan ürünün adı "uyumlu" kelimesinin HEMEN önünde geçiyorsa ürün
    onun için yapılmış bir aksesuardır. "Android ve iOS Uyumlu Kulaklık" gibi
    gerçek ürünler etkilenmez: uyumlu'nun önündeki kelimeler sorguda yok."""
    q_lower = _lower_variants(query)
    if any(w in q_lower for w in ("uyumlu", "muadil", "compatible", "yedek", "aksesuar")):
        return False
    q_tokens = {
        t for t in re.findall(r"[a-z0-9çğıöşü]+", q_lower)
        if len(t) >= 2 and t not in _GENERIC_DESCRIPTOR_TOKENS
    }
    if not q_tokens:
        return False
    t_lower = _lower_variants(title)
    for m in _COMPAT_RE.finditer(t_lower):
        before = re.findall(r"[a-z0-9çğıöşü]+", t_lower[: m.start()])[-3:]
        if any(w in q_tokens for w in before):
            return True
    return False

def apply_gender_to_query(query: str, user_gender: str | None) -> str:
    if not user_gender or user_gender not in ("erkek", "kadın"):
        return query
    query_lower = query.lower()
    gender_keywords = ["erkek", "kadın", "kız", "bayan", "bay", "unisex", "kadin", "kiz"]
    for keyword in gender_keywords:
        if keyword in query_lower:
            return query
    return f"{user_gender} {query}"


def normalize_turkish_search_query(query: str) -> str:
    """Sık yazılan ASCII Türkçe ürün kelimelerini arama biçimine getir."""
    replacements = {
        "sut": "süt",
        "sampuan": "şampuan",
        "camasir": "çamaşır",
        "bulasik": "bulaşık",
        "yogurt": "yoğurt",
        "peynir": "peynir",
        "pirinc": "pirinç",
        "seker": "şeker",
        "cay": "çay",
        "kahvaltilik": "kahvaltılık",
        "kulaklik": "kulaklık",
        "ayakkabi": "ayakkabı",
        "gomlek": "gömlek",
        "canta": "çanta",
        "corap": "çorap",
        "supurge": "süpürge",
        "catal": "çatal",
        "kasik": "kaşık",
        "bicak": "bıçak",
        "carsaf": "çarşaf",
        "yastik": "yastık",
        "hali": "halı",
        "firin": "fırın",
    }
    normalized = str(query or "").strip()
    for plain, turkish in replacements.items():
        normalized = re.sub(
            rf"(?<!\w){re.escape(plain)}(?!\w)",
            turkish,
            normalized,
            flags=re.IGNORECASE,
        )
    return normalized

def detect_brand_in_query(query: str) -> str | None:
    query_lower = query.lower()
    brands = [
        "ray-ban", "rayban", "police", "mustang", "inesta", "ossee", "hawk", "prada", "gucci", "vogue", "oakley", "lacoste", "tommy hilfiger", "calvin klein",
        "apple", "iphone", "ipad", "macbook", "samsung", "xiaomi", "redmi", "huawei", "oppo", "realme", "vivo", "asus", "lenovo", "hp", "dell", "acer", "monster", "msi", "sony", "philips", "jbl", "bose", "sennheiser", "anker", "logitech", "razer", "steelseries", "corsair",
        "hardline", "bigjoy", "supplementler", "proteinocean", "optimum", "scitec", "grenade", "olimp", "weider", "mysupplement", "runnutrition",
        "karaca", "tefal", "arnica", "fakir", "braun", "arçelik", "arcelik", "beko", "vestel", "bosch", "siemens", "profilo",
        "defacto", "koton", "mavi", "lc waikiki", "lcw", "zara", "mango", "nike", "adidas", "puma", "reebok", "under armour", "skechers", "columbia"
    ]
    for brand in brands:
        if re.search(rf"\b{re.escape(brand)}\b", query_lower):
            return brand
    return None

# Basliklarda marka adi yerine urun ailesi gecebiliyor ("iPhone 15",
# "Galaxy A55", "Redmi Note 13") -- marka filtresi bunlari elememeli.
_BRAND_TITLE_ALIASES = {
    "apple": ["apple", "iphone", "ipad", "macbook", "airpods", "imac"],
    "samsung": ["samsung", "galaxy"],
    "xiaomi": ["xiaomi", "redmi", "poco"],
    "lc waikiki": ["lc waikiki", "lcw"],
    "lcw": ["lc waikiki", "lcw"],
    "ray-ban": ["rayban"],
    "rayban": ["rayban"],
}
_BRAND_TR_ASCII = str.maketrans("çğıöşüÇĞIÖŞÜ", "cgiosucgiosu")


def _brand_norm(text: str) -> str:
    return text.replace("İ", "i").lower().translate(_BRAND_TR_ASCII).replace("-", "")


def title_has_brand(title: str, brand: str) -> bool:
    """Baslikta marka (veya urun ailesi) tam kelime olarak geciyor mu.
    Turkce karakter (arçelik/arcelik), tire (ray-ban) ve bosluk (lc waikiki /
    lcwaikiki) farklarini tolere eder; kisa markalar ("hp") kelime icinde
    ("chp") eslesmez."""
    norm_title = _brand_norm(title)
    for alias in _BRAND_TITLE_ALIASES.get(brand, [brand]):
        pattern = r"\b" + re.escape(_brand_norm(alias)).replace(r"\ ", r"\s*") + r"\b"
        if re.search(pattern, norm_title):
            return True
    return False


def extract_corrected_query(html_content: str, default_query: str) -> str:
    spelled_match = re.search(r'"spelledQuery"\s*:\s*"([^"]*)"', html_content)
    if spelled_match and spelled_match.group(1).strip():
        return spelled_match.group(1).strip()
    search_text_match = re.search(r'"searchTextInfo"\s*:\s*"([^"]+)"', html_content)
    if search_text_match and search_text_match.group(1).strip():
        return search_text_match.group(1).strip()
    return default_query

def parse_price(val_str: str) -> float | None:
    # Merkezi ayrıştırıcı: birleşmiş eski+yeni fiyatları ve yüzdeleri ayırır
    # (bkz. app/price_utils.py -- Evidea "1.019.991.799 ₺" hatası).
    from app.price_utils import parse_price as _central_parse_price
    return _central_parse_price(val_str)

def _fetch_aol_urls(query: str) -> list[str]:
    # AOL is a reliable Yahoo proxy for finding product details across multiple stores
    modified_query = f'{query} "sepete ekle" (site:trendyol.com OR site:hepsiburada.com OR site:n11.com OR site:amazon.com.tr OR site:gratis.com OR site:rossmann.com.tr OR site:migros.com.tr OR site:carrefoursa.com OR site:sokmarket.com.tr OR site:metro-tr.com OR site:vatanbilgisayar.com OR site:itopya.com OR site:mediamarkt.com.tr OR site:teknosa.com)'
    url = f"https://search.aol.com/aol/search?q={urllib.parse.quote_plus(modified_query)}"
    headers = {
        "User-Agent": YAHOO_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    found_urls = []
    try:
        response = requests.get(url, headers=headers, timeout=12)
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, "html.parser")
            results = soup.select(".algo-srch") or soup.select(".compTitle") or soup.select("h3.title a") or soup.select("h3 a")
            for result in results:
                link_el = result.find("a") if hasattr(result, "find") else result
                if not link_el:
                    continue
                href = link_el.get("href")
                actual_url = extract_yahoo_url(href)
                if not actual_url:
                    continue
                store = detect_source(actual_url)
                if store != "manual" and is_valid_product_url(actual_url, store):
                    if actual_url not in found_urls:
                        found_urls.append(actual_url)
    except Exception:
        pass
    return found_urls

def search_n11_direct(query: str) -> tuple[list[dict], str]:
    """N11 arama.

    Diger pazaryeri scraper'lari (Trendyol/Hepsiburada) doğrudan
    isteklerde bot korumasina takilip proxy (ScrapingDog/ScrapingBee,
    Turk IP'siyle) kullanmaya zorlanmisti; N11 icin de ayni koruma
    devreye girmis olabilir -- ayni guvenli fallback deseni burada da
    uygulaniyor (proxy tanimli degilse veya basarisiz olursa dogrudan
    istege duser, davranis degismez)."""
    from app.scraping_proxy import proxy_get, proxy_enabled

    url = f"https://www.n11.com/arama?q={urllib.parse.quote_plus(query)}"
    headers = {
        "User-Agent": YAHOO_USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    parsed_results = []
    corrected_query = query
    try:
        # Once DOGRUDAN istek (ucretsiz, ~2-4s), urun cikmazsa proxy.
        # c31e02c'de "once proxy" yapilmisti: proxy zaman asimi (12+5s) canli
        # taramanin 13s butcesini asiyor, proxy yavas/kredisiz oldugunda
        # dogrudan istege sira gelmeden N11 sonucu tamamen kayboluyordu
        # (2026-09 sonu: cache'te cogu terim sadece Amazon). Ayrica her N11
        # aramasi bosuna proxy kredisi harciyordu. Iki deneme toplami (6+6s)
        # butceye sigar.
        html = None
        items = []
        try:
            r = requests.get(url, headers=headers, timeout=6)
            html = r.text if r.status_code == 200 else None
        except Exception:
            html = None
        if html:
            items = BeautifulSoup(html, "html.parser").select("a.product-item")
        if not items and proxy_enabled():
            html = proxy_get(url, render_js=False, timeout=6)
            items = BeautifulSoup(html, "html.parser").select("a.product-item") if html else []
        if html:
            corrected_query = extract_corrected_query(html, query)

            for item in items:
                href = item.get("href")
                if not href:
                    continue
                product_url = urllib.parse.urljoin("https://www.n11.com", href)
                
                title_el = item.select_one(".product-item-title")
                title = title_el.get_text(" ", strip=True) if title_el else ""
                if not title:
                    img_el = item.select_one("img.listing-items-image")
                    title = img_el.get("alt", "") if img_el else ""
                
                if not title:
                    continue
                    
                img_el = item.select_one("img.listing-items-image") or item.select_one("img")
                image_url = ""
                if img_el:
                    image_url = img_el.get("data-src") or img_el.get("src") or img_el.get("data-original") or ""
                    
                price_el = item.select_one(".price-currency") or item.select_one("h3.price-currency")
                price = parse_price(price_el.get_text(" ", strip=True)) if price_el else None
                
                is_out_of_stock = price is None or price == 0
                price_val = price if not is_out_of_stock else 0
                
                old_price_el = item.select_one(".old-price")
                original_price = parse_price(old_price_el.get_text(" ", strip=True)) if old_price_el else None
                
                parsed_results.append({
                    "title": title,
                    "price": price_val,
                    "original_price": original_price,
                    "image_url": image_url,
                    "source": "n11",
                    "url": product_url,
                    "labels": ["Stokta Yok"] if is_out_of_stock else ["Önerilen"],
                    "extra_info": {
                        "out_of_stock": is_out_of_stock
                    }
                })
    except Exception:
        pass
        
    return parsed_results, corrected_query

def search_trendyol_direct(query: str) -> list[dict]:
    """
    Trendyol arama — gerçek veri kaynağı: HTML'e SSR ile gömülü
    window["__single-search-result__PROPS"].data.products (2026-07 itibarıyla
    doğrulandı; mobil API ve eski __SEARCH_APP_INITIAL_STATE__ artık kapalı/farklı).
    """
    import json as _json
    from app.scraping_proxy import proxy_get, proxy_enabled

    url = f"https://www.trendyol.com/sr?q={urllib.parse.quote_plus(query)}"
    html = None
    # Önce doğrudan hızlı istek (ücretsiz, ~1-3s), engellenirse proxy (render_js=False, sonra True)
    try:
        r = requests.get(url, headers=_STD_HEADERS, timeout=6)
        if r.ok and "Just a moment" not in r.text[:2000] and "__single-search-result__PROPS" in r.text:
            html = r.text
    except Exception:
        html = None
    if not html and proxy_enabled():
        html = proxy_get(url, render_js=False, timeout=8)
        if not html or "Just a moment" in html[:2000] or "__single-search-result__PROPS" not in html:
            html = proxy_get(url, render_js=True, timeout=12)
    if not html or "Just a moment" in html[:2000]:
        return []

    m = re.search(r'window\["__single-search-result__PROPS"\]\s*=\s*(\{.+?\})\s*;?\s*</script>', html, re.DOTALL)
    if not m:
        return []
    try:
        state = _json.loads(m.group(1))
    except Exception:
        return []

    prods = (state.get("data") or {}).get("products") or []
    results = []
    for p in prods[:10]:
        name = p.get("name") or ""
        if not name:
            continue
        pi = p.get("price") or {}
        price = pi.get("discountedPrice") or pi.get("current") or pi.get("originalPrice") or 0
        original = pi.get("original") or pi.get("originalPrice") or None
        slug = (p.get("url") or "").split("?")[0]
        prod_url = f"https://www.trendyol.com{slug}" if slug.startswith("/") else ""
        img = p.get("image") or ""
        if img and not img.startswith("http"):
            img = f"https://cdn.dsmcdn.com/{img}"
        results.append({
            "title": name, "price": float(price),
            "original_price": float(original) if original and original != price else None,
            "image_url": img, "source": "trendyol", "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": price == 0},
        })
    return results


def _extract_balanced_json(text: str, start_idx: int) -> str | None:
    """text[start_idx] '{' ile baslamali; esli parantezi (string/escape'lere
    dikkat ederek) bulup dengeli JSON alt-dizesini dondurur."""
    if start_idx < 0 or start_idx >= len(text) or text[start_idx] != "{":
        return None
    depth = 0
    in_string = False
    escape = False
    for i in range(start_idx, len(text)):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start_idx:i + 1]
    return None


def _extract_balanced_escaped_json(text: str, start_idx: int) -> str | None:
    """Hepsiburada'nin STATE blogu gibi bastan sona \\" ile kacisli (disinda
    sarici tirnak olmayan) ham metinler icin dengeli parca cikarir.
    Not: ic ice kacis da olabiliyor (orn. 15.3\\\" boyut ifadesi, yani bir
    string DEGERININ icinde kacisli tirnak) -- bu yuzden '"' bazli string
    durumu takibi guvenilir degil (yanlis pozitif toggle olusturuyor).
    Bunun yerine: her '\\X' cifti (ne olursa olsun) opak kabul edilip
    atlanir; sadece KACISSIZ (bare) '{'/'}' karakterleri yapisal sayilir --
    JSON'da suslu parantezler asla escape gerektirmedigi icin bu guvenilir
    bir ayirt edicidir."""
    if start_idx < 0 or start_idx >= len(text) or text[start_idx] != "{":
        return None
    depth = 0
    i = start_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start_idx:i + 1]
        i += 1
    return None




def search_hepsiburada_direct(query: str) -> list[dict]:
    """
    Hepsiburada arama — gerçek veri kaynağı: HTML'e SSR ile gömülü
    "window.MORIA.VERTICALFILTER = Object.assign(window.MORIA.VERTICALFILTER
    || {}, {'<uuid>': {'STATE': {"data":{"products":[...]}}}})" script bloğu
    (2026-07 itibarıyla doğrulandı). Dış sarmalayıcı JS obje literali
    (tek tırnaklı) ama 'STATE' degeri gecerli cift-tirnakli JSON oldugu icin
    dogrudan o kismi parantez dengeleyerek cikarip json.loads ediyoruz.
    """
    import json as _json
    from app.scraping_proxy import proxy_get, proxy_enabled

    url = f"https://www.hepsiburada.com/ara?q={urllib.parse.quote_plus(query)}"
    html = None
    try:
        r = requests.get(url, headers=_STD_HEADERS, timeout=6)
        if r.ok and "VERTICALFILTER" in r.text:
            html = r.text
    except Exception:
        html = None
    if not html and proxy_enabled():
        html = proxy_get(url, render_js=False, timeout=8)
        if not html or "VERTICALFILTER" not in html:
            html = proxy_get(url, render_js=True, timeout=12)
    if not html:
        return []

    products = None
    search_pos = 0
    while True:
        idx = html.find("VERTICALFILTER", search_pos)
        if idx == -1:
            break
        search_pos = idx + 1
        state_idx = html.find("'STATE':", idx)
        if state_idx == -1 or state_idx - idx > 500:
            continue
        # 'STATE' degerinin ici bastan sona \" ile kacisli ham metin (disinda
        # sarici tirnak yok). Icerikte bazen gercekten kacisli backslash da
        # var (orn. 15.3\" boyut ifadesi) -- naif \" -> " degisimi bunlari
        # bozuyordu. Tek gecisli, sirali unescape (\\ -> \, \" -> ") dogru
        # sonucu veriyor.
        brace_idx = html.find("{", state_idx)
        data = None
        if brace_idx != -1:
            json_str = _extract_balanced_escaped_json(html, brace_idx)
            if json_str:
                cleaned = re.sub(
                    r'\\\\|\\"',
                    lambda m: "\\" if m.group(0) == "\\\\" else '"',
                    json_str,
                )
                try:
                    data = _json.loads(cleaned)
                except Exception:
                    data = None
        if data is None:
            continue
        prods = (data.get("data") or {}).get("products")
        if prods:
            products = prods
            break
    if not products:
        return []

    results = []
    for p in products[:10]:
        try:
            variants = p.get("variantList") or []
            if not variants:
                continue
            v = variants[0]
            name = v.get("name") or ""
            if not name:
                continue
            listing = v.get("listing") or {}
            price_info = listing.get("priceInfo") or {}
            price = price_info.get("price") or 0
            original = price_info.get("originalPrice")
            slug = (v.get("url") or "").split("?")[0]
            prod_url = f"https://www.hepsiburada.com{slug}" if slug.startswith("/") else (slug or "")
            imgs = v.get("images") or {}
            if isinstance(imgs, dict):
                img = imgs.get("0") or (list(imgs.values())[0] if imgs else "")
            elif isinstance(imgs, list):
                img = imgs[0] if imgs else ""
            else:
                img = ""
            if isinstance(img, dict):
                img = img.get("link") or img.get("url") or ""
            if img and "{size}" in img:
                img = img.replace("{size}", "216x216")
            results.append({
                "title": name, "price": float(price),
                "original_price": float(original) if original and original != price else None,
                "image_url": img, "source": "hepsiburada", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": price == 0},
            })
        except Exception:
            continue
    return results


def search_amazon_tr(query: str) -> list[dict]:
    """Amazon.com.tr arama — HTML parse, geniş katalog."""
    _UA_LIST = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    ]
    import random as _r
    for attempt in range(3):
        try:
            url = f"https://www.amazon.com.tr/s?k={urllib.parse.quote_plus(query)}&language=tr_TR"
            headers = {
                "User-Agent": _r.choice(_UA_LIST),
                "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.7",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "Accept-Encoding": "gzip, deflate, br",
                "DNT": "1",
                "Upgrade-Insecure-Requests": "1",
                "Referer": "https://www.google.com/",
            }
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code == 503:
                continue
            if not r.ok:
                return []
            # Handle meta-refresh redirect
            if 'meta http-equiv="refresh"' in r.text or "meta http-equiv='refresh'" in r.text:
                import re as _re
                m_url = _re.search(r'content=["\'][^"\']*URL=["\']?([^"\'>\s]+)', r.text, _re.IGNORECASE)
                if m_url:
                    redirect_url = m_url.group(1)
                    if redirect_url.startswith('/'):
                        redirect_url = 'https://www.amazon.com.tr' + redirect_url
                    r = requests.get(redirect_url, headers=headers, timeout=10)
                    if not r.ok:
                        continue
            soup = BeautifulSoup(r.text, "html.parser")
            items = soup.select("div[data-component-type='s-search-result']")
            if not items:
                continue
            results = []
            for item in items[:10]:
                # Moda kartlarinda iki h2 var: marka ("Nike") ve urun adi ("Air Max
                # 90 ..."); sadece ilk span alininca baslik "Nike" kaliyor ve urun
                # dogrulanamiyordu. Tum h2 metinleri marka + ad olarak birlestirilir.
                h2_parts: list[str] = []
                for h2 in item.select("h2"):
                    part = h2.get_text(" ", strip=True)
                    if part and part not in h2_parts:
                        h2_parts.append(part)
                name = " ".join(h2_parts)
                if not name:
                    name_el = item.select_one("h2 span")
                    name = name_el.get_text(strip=True) if name_el else ""
                if not name:
                    continue
                # Try .a-offscreen first (most reliable), then .a-price-whole
                price = 0.0
                offscreen = item.select_one(".a-price .a-offscreen")
                if offscreen:
                    raw = offscreen.get_text(strip=True).replace("\xa0", "").replace("TL", "").replace("₺", "").strip()
                    raw = raw.replace(".", "").replace(",", ".")
                    try:
                        price = float(raw)
                    except Exception:
                        pass
                if not price:
                    price_whole = item.select_one(".a-price-whole")
                    price_frac = item.select_one(".a-price-fraction")
                    if price_whole:
                        pw = price_whole.get_text(strip=True).replace(".", "").replace(",", "")
                        pf = price_frac.get_text(strip=True).replace(",", "") if price_frac else "0"
                        try:
                            price = float(f"{pw}.{pf}")
                        except Exception:
                            price = 0.0
                # Build URL from data-asin (more reliable than href which is a tracking link)
                asin = item.get("data-asin", "")
                prod_url = f"https://www.amazon.com.tr/dp/{asin}" if asin else ""
                if not prod_url:
                    link_el = item.select_one("h2 a")
                    href = link_el.get("href", "") if link_el else ""
                    prod_url = f"https://www.amazon.com.tr{href}" if href.startswith("/") else href
                img_el = item.select_one("img.s-image")
                img = img_el.get("src", "") if img_el else ""
                results.append({
                    "title": name, "price": price, "original_price": None,
                    "image_url": img, "source": "amazon", "url": prod_url,
                    "labels": ["Önerilen"], "extra_info": {"out_of_stock": price == 0},
                })
            if results:
                return results
        except Exception:
            pass
    return []


def search_karaca(query: str) -> list[dict]:
    """Karaca — eski /search?q= adresi 404 veriyordu, gerçek arama rotası
    /product/search?q= (anasayfa arama formundan doğrulandı)."""
    return _scrape_jsonld_helper(query, "karaca", "https://www.karaca.com/product/search?q={}", render_js=False, timeout=12)

def search_watsons(query: str) -> list[dict]:
    """Watsons ürün araması — doğrudan istekte 403 (bot koruması) alıyor,
    ScrapingBee render_js=True ile JS render edilmiş sayfa üzerinden dener."""
    return _scrape_jsonld_helper(query, "watsons", "https://www.watsons.com.tr/search?text={}", render_js=True, timeout=15)

def _title_from_slug(url: str) -> str:
    """URL'nin son path segmentindeki tire-ayraçlı slug'ı okunabilir başlığa
    çevirir (ör. '.../maybelline-new-york-lifter-plump-glow-fondoten-116-p-123'
    -> 'Maybelline New York Lifter Plump Glow Fondoten 116')."""
    path = urllib.parse.urlparse(url).path.rstrip("/")
    slug = path.rsplit("/", 1)[-1]
    slug = re.sub(r"-p-\d+$", "", slug)  # sondaki '-p-<id>' ürün id'sini at
    words = [w for w in slug.split("-") if w]
    return " ".join(w.capitalize() for w in words)


def _extract_nextjs_flight_products(
    html: str, source: str, *,
    url_field: str = "shareLink",
    price_fields: tuple[str, ...] = ("discountedPriceLabel", "normalPriceLabel"),
    domain_hint: str = "",
) -> list[dict]:
    """Next.js App Router'ın 'flight' stream formatında (self.__next_f.push(...))
    gömülü ürün verisini çıkarır. JSON-LD ItemList olmayan modern Next.js
    SPA'larda (ör. Gratis) statik HTML'de tam veri bulunur ama standart bir
    <script type="application/json"> içinde değildir.

    Başlık alanı (ör. 'displayName') KULLANILMIYOR: obje sınırları JSON
    parse edilmeden regex ile bulunduğu için komşu ürünün alanına kayıp
    yanlış başlık/fiyat eşleştirmesi (ör. '108' başlıklı üründe '110'
    linkinin fiyatı) riski var. Bunun yerine başlık, HER ZAMAN doğru
    ürüne ait olan URL slug'ından türetilir (bkz. _title_from_slug);
    fiyat için de yalnızca çok dar bir pencere (±350 karakter) kullanılır,
    bulunamazsa o ürün atlanır (yanlış fiyat göstermektense hiç göstermemek
    tercih edilir)."""
    if url_field not in html:
        return []
    text = html.replace('\\"', '"').replace('\\/', '/')
    results: list[dict] = []
    seen: set[str] = set()
    url_pattern = re.compile(rf'"{url_field}"\s*:\s*"(https?://[^"]+)"')
    price_patterns = [re.compile(rf'"{f}"\s*:\s*"([^"]+(?:TL|₺))"') for f in price_fields]
    for m in url_pattern.finditer(text):
        prod_url = m.group(1)
        if domain_hint and domain_hint not in prod_url:
            continue
        if prod_url in seen:
            continue
        title = _title_from_slug(prod_url)
        if len(title) < 3:
            continue
        window = text[max(0, m.start() - 350): min(len(text), m.end() + 350)]
        price = None
        for pp in price_patterns:
            pm = pp.search(window)
            if pm:
                price = parse_price(pm.group(1))
                if price:
                    break
        if not price or price <= 0:
            continue
        seen.add(prod_url)
        results.append({
            "title": title, "price": price, "original_price": None,
            "image_url": "", "source": source, "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            "verified": True,
        })
        if len(results) >= 10:
            break
    return results


def search_gratis(query: str) -> list[dict]:
    """Gratis ürün araması — Next.js App Router SPA, JSON-LD ItemList yok
    ama ürün verisi __next_f flight stream'inde gömülü (bkz.
    _extract_nextjs_flight_products). ScrapingBee/ScrapingDog render_js=True
    gerekiyor."""
    from app.scraping_proxy import proxy_get
    url = f"https://www.gratis.com/search?q={urllib.parse.quote_plus(query)}"
    html = proxy_get(url, render_js=True, timeout=15)
    if not html:
        return []
    return _extract_nextjs_flight_products(
        html, "gratis", domain_hint="gratis.com",
    )

def search_mediamarkt(query: str) -> list[dict]:
    """MediaMarkt Türkiye ürün araması — JSON-LD ItemList."""
    try:
        url = f"https://www.mediamarkt.com.tr/tr/search.html?query={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "{}")
                items = data.get("itemListElement", [])
                if not items:
                    continue
                for item in items[:10]:
                    prod = item.get("item", item)
                    name = prod.get("name", "")
                    if not name:
                        continue
                    offers = prod.get("offers", {})
                    if isinstance(offers, list):
                        offers = offers[0]
                    try:
                        price = float(str(offers.get("price", 0)).replace(",", "."))
                    except Exception:
                        continue
                    if price <= 0:
                        continue
                    prod_url = prod.get("url", "")
                    image = prod.get("image", "")
                    if isinstance(image, list):
                        image = image[0] if image else ""
                    results.append({
                        "title": name, "price": price, "original_price": None,
                        "image_url": image, "source": "mediamarkt", "url": prod_url,
                        "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                    })
                if results:
                    break
            except Exception:
                continue
        return results
    except Exception:
        return []


def search_teknosa(query: str) -> list[dict]:
    """Teknosa ürün araması — JSON-LD ItemList."""
    try:
        url = f"https://www.teknosa.com/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "{}")
                items = data.get("itemListElement", [])
                if not items:
                    continue
                for item in items[:10]:
                    prod = item.get("item", item)
                    name = prod.get("name", "")
                    if not name:
                        continue
                    offers = prod.get("offers", {})
                    if isinstance(offers, list):
                        offers = offers[0]
                    try:
                        price = float(str(offers.get("price", 0)).replace(",", "."))
                    except Exception:
                        continue
                    if price <= 0:
                        continue
                    prod_url = prod.get("url", "")
                    if prod_url and not prod_url.startswith("http"):
                        prod_url = "https://www.teknosa.com" + prod_url
                    image = prod.get("image", "")
                    if isinstance(image, list):
                        image = image[0] if image else ""
                    results.append({
                        "title": name, "price": price, "original_price": None,
                        "image_url": image, "source": "teknosa", "url": prod_url,
                        "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                    })
                if results:
                    break
            except Exception:
                continue
        return results
    except Exception:
        return []


def search_boyner(query: str) -> list[dict]:
    """Boyner ürün araması — JSON-LD + ScrapingBee render_js."""
    return _scrape_jsonld_helper(query, "boyner", "https://www.boyner.com.tr/arama?searchTerm={}", render_js=True, timeout=15)

def search_flo(query: str) -> list[dict]:
    """FLO ürün araması — data-gtm-product JSON attribute."""
    try:
        url = f"https://www.flo.com.tr/search?q={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=10)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product.product-list[data-gtm-product]")[:10]:
            try:
                gtm = json.loads(item.get("data-gtm-product", "{}"))
            except Exception:
                continue
            name = gtm.get("name", "")
            if not name:
                continue
            try:
                price = float(str(gtm.get("price", 0)).replace(",", "."))
            except Exception:
                continue
            if price <= 0:
                continue
            href = gtm.get("url", "")
            prod_url = f"https://www.flo.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("src") or "") if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "flo", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []

def search_decathlon(query: str) -> list[dict]:
    """Decathlon ürün araması — JSON-LD + ScrapingBee render_js."""
    return _scrape_jsonld_helper(query, "decathlon", "https://www.decathlon.com.tr/search?Ntt={}", render_js=True, timeout=15)

def search_lcwaikiki(query: str) -> list[dict]:
    """
    LC Waikiki ürün araması — gerçek veri kaynağı: HTML'e SSR ile gömülü
    "var catalogModel = {...}" script bloğu (2026-07 itibarıyla doğrulandı;
    eski /tr-TR/TR/search/index.aspx yolu artık ana sayfaya düşüyor).
    """
    import json as _json
    from app.scraping_proxy import proxy_get, proxy_enabled

    url = f"https://www.lcw.com/arama?q={urllib.parse.quote_plus(query)}"
    html = None
    if proxy_enabled():
        html = proxy_get(url, render_js=False, timeout=12)
    if not html:
        try:
            r = requests.get(url, headers=_STD_HEADERS, timeout=8)
            html = r.text if r.ok else None
        except Exception:
            return []
    if not html:
        return []

    m = re.search(r'var\s+catalogModel\s*=\s*(\{.+?\})\s*;\s*(?:var|\n\s*</script>)', html, re.DOTALL)
    if not m:
        return []
    try:
        state = _json.loads(m.group(1))
    except Exception:
        return []

    items = ((state.get("CatalogList") or {}).get("Items")) or []
    results = []
    for p in items[:10]:
        name = p.get("ProductDescription") or ""
        if not name:
            continue
        price = p.get("PriceValue") or 0
        old_price = p.get("MinOldPrice") or p.get("MaxCurrentPrice")
        slug = p.get("ModelUrl") or ""
        prod_url = f"https://www.lcw.com{slug}" if slug.startswith("/") else ""
        imgs = p.get("OptionImageUrlList") or []
        img = imgs[0] if imgs else ""
        results.append({
            "title": name, "price": float(price),
            "original_price": float(old_price) if old_price and old_price != price else None,
            "image_url": img, "source": "lcwaikiki", "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": price == 0},
        })
    return results


def search_mavi(query: str) -> list[dict]:
    """
    Mavi ürün araması — gerçek veri kaynağı: sayfadaki application/ld+json
    script'i, mainEntity.offers['@graph'].itemListElement (2026-07 itibarıyla
    doğrulandı; eski /search?q= yolu artık /search/?text= olarak çalışıyor).
    """
    import json as _json
    from app.scraping_proxy import proxy_get, proxy_enabled

    url = f"https://www.mavi.com/search/?text={urllib.parse.quote_plus(query)}"
    html = None
    if proxy_enabled():
        html = proxy_get(url, render_js=False, timeout=12)
    if not html:
        try:
            r = requests.get(url, headers=_STD_HEADERS, timeout=8)
            html = r.text if r.ok else None
        except Exception:
            return []
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    items = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = _json.loads(script.string or "{}")
            graph = ((data.get("mainEntity") or {}).get("offers") or {}).get("@graph") or {}
            elems = graph.get("itemListElement") or []
            if elems:
                items = elems
                break
        except Exception:
            continue
    if not items:
        return []

    results = []
    for elem in items[:10]:
        p = elem.get("item") or {}
        name = p.get("name") or ""
        if not name:
            continue
        offers = p.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        try:
            price = float(offers.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        prod_url = offers.get("url") or ""
        img = p.get("image") or ""
        if isinstance(img, list):
            img = img[0] if img else ""
        results.append({
            "title": name, "price": price, "original_price": None,
            "image_url": img, "source": "mavi", "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
        })
    return results

def search_zara(query: str) -> list[dict]:
    """Zara — URL doğru, eski selector'lar sitenin güncel yapısıyla
    eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "zara", "https://www.zara.com/tr/tr/search?searchTerm={}", render_js=False, timeout=12)


def search_bim(query: str) -> list[dict]:
    """BIM ürün araması."""
    try:
        url = f"https://www.bim.com.tr/search.aspx?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, .item, [class*='product-card']")[:10]:
            name_el = item.select_one(".product-name, .item-name, h3, h4, [class*='name']")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price, .item-price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href","") if link_el else ""
            prod_url = f"https://www.bim.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src","")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "bim", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_rossmann(query: str) -> list[dict]:
    """Rossmann ürün araması — doğru arama URL'si catalogsearch/result/
    (eski /ara?q= adresi 404 veriyordu). Sayfa klasik sunucu taraflı Magento
    değil, fiyatlar Alpine.js ile istemci tarafında dolduruluyor (statik
    HTML'de JSON-LD ItemList yok) -- render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "rossmann", "https://www.rossmann.com.tr/catalogsearch/result/?q={}", render_js=True, timeout=15)

def search_supplementler(query: str) -> list[dict]:
    """Supplementler.com — sunucu tarafı ürün kartları (.product-wrapper);
    ad/fiyat/link data-* özniteliklerinde. Eski sezgisel tarayıcı yalnızca
    doğrulanmamış (gösterilmeyen) sonuç üretiyordu."""
    try:
        url = f"https://www.supplementler.com/search/?q={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=10)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for card in soup.select(".product-wrapper")[:15]:
            a = card.select_one("a.product-name")
            if not a:
                continue
            name = " ".join((a.get("data-name") or a.get_text(" ", strip=True)).split())
            price_el = card.select_one(".product-price-productbox")
            price = parse_price(a.get("data-price") or "") or (
                parse_price(price_el.get_text(" ", strip=True).replace("SEPETE EKLE", "")) if price_el else None)
            if not name or not price:
                continue
            href = a.get("href", "")
            img_el = card.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src") or "") if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img if img.startswith("http") else "",
                "source": "supplementler",
                "url": urllib.parse.urljoin("https://www.supplementler.com", href),
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_englishhome(query: str) -> list[dict]:
    """English Home — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu."""
    return _scrape_jsonld_helper(query, "englishhome", "https://www.englishhome.com/?q={}", render_js=False, timeout=12)


def search_a101(query: str) -> list[dict]:
    """
    A101 ürün araması — DOM tabanlı (2026-07 itibarıyla doğrulandı).
    URL: /arama?k= (eski ?q= geçersiz). JSON-LD/__NEXT_DATA__ yok, ürün
    kartları .dashboard-product-container, fiyat "₺" ile başlıyor,
    indirimli üründe eski fiyat "line-through" class'ıyla ayırt ediliyor.
    """
    from app.scraping_proxy import proxy_get, proxy_enabled

    url = f"https://www.a101.com.tr/arama?k={urllib.parse.quote_plus(query)}"
    html = None
    if proxy_enabled():
        # A101 ürün listesini tamamen client-side render ediyor (statik HTML'de
        # kart yok) — render_js=True şart, yoksa 0 sonuç döner.
        html = proxy_get(url, render_js=True, timeout=20)
    if not html:
        try:
            r = requests.get(url, headers=_STD_HEADERS, timeout=8)
            html = r.text if r.ok else None
        except Exception:
            return []
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    results = []
    for card in soup.select(".dashboard-product-container")[:10]:
        name_el = card.select_one("h3")
        name = name_el.get_text(strip=True) if name_el else ""
        if not name:
            continue
        price_spans = [s for s in card.find_all("span") if "₺" in s.get_text()]
        if not price_spans:
            continue
        current_el = next((s for s in price_spans if "line-through" not in (s.get("class") or [])), price_spans[-1])
        original_el = next((s for s in price_spans if "line-through" in (s.get("class") or [])), None)
        price = parse_price(current_el.get_text(strip=True))
        original = parse_price(original_el.get_text(strip=True)) if original_el else None
        if not price or price <= 0:
            continue
        link_el = card.find_parent("a") or card.select_one("a[href]")
        href = link_el.get("href", "") if link_el else ""
        prod_url = f"https://www.a101.com.tr{href}" if href.startswith("/") else href
        img_el = card.select_one("img")
        img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
        results.append({
            "title": name, "price": price,
            "original_price": original if original and original != price else None,
            "image_url": img, "source": "a101", "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
        })
    return results


def search_sokmarket(query: str) -> list[dict]:
    """
    ŞOK Market ürün araması — DOM tabanlı (2026-07 itibarıyla doğrulandı).
    URL zaten doğruydu (/arama?q=), sadece selector'lar CSS Modules ile
    değişmiş (kısmi class eşleşmesiyle stabil: CProductCard-module_*,
    CPriceBox-module_*). İçerik SSR, render_js gerekmiyor.
    """
    try:
        url = f"https://www.sokmarket.com.tr/arama?q={urllib.parse.quote_plus(query)}"
        html = None
        try:
            from app.scraping_proxy import proxy_get, proxy_enabled
            if proxy_enabled():
                # Vercel'in ust taramada uyguladigi 7s'lik sinirdan once bitmesi
                # sart -- yoksa istek gonderilmeden container donduruluyor.
                html = proxy_get(url, render_js=False, timeout=5)
        except Exception:
            html = None
        if not html:
            r = requests.get(url, headers=_STD_HEADERS, timeout=8)
            html = r.text if r.ok else None
        if not html:
            return []
        soup = BeautifulSoup(html, "html.parser")
        results = []
        for item in soup.select("[class*='CProductCard-module_productCardWrapper']")[:10]:
            name_el = item.select_one("[class*='CProductCard-module_title']")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            # 2026-12: fiyat artik CPriceBox-module_discountedLabel /
            # data-testid="discountedPrice" icinde (eski ..._price sinifi yok).
            price_el = item.select_one(
                "[data-testid='discountedPrice'], [class*='CPriceBox-module_discountedLabel'], "
                "[class*='CPriceBox-module_price']"
            )
            if not price_el:
                continue
            price = parse_price(price_el.get_text(strip=True))
            if not price or price <= 0:
                continue
            link_el = item.select_one("a[href]") or item.find_parent("a")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.sokmarket.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "sokmarket", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_temu(query: str) -> list[dict]:
    """temu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "temu", "https://www.temu.com/tr/search_result.html?search_key={}", render_js=False, timeout=12)


def search_pazarama(query: str) -> list[dict]:
    """Pazarama ürün araması — SSR ürün kartları (2026-12 doğrulandı).

    Eski /search?q= yolu 404 dönüyordu; arama /arama?q= altında ve kartlar
    data-testid="product-card-title" / "base-product-card-price-container"
    ile işaretli (JS render gerekmiyor)."""
    try:
        url = f"https://www.pazarama.com/arama?q={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=10)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for card in soup.select("div.product-card")[:12]:
            title_el = card.select_one("[data-testid='product-card-title']")
            name = title_el.get_text(" ", strip=True) if title_el else ""
            if not name:
                continue
            price_box = card.select_one("[data-testid='base-product-card-price-container']")
            if not price_box:
                continue
            prices = [parse_price(m) for m in re.findall(r"\d[\d.]*(?:,\d{1,2})?\s*TL", price_box.get_text(" ", strip=True))]
            prices = [p for p in prices if p and p > 0]
            if not prices:
                continue
            price = min(prices)
            original = max(prices) if max(prices) > price else None
            link_el = card.select_one("a[href]")
            href = (link_el.get("href") or "") if link_el else ""
            prod_url = f"https://www.pazarama.com{href}" if href.startswith("/") else href
            img_el = card.select_one("img")
            img = ""
            if img_el:
                img = img_el.get("data-src") or img_el.get("src") or ""
                if img.startswith("data:"):
                    img = ""
            results.append({
                "title": name, "price": price, "original_price": original,
                "image_url": img, "source": "pazarama", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
            if len(results) >= 10:
                break
        return results
    except Exception:
        return []


def search_ciceksepeti(query: str) -> list[dict]:
    try:
        url = f"https://www.ciceksepeti.com/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='product-name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href","") if link_el else ""
            prod_url = f"https://www.ciceksepeti.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src","")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "ciceksepeti", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_xiaomi(query: str) -> list[dict]:
    """xiaomi — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "xiaomi", "https://www.mi.com/tr/search/?keyword={}", render_js=True, timeout=15)


def search_huawei(query: str) -> list[dict]:
    """huawei — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "huawei", "https://consumer.huawei.com/tr/search/?keywords={}", render_js=True, timeout=15)


def search_hp(query: str) -> list[dict]:
    """hp — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "hp", "https://www.hp.com/tr-tr/search/results.html?query={}", render_js=True, timeout=15)


def search_lenovo(query: str) -> list[dict]:
    """lenovo — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "lenovo", "https://www.lenovo.com/tr/tr/search?q={}", render_js=True, timeout=15)


def search_evkur(query: str) -> list[dict]:
    try:
        url = f"https://www.evkur.com.tr/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], .urun")[:10]:
            name_el = item.select_one(".product-name, [class*='name'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href","") if link_el else ""
            prod_url = f"https://www.evkur.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src","")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "evkur", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_penti(query: str) -> list[dict]:
    """penti — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "penti", "https://www.penti.com/tr/search?q={}", render_js=True, timeout=15)


def search_colins(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "colins", "https://www.colins.com.tr/search?q={}", render_js=False, timeout=12)

def search_twist(query: str) -> list[dict]:
    """Twist — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "twist", "https://www.twist.com.tr/?s={}", render_js=True, timeout=15)


def search_ltb(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "ltb", "https://www.ltb.com.tr/search?q={}", render_js=False, timeout=12)

def search_modanisa(query: str) -> list[dict]:
    """Modanisa — URL doğru, eski selector'lar sitenin güncel yapısıyla
    eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "modanisa", "https://www.modanisa.com/search?q={}", render_js=False, timeout=12)


def search_nike(query: str) -> list[dict]:
    try:
        url = f"https://www.nike.com/tr/w?q={urllib.parse.quote_plus(query)}&vst={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select("[class*='product-card'], [class*='ProductCard'], .product-card")[:10]:
            name_el = item.select_one("[class*='product-title'], [class*='title'], [class*='subtitle'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price']")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href","") if link_el else ""
            prod_url = f"https://www.nike.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src","")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "nike", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_puma(query: str) -> list[dict]:
    """Puma — eski URL (/tr/tr/search) 404 veriyordu, gerçek arama rotası
    /search?q=. Yine de yeterli statik ürün verisi yok, render_js=True."""
    return _scrape_jsonld_helper(query, "puma", "https://tr.puma.com/search?q={}", render_js=True, timeout=15)

def search_newbalance(query: str) -> list[dict]:
    """New Balance — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "newbalance", "https://www.newbalance.com.tr/?s={}", render_js=True, timeout=15)


def search_sportive(query: str) -> list[dict]:
    """Sportive — eski /search?q= 404 veriyordu, gerçek arama rotası
    /arama?q= (15 gerçek fiyat bulundu)."""
    return _scrape_jsonld_helper(query, "sportive", "https://www.sportive.com.tr/arama?q={}", render_js=False, timeout=12)

def search_flormar(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "flormar", "https://www.flormar.com.tr/arama?q={}", render_js=False, timeout=12)

def search_goldenrose(query: str) -> list[dict]:
    """Golden Rose — www.goldenrose.com.tr sadece tanıtım sitesi, asıl
    mağaza shop.goldenrose.com.tr'de (meta-refresh ile yönlendiriyordu,
    eski kod yanlış domain'i kullanıyordu). Vue.js tabanlı dinamik arama
    (dynamic-search) kullandığı için render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "goldenrose", "https://shop.goldenrose.com.tr/arama?q={}", render_js=True, timeout=15)


def search_istikbal(query: str) -> list[dict]:
    """İstikbal — CSS class'ları (.product-item vb.) sitenin güncel yapısıyla
    artık eşleşmiyordu (0 sonuç). Ürün verisi ld+json'da değil, her ürün
    kartındaki data-prd-ga4-config attribute'unda JSON olarak duruyor
    (name/price/slug) — buradan okunacak şekilde güncellendi."""
    try:
        url = f"https://www.istikbal.com.tr/ara?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select("[data-prd-ga4-config]")[:10]:
            try:
                cfg = json.loads(item.get("data-prd-ga4-config") or "{}")
            except Exception:
                continue
            name = cfg.get("name", "")
            if not name:
                continue
            try:
                price = float(cfg.get("price", 0))
            except Exception:
                continue
            if price <= 0:
                continue
            slug = cfg.get("slug", "")
            prod_url = f"https://www.istikbal.com.tr/urun/{slug}" if slug else ""
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "istikbal", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                "verified": True,  # data-prd-ga4-config -- magazanin kendi yapilandirilmis verisi
            })
        return results
    except Exception:
        return []


def search_bellona(query: str) -> list[dict]:
    """bellona — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "bellona", "https://www.bellona.com.tr/ara?q={}", render_js=False, timeout=12)


def search_madamecoco(query: str) -> list[dict]:
    """Madame Coco — eski URL (/?q=) ana sayfaya düşüyordu, gerçek arama
    rotası /list?q= ama sonuçlar istemci tarafında render ediliyor
    (statik HTML'deki TL eşleşmeleri gerçek ürün değil, gömülü JS config).
    render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "madamecoco", "https://www.madamecoco.com/list?q={}", render_js=True, timeout=15)


def search_korkmaz(query: str) -> list[dict]:
    """Korkmaz — statik HTML'de arama formu/sonucu bulunamadı (JS-render
    edilen bir SPA olabilir), ScrapingBee render_js=True ile dener."""
    try:
        return _scrape_jsonld_itemlist(
            f"https://www.korkmaz.com.tr/search?q={urllib.parse.quote_plus(query)}",
            "korkmaz", render_js=True, timeout=15
        )
    except Exception:
        return []


def search_kitapyurdu(query: str) -> list[dict]:
    """KitapYurdu ürün araması — .ky-product HTML selector."""
    try:
        url = f"https://www.kitapyurdu.com/index.php?route=product/search&filter_name={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=10)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".ky-product")[:10]:
            name_el = item.select_one(".ky-product-title")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_els = item.select("[class*=price]")
            price = None
            for pel in price_els:
                try:
                    v = parse_price(pel.get_text(" ", strip=True)) or 0.0
                    if v > 0:
                        price = v
                        break
                except Exception:
                    continue
            if not price:
                continue
            link_el = item.select_one("a[href]")
            prod_url = link_el.get("href", "") if link_el else ""
            img_el = item.select_one("img")
            img = (img_el.get("src") or "") if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "kitapyurdu", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []

def search_dr(query: str) -> list[dict]:
    """D&R ürün araması — data-gtm attribute JSON."""
    try:
        url = f"https://www.dr.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select("[data-gtm-product], .product-card[data-gtm]")[:20]:
            try:
                gtm = json.loads(item.get("data-gtm", "{}"))
            except Exception:
                continue
            name = gtm.get("item_name", gtm.get("name", ""))
            if not name:
                continue
            try:
                price = float(str(gtm.get("price", 0)).replace(",", "."))
            except Exception:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.dr.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "dr", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
            if len(results) >= 10:
                break
        return results
    except Exception:
        return []


def search_idefix(query: str) -> list[dict]:
    """Idefix — statik HTML'de gerçek fiyat var ama JSON-LD/sezgisel
    tarayıcı yakalayamıyor, render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "idefix", "https://www.idefix.com/Search?q={}", render_js=True, timeout=15)

def search_bebek(query: str) -> list[dict]:
    """bebek.com — Next.js App Router, statik HTML'de ürün/fiyat yok
    (istemci tarafında render ediliyor), ScrapingBee render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "bebek", "https://www.bebek.com/arama?q={}", render_js=True, timeout=15)


def search_ebebek(query: str) -> list[dict]:
    """e-bebek ürün araması — JSON-LD ItemList."""
    try:
        url = f"https://www.ebebek.com/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "{}")
                items = data.get("itemListElement", [])
                if not items:
                    continue
                for item in items[:10]:
                    prod = item.get("item", item)
                    name = prod.get("name", "")
                    if not name:
                        continue
                    offers = prod.get("offers", {})
                    if isinstance(offers, list):
                        offers = offers[0]
                    try:
                        price = float(str(offers.get("price", 0)).replace(",", "."))
                    except Exception:
                        continue
                    if price <= 0:
                        continue
                    prod_url = prod.get("url", "")
                    image = prod.get("image", "")
                    if isinstance(image, list):
                        image = image[0] if image else ""
                    results.append({
                        "title": name, "price": price, "original_price": None,
                        "image_url": image, "source": "ebebek", "url": prod_url,
                        "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                    })
                if results:
                    break
            except Exception:
                continue
        return results
    except Exception:
        return []


def search_toyzz(query: str) -> list[dict]:
    """Toyzz Shop — statik HTML'de fiyat yok (no-cache başlıkları ve boş
    yapı JS-render edildiğini gösteriyor), ScrapingBee render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "toyzz", "https://www.toyzzshop.com/arama?q={}", render_js=True, timeout=15)


# EV ALETLERİ & MUTFAK
def search_tefal(query: str) -> list[dict]:
    """Tefal — URL doğru, eski selector'lar sitenin güncel yapısıyla
    eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "tefal", "https://www.tefal.com.tr/?s={}", render_js=False, timeout=12)


def search_arnica(query: str) -> list[dict]:
    try:
        url = f"https://www.arnica.com.tr/?s={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product, .product-item, [class*='product']")[:10]:
            name_el = item.select_one("[class*='title'], [class*='name'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price']")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.arnica.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "arnica", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_arzum(query: str) -> list[dict]:
    """arzum — eski URL (/?s=) genel WordPress arama sayfasina dusuyordu,
    ld+json yok. Gercek arama sayfasi /arama?q= duzgun Product/Offer
    JSON-LD donduruyor (2026-07-16'da dogrulandi)."""
    return _scrape_jsonld_helper(query, "arzum", "https://www.arzum.com.tr/arama?q={}", render_js=False, timeout=12)


def search_schafer(query: str) -> list[dict]:
    """schafer — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "schafer", "https://www.schafer.com.tr/search?q={}", render_js=False, timeout=12)


def search_fakir(query: str) -> list[dict]:
    try:
        url = f"https://www.fakir.com.tr/?s={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product, .product-item, [class*='product']")[:10]:
            name_el = item.select_one("[class*='title'], [class*='name'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price']")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.fakir.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "fakir", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_bosch(query: str) -> list[dict]:
    """Bosch Home — eski kod yanlış domain kullanıyordu (bosch-home.com
    global sitesi .tr'ye 404 veriyor), gerçek Türkiye sitesi
    bosch-home.com.tr. Statik HTML'de arama sonucu bulunamadığından
    render_js=True ile dener."""
    try:
        return _scrape_jsonld_itemlist(
            f"https://www.bosch-home.com.tr/arama?q={urllib.parse.quote_plus(query)}",
            "bosch", render_js=True, timeout=15
        )
    except Exception:
        return []


# MOBİLYA & EV DEKOR
def search_evidea(query: str) -> list[dict]:
    try:
        url = f"https://www.evidea.com/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        # Evidea araması gevşek eşleşiyor (koltuk → halı/koltuk yıkama makinesi);
        # tüm sorgu kelimeleri başlıkta geçmeli (TR karakterler normalize edilir)
        _tr = str.maketrans("şğıöüçâî", "sgioucai")
        query_words = {w for w in re.findall(r"\w+", query.lower().translate(_tr)) if len(w) > 2}
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            title_words = set(re.findall(r"\w+", name.lower().translate(_tr)))
            if query_words and not query_words.issubset(title_words):
                continue
            # Fiyat düğümü indirim yüzdesi + eski + yeni fiyatı birlikte
            # içeriyor; yalnızca güncel fiyat düğümünü oku (eskiden hepsi
            # birleşip "1.019.991.799 ₺" oluyordu).
            price_el = item.select_one(".price__new") or item.select_one("[class*='price']")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if not price or price <= 0:
                continue
            old_el = item.select_one(".price__old")
            original_price = parse_price(old_el.get_text(" ", strip=True)) if old_el else None
            if original_price and original_price <= price:
                original_price = None
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.evidea.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": original_price,
                "image_url": img, "source": "evidea", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_vivense(query: str) -> list[dict]:
    """Vivense ürün araması — data-product-name/price attribute."""
    try:
        # 2026-12: /ara?q= kategori sayfasina yonleniyor ve urun kartlari
        # gelmiyordu; arama yolu /arama?q= (data-product-* attribute'lari ayni).
        url = f"https://www.vivense.com/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select("[data-product-name][data-product-price]")[:10]:
            name = item.get("data-product-name", "")
            if not name:
                continue
            try:
                price = float(str(item.get("data-product-price", "0")).replace(",", "."))
            except Exception:
                continue
            if price <= 0:
                continue
            href = item.get("data-url", "")
            prod_url = f"https://www.vivense.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "vivense", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_kelebek(query: str) -> list[dict]:
    """kelebek — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "kelebek", "https://www.kelebek.com/arama?q={}", render_js=False, timeout=12)


def search_dogtas(query: str) -> list[dict]:
    """Doğtaş — eski /?s= adresi neredeyse boş dönüyordu, gerçek arama
    rotası /arama?q= (statik HTML'de 60+ gerçek fiyat bulundu)."""
    return _scrape_jsonld_helper(query, "dogtas", "https://www.dogtas.com/arama?q={}", render_js=False, timeout=12)


# YAPI MARKET
def search_bauhaus(query: str) -> list[dict]:
    """Bauhaus — doğrudan istekte 403 (bot koruması) alıyor,
    ScrapingBee render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "bauhaus", "https://www.bauhaus.com.tr/search?q={}", render_js=True, timeout=15)


# PET
def search_petlebi(query: str) -> list[dict]:
    """Petlebi — eski /search?q= yeterli veri döndürmüyordu (site canlı
    bir öneri API'sine sahip ama arama sayfası JS-render), gerçek arama
    parametresi query'e düzeltildi + render_js=True."""
    return _scrape_jsonld_helper(query, "petlebi", "https://www.petlebi.com/search?query={}", render_js=True, timeout=15)


# SUPPLEMENT EK
def search_proteinocean(query: str) -> list[dict]:
    """proteinocean — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "proteinocean", "https://www.proteinocean.com/search?q={}", render_js=False, timeout=12)


def search_bigjoy(query: str) -> list[dict]:
    """bigjoy — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "bigjoy", "https://www.bigjoy.com.tr/search?q={}", render_js=False, timeout=12)


def search_runnutrition(query: str) -> list[dict]:
    """Run Nutrition — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "runnutrition", "https://www.runnutrition.com.tr/search?q={}", render_js=False, timeout=12)


# MODA EK
def search_pierrecardin(query: str) -> list[dict]:
    try:
        url = f"https://www.pierrecardin.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price']")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.pierrecardin.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "pierrecardin", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


# TEKNOLOJİ EK
def search_vatanbilgisayar(query: str) -> list[dict]:
    """vatanbilgisayar — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    # 2026-12: /?s= ana sayfayi donduruyordu (her sorguda ayni alakasiz
    # "iPhone ..." karti). Gercek arama /arama/{sorgu}/ altinda, SSR kartlar.
    try:
        url = f"https://www.vatanbilgisayar.com/arama/{urllib.parse.quote(query.strip())}/"
        r = requests.get(url, headers=_STD_HEADERS, timeout=10)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.content, "html.parser")
        results = []
        for card in soup.select("div.product-list.product-list--list-page")[:12]:
            name_el = card.select_one(".product-list__product-name h3, .product-list__product-name")
            name = name_el.get_text(" ", strip=True) if name_el else ""
            if not name:
                continue
            price_el = card.select_one(".product-list__price")
            price = parse_price((price_el.get_text(strip=True) + " TL") if price_el else "")
            if not price or price <= 0:
                continue
            link_el = card.select_one("a.product-list-link[href]") or card.select_one("a[href]")
            href = (link_el.get("href") or "") if link_el else ""
            prod_url = f"https://www.vatanbilgisayar.com{href}" if href.startswith("/") else href
            img_el = card.select_one("img[data-src]") or card.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src") or "") if img_el else ""
            if "placeHolder" in img:
                img = ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "vatanbilgisayar", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
            if len(results) >= 10:
                break
        return results
    except Exception:
        return []


def search_itopya(query: str) -> list[dict]:
    """itopya — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "itopya", "https://www.itopya.com/?s={}", render_js=False, timeout=12)


def search_casper(query: str) -> list[dict]:
    """Casper — .v-product-card kartları; ürün verisi data-product JSON'unda
    (eski sezgisel tarayıcı "6 taksit" rozetini başlık sanıyordu)."""
    try:
        url = f"https://www.casper.com.tr/arama?q={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=10)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for card in soup.select(".v-product-card")[:15]:
            title_el = card.select_one(".v-title")
            code_el = card.select_one(".v-code")
            parts = [li.get_text(" ", strip=True) for li in card.select(".v-part-list li")[:4]]
            base = title_el.get_text(" ", strip=True) if title_el else ""
            if not base:
                continue
            spec = ", ".join(p for p in parts if p)
            name = " ".join(f"{base} {code_el.get_text(strip=True) if code_el else ''}".split())
            if spec:
                name = f"{name} ({spec})"
            price = parse_price(card.get("data-price") or "")
            if price:
                price = round(price, 2)
            if not price:
                pe = card.select_one(".v-product-campaign-price, .v-product-price")
                price = parse_price(pe.get_text(" ", strip=True)) if pe else None
            if not price:
                continue
            link = card.select_one("a[href*='-p-']")
            img_el = card.select_one("img.product-image")
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": (img_el.get("src") or "") if img_el else "",
                "source": "casper",
                "url": urllib.parse.urljoin("https://www.casper.com.tr", link.get("href", "")) if link else url,
                "labels": ["Önerilen"],
                "extra_info": {"out_of_stock": card.get("data-sellable") == "0"},
            })
        return results
    except Exception:
        return []


# KİTAP EK
def search_remzi(query: str) -> list[dict]:
    """Remzikitabevi ürün araması — JSON-LD + ScrapingBee render_js."""
    return _scrape_jsonld_helper(query, "remzi", "https://www.remzi.com/arama?q={}", render_js=False, timeout=12)

def search_tazedirekt(query: str) -> list[dict]:
    """Tazedirekt — JS-SPA arama rotası (/arama?q=) üzerinden ScrapingBee
    render_js=True ile yüklenip fe-product-card yapılarından ayıklanır.
    """
    from app.scraping_proxy import proxy_get, proxy_enabled
    url = f"https://www.tazedirekt.com/arama?q={urllib.parse.quote_plus(query)}"
    html = None
    if proxy_enabled():
        html = proxy_get(url, render_js=True, timeout=20)
    if not html:
        try:
            r = requests.get(url, headers=_STD_HEADERS, timeout=12)
            html = r.text if r.ok else None
        except Exception:
            return []
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    results = []
    product_cards = soup.find_all("fe-product-card")
    for card in product_cards[:10]:
        name_el = card.select_one("fe-product-name a")
        name = name_el.get_text(strip=True) if name_el else ""
        if not name:
            continue

        href = name_el.get("href", "") if name_el else ""
        prod_url = f"https://www.tazedirekt.com{href}" if href.startswith("/") else href

        price_el = card.select_one("fe-product-price")
        price = 0.0
        if price_el:
            price_text = price_el.get_text(strip=True)
            price_match = re.search(r"(\d+(?:[.,]\d+)?)", price_text)
            if price_match:
                try:
                    price = float(price_match.group(1).replace(",", "."))
                except ValueError:
                    continue
        if price <= 0:
            continue

        img_el = card.select_one("fe-product-image img")
        img = (img_el.get("src") or img_el.get("data-src") or "") if img_el else ""

        results.append({
            "title": name,
            "price": price,
            "original_price": None,
            "image_url": img,
            "source": "tazedirekt",
            "url": prod_url,
            "labels": ["Önerilen"],
            "extra_info": {"out_of_stock": False},
            "verified": True
        })
    return results


def search_bizimtoptan(query: str) -> list[dict]:
    """Bizim Toptan — URL doğru (/search?q=, form action'ından doğrulandı),
    eski selector'lar sitenin güncel yapısıyla eşleşmiyordu."""
    return _scrape_jsonld_helper(query, "bizimtoptan", "https://www.bizimtoptan.com.tr/search?q={}", render_js=False, timeout=12)


def search_tarimkredi(query: str) -> list[dict]:
    try:
        url = f"https://www.tarimkredi.org.tr/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], .urun")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price']")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.tarimkredi.org.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "tarimkredi", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


# ScrapingBee-gated
def search_defacto(query: str) -> list[dict]:
    """
    Defacto ürün araması — DOM tabanlı (2026-07 itibarıyla doğrulandı).
    JSON-LD'de ürün listesi yok (bozuk/çoklu-obje script + sadece BreadcrumbList),
    ürün kartları .catalog-products__item olarak sunucu tarafında render ediliyor.
    URL: /arama (eski /search artık kategori sayfasına yönlendiriyor).
    """
    from app.scraping_proxy import proxy_get, proxy_enabled

    url = f"https://www.defacto.com.tr/arama?q={urllib.parse.quote_plus(query)}"
    html = None
    if proxy_enabled():
        html = proxy_get(url, render_js=False, timeout=12)
    if not html:
        try:
            r = requests.get(url, headers=_STD_HEADERS, timeout=8)
            html = r.text if r.ok else None
        except Exception:
            return []
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    results = []
    for card in soup.select(".catalog-products__item")[:10]:
        name_el = card.select_one(".product-card__title")
        name = name_el.get_text(strip=True) if name_el else ""
        if not name:
            continue
        discounted_el = card.select_one(".campaing-base-price")
        base_els = card.select(".base-price")
        if discounted_el:
            price = parse_price(discounted_el.get_text(strip=True))
            original_els = [e for e in base_els if e is not discounted_el]
            original = parse_price(original_els[0].get_text(strip=True)) if original_els else None
        else:
            price = parse_price(base_els[0].get_text(strip=True)) if base_els else None
            original = None
        if not price or price <= 0:
            continue
        link_el = card.select_one("a[href]")
        href = link_el.get("href", "") if link_el else ""
        prod_url = f"https://www.defacto.com.tr{href}" if href.startswith("/") else href
        img_el = card.select_one("img")
        img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
        results.append({
            "title": name, "price": price,
            "original_price": original if original and original != price else None,
            "image_url": img, "source": "defacto", "url": prod_url,
            "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
        })
    return results

def search_kutahyaporselen(query: str) -> list[dict]:
    try:
        url = f"https://www.kutahyaporselen.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.kutahyaporselen.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "kutahyaporselen", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_beymen(query: str) -> list[dict]:
    """beymen — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "beymen", "https://www.beymen.com/tr/search?q={}", render_js=False, timeout=12)


def search_vakko(query: str) -> list[dict]:
    """Vakko — statik HTML'de yeterli ürün verisi bulunamadı (küçük
    yanıt, JS-SPA), ScrapingBee render_js=True ile dener."""
    try:
        return _scrape_jsonld_itemlist(
            f"https://www.vakko.com/search?q={urllib.parse.quote_plus(query)}",
            "vakko", render_js=True, timeout=15
        )
    except Exception:
        return []


def search_network(query: str) -> list[dict]:
    try:
        url = f"https://www.network.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.network.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "network", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_philips(query: str) -> list[dict]:
    """Philips TR — statik HTML'deki TL eşleşmeleri gerçek ürün değil
    (gömülü meta config), kurumsal site istemci tarafında render ediliyor.
    render_js=True gerekiyor."""
    try:
        return _scrape_jsonld_itemlist(
            f"https://www.philips.com.tr/?s={urllib.parse.quote_plus(query)}",
            "philips", render_js=True, timeout=15
        )
    except Exception:
        return []


def search_farmasi(query: str) -> list[dict]:
    """Farmasi — Next.js sayfası ama arama sonuçları sunucu tarafında
    render edilmiyor (pageProps boş, client-side fetch ile geliyor).
    ScrapingBee render_js=True ile JS çalıştırılmış hali üzerinden dener."""
    return _scrape_jsonld_helper(query, "farmasi", "https://www.farmasi.com.tr/search?q={}", render_js=True, timeout=15)


def search_dsmart(query: str) -> list[dict]:
    """dsmart — statik HTML'de yeterli ürün verisi bulunamadı (küçük sayfa,
    muhtemelen JS-SPA), ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "dsmart", "https://www.dsmart.com.tr/search?q={}", render_js=True, timeout=15)


def search_miniso(query: str) -> list[dict]:
    try:
        url = f"https://www.miniso.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.miniso.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "miniso", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_action(query: str) -> list[dict]:
    try:
        url = f"https://www.action.com/tr-tr/arama/?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select("[class*='product-card'], .product-item, [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='product-title'], [class*='title'], [class*='name'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.action.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "action", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_turkcell(query: str) -> list[dict]:
    """turkcell — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "turkcell", "https://www.turkcell.com.tr/cihazlar?q={}", render_js=False, timeout=12)


def search_hopi(query: str) -> list[dict]:
    try:
        url = f"https://www.hopi.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.hopi.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "hopi", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_pandora(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "pandora", "https://tr.pandora.net/search?q={}", render_js=True, timeout=15)

def search_altinyildiz(query: str) -> list[dict]:
    """Altınyıldız Classics — URL doğru, eski selector'lar sitenin güncel
    yapısıyla eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    try:
        return _scrape_jsonld_itemlist(
            f"https://www.altinyildizclassics.com/search?q={urllib.parse.quote_plus(query)}",
            "altinyildiz", render_js=False, timeout=12
        )
    except Exception:
        return []


def search_derimod(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "derimod", "https://www.derimod.com.tr/search?q={}", render_js=True, timeout=15)

def search_lescon(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "lescon", "https://www.lescon.com.tr/search?q={}", render_js=True, timeout=15)

def search_namet(query: str) -> list[dict]:
    try:
        url = f"https://www.namet.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], .product")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.namet.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "namet", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_dardanel(query: str) -> list[dict]:
    try:
        url = f"https://www.dardanel.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], .product")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.dardanel.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "dardanel", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_shein(query: str) -> list[dict]:
    try:
        url = f"https://tr.shein.com/pdsearch/{urllib.parse.quote_plus(query)}/"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select("[class*='product-card'], [class*='ProductCard'], [class*='goods-item']")[:10]:
            name_el = item.select_one("[class*='product-title'], [class*='title'], [class*='name'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://tr.shein.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "shein", "url": prod_url,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
            })
        return results
    except Exception:
        return []


def search_aliexpress(query: str) -> list[dict]:
    """aliexpress — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "aliexpress", "https://tr.aliexpress.com/wholesale?SearchText={}", render_js=True, timeout=15)


def search_hm(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "hm", "https://www2.hm.com/tr_tr/search-results.html?q={}", render_js=True, timeout=15)

def search_sephora(query: str) -> list[dict]:
    """Sephora TR — eski /search?q= adresi 404 veriyordu; gerçek arama rotası
    /catalogsearch/result/ (Magento benzeri) ama doğrudan istekte 403 (bot
    koruması) alıyor, ScrapingBee proxy + render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "sephora", "https://www.sephora.com.tr/catalogsearch/result/?q={}", render_js=True, timeout=15)

def search_koctas(query: str) -> list[dict]:
    """Koçtaş — doğrudan istekte 403 (bot koruması) alıyor; eski kod ayrıca
    proxy_get()'in döndürdüğü string'i yanlışlıkla requests.Response gibi
    (r.ok/r.text) kullanıyordu, bu her zaman istisna fırlatıp sessizce boş
    dönüyordu. _scrape_jsonld_itemlist proxy_get'i doğru kullanıyor."""
    return _scrape_jsonld_helper(query, "koctas", "https://www.koctas.com.tr/arama?q={}", render_js=True, timeout=15)


def search_adidas(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "adidas", "https://www.adidas.com.tr/arama?q={}", render_js=True, timeout=15)

def search_metro(query: str) -> list[dict]:
    try:
        from app.scraping_proxy import proxy_get
        url = f"https://www.metro.com.tr/arama?q={urllib.parse.quote_plus(query)}"
        html = proxy_get(url, render_js=False, timeout=15)

        if not html:

            return []
        soup = BeautifulSoup(html, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price']")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.metro.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "metro", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def run_async(coro):
    import asyncio
    import threading
    try:
        asyncio.get_running_loop()
        loop_running = True
    except RuntimeError:
        loop_running = False

    if loop_running:
        result = [None]
        err = [None]
        def runner():
            try:
                result[0] = asyncio.run(coro)
            except Exception as e:
                err[0] = e
        t = threading.Thread(target=runner)
        t.start()
        t.join()
        if err[0]:
            raise err[0]
        return result[0]
    return asyncio.run(coro)

def _call_railway_scraper(query: str, category: str) -> list[dict] | None:
    """Railway scraper API'sini çağır — env var set edilmişse kullan."""
    import requests as _req, os as _os
    url = _os.getenv("RAILWAY_SCRAPER_URL", "").rstrip("/")
    secret = _os.getenv("SCRAPER_SECRET", "")
    if not url:
        return None
    try:
        r = _req.get(
            f"{url}/scrape",
            params={"query": query, "category": category, "secret": secret},
            timeout=55,
        )
        if r.ok:
            data = r.json()
            products = data.get("products")
            # Bos liste donerse None don ki cagiran taraf (search_products_by_name)
            # yerel marketplace_scan'e de bir sans versin -- proxy'nin kendi ici
            # de ayni zaman butcesi/IP kisitlarina tabi, bos sonuc proxy'nin
            # basarisiz oldugunun (gercekten "eslesme yok" degil) bir isareti
            # olabilir. Bu, MODA gibi cok magazali kategorilerde tek bir
            # gecici basarisizligin kalici bos sonuca donusmesini onler.
            return products if products else None
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Railway scraper hata: %s", e)
    return None


def call_railway_parse_url(url_to_parse: str) -> dict | None:
    """Tek urun linki parse istegini proxy servisine yonlendirir -- ayni
    Render IP engeli /parse-url (yapistir-ve-karsilastir, sitenin ana
    ozelligi) icin de gecerliydi, sadece /scrape icin duzeltilmisti."""
    import requests as _req, os as _os
    proxy_url = _os.getenv("RAILWAY_SCRAPER_URL", "").rstrip("/")
    secret = _os.getenv("SCRAPER_SECRET", "")
    if not proxy_url:
        return None
    try:
        r = _req.get(
            f"{proxy_url}/parse-url",
            params={"url": url_to_parse, "secret": secret},
            timeout=55,
        )
        if r.ok:
            data = r.json()
            if "error" not in data:
                return data
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Railway parse-url hata: %s", e)
    return None


def search_products_by_name(
    query: str,
    category: str = "general",
    lat: float = None,
    lon: float = None,
    mode: str = "hybrid"
) -> list[dict]:
    # Once product_cache: scripts/warm_price_cache.py (GitHub runner, proxy'siz)
    # ~4000 populer terimi cok magazali olarak isitiyor; scraper servisi ise
    # 2026-09 sonunda cogu aramada sadece Amazon donuyordu. Taze ve 2+
    # magazali kayit varsa onu kullan (aninda + daha cok magaza).
    cached = _fresh_multi_store_cache(query) if mode != "local" else None
    railway_products = None if cached else _call_railway_scraper(query, category)
    if cached:
        all_products = cached
    elif railway_products is not None:
        all_products = railway_products
    else:
        # 1. Lokal orkestratör (sadece N11+Amazon)
        from app.search_orchestrator import master_search
        all_products = run_async(master_search(query, selected_category=category, lat=lat, lon=lon, mode=mode))
    return postprocess_search_products(query, all_products)


def _fresh_multi_store_cache(query: str) -> list[dict] | None:
    """product_cache'te taze (suresi dolmamis) ve en az 2 magazali ham sonuc.

    Anahtar, isitmanin ve master_search'un yazdigi gibi: (sorgu,
    classify_intent(duzeltilmis sorgu)). Hata/kayit yok/tek magaza -> None
    (cagiran eskisi gibi canli taramaya gider)."""
    import copy
    try:
        from app import cache as _cache
        if not _cache._enabled():
            return None
        from app.query_intelligence import correct_query
        from app.search_orchestrator import classify_intent
        try:
            corrected = correct_query(query)
        except Exception:
            corrected = query
        latest = _cache.cache_get_latest(_cache.make_cache_key(query, classify_intent(corrected)))
        if not latest:
            return None
        products, is_fresh, _age = latest
        products = [p for p in products if isinstance(p, dict) and p.get("title") and p.get("url")]
        stores = {p.get("source") for p in products if p.get("source")}
        if not is_fresh or len(stores) < 2:
            return None
        return copy.deepcopy(products)
    except Exception:
        return None


OUTLIER_HIGH_FACTOR = 10.0
OUTLIER_LOW_FACTOR = 0.10


_MEDIA_STORES = {"kitapyurdu", "idefix", "bkmkitap", "kitapsepeti", "babil", "pandora"}
# Pazaryerlerinde kitaplar "Eser Adı - Yazar Adı - Yayınevi" biçiminde
# listeleniyor ("Anne Sütü Mucizesi - Pınar Güler - Gelecek Atölyesi").
_MEDIA_TITLE_RE = re.compile(
    r"(?i)(\b(yayınları|yayinlari|yayınevi|yayinevi|yayıncılık|yayincilik|kitabevi|kitapevi)\b)"
    r"|( - [A-ZÇĞİÖŞÜ][\wçğıöşü.]+ [A-ZÇĞİÖŞÜ][\wçğıöşü.]+ - [^-]*(yayın|yayin|atölye|atolye|kitap|basım|basim))"
)
_MEDIA_URL_RE = re.compile(r"/(?:e?kitap|muzik|film|dergi|e-kitap|sesli-kitap)(?:/|$)", re.I)
_MEDIA_QUERY_RE = re.compile(
    r"\b(kitap\w*|roman\w*|yazar\w*|e-?kitap|dergi\w*|ansiklopedi\w*|hikaye\w*|hikâye\w*|şiir\w*|siir\w*|isbn|"
    r"yay[iı]n\w*|soru bankas\w*|deneme s[iı]nav\w*|s[oö]zl[uü]k\w*|atlas\w*|boyama|masal\w*|plak|albüm|album|dvd|blu-?ray|film)\b",
    re.I,
)


def is_media_product(product: dict) -> bool:
    """Kitap/e-kitap/müzik/film ürünü mü (mağaza veya URL yolundan)."""
    src = str(product.get("source") or "").lower()
    if src in _MEDIA_STORES:
        return True
    if (product.get("extra_info") or {}).get("media"):
        return True
    title = str(product.get("title") or "")
    if title and _MEDIA_TITLE_RE.search(title):
        return True
    url = str(product.get("url") or "")
    return bool(_MEDIA_URL_RE.search(urllib.parse.urlparse(url).path)) if url else False


def query_wants_media(query: str) -> bool:
    return bool(_MEDIA_QUERY_RE.search(query or ""))


def reject_price_outliers(products: list[dict]) -> list[dict]:
    """Absürt veya grubun medyanından aşırı sapan fiyatları ayıklar.

    - 0.5 TL altı / 5.000.000 TL üstü fiyatlar her zaman atılır.
    - 4+ fiyatlı grupta medyanın 10 katından pahalı ürün atılır (eski+yeni
      fiyat birleşmesi veya toptan koli gibi karşılaştırılamaz kayıt).
    - 5+ fiyatlı grupta medyanın %10'undan ucuz ürün atılır (aksesuar,
      numune, yanlış ayrıştırılmış kuruş).
    - Satış fiyatının 20 katından büyük "eski fiyat" geçersiz sayılır.
    Fiyatı 0 olan (stok dışı / fiyatsız) kayıtlara dokunulmaz.
    """
    from app.price_utils import MAX_SANE_PRICE, MIN_SANE_PRICE

    kept: list[dict] = []
    for p in products:
        price = p.get("price")
        if isinstance(price, (int, float)) and price > 0:
            if price < MIN_SANE_PRICE or price > MAX_SANE_PRICE:
                continue
            orig = p.get("original_price")
            if isinstance(orig, (int, float)) and (orig > price * 20 or orig > MAX_SANE_PRICE):
                p["original_price"] = None
        kept.append(p)
    # Birim (paket başı) fiyatla karşılaştır: "1 Lt X 96 Adet" kolileri
    # medyanı şişirip tekli 1 L sütü "medyanın %10'undan ucuz" diye atıyordu.
    from app.brands import extract_pack_count

    def _unit(p: dict) -> float:
        return p["price"] / (extract_pack_count(str(p.get("title") or "")) or 1)

    prices = sorted(_unit(p) for p in kept if isinstance(p.get("price"), (int, float)) and p["price"] > 0)
    n = len(prices)
    if n < 4:
        return kept
    median = prices[n // 2] if n % 2 else (prices[n // 2 - 1] + prices[n // 2]) / 2.0
    if median <= 0:
        return kept
    out = []
    for p in kept:
        price = p.get("price")
        if isinstance(price, (int, float)) and price > 0:
            unit = _unit(p)
            if unit > median * OUTLIER_HIGH_FACTOR:
                continue
            if n >= 5 and unit < median * OUTLIER_LOW_FACTOR:
                continue
        out.append(p)
    return out


# Ayakkabı/terlik bağlamı: sorgudaki 35-48 arası sayı (yarım numara dahil)
# ayakkabı numarasıdır; mağaza başlıkları numara içermez ("Adidas Samba OG
# Unisex Beyaz Sneaker"). Numara model numarası gibi zorunlu tutulunca
# "adidas samba 42" 40 doğru üründen 0 sonuç veriyordu.
_FOOTWEAR_QUERY_RE = re.compile(
    r"(?i)\b(ayakkabı|ayakkabi|sneaker|bot|bootie|çizme|cizme|terlik|sandalet|"
    r"babet|loafer|numara|samba|gazelle|superstar|stan smith|campus|spezial|"
    r"air force|air max|jordan|dunk|converse|chuck taylor|vans|crocs|ugg|"
    r"timberland|skechers|new balance|asics|puma suede|nike|adidas)\b"
)
_SHOE_SIZE_RE = re.compile(r"(?<![\w.,])(3[5-9]|4[0-8])(?:[.,]5| ?1/2| ?1/3| ?2/3)?(?:\s*numara)?(?![\w.,])", re.I)


def strip_size_tokens(query: str) -> str:
    """Ayakkabı aramasında numarayı eşleştirme sorgusundan çıkarır."""
    if not query or not _FOOTWEAR_QUERY_RE.search(query):
        return query
    stripped = re.sub(r"\s+", " ", _SHOE_SIZE_RE.sub(" ", query)).strip()
    return stripped or query


# Paket yedeğinde (bkz. postprocess) sorguda yoksa ürünü başka varyant yapan kelimeler.
_PACK_FALLBACK_VARIANT_WORDS = frozenset({
    "protein", "yarım", "yarim", "%1", "%1,5", "%3", "organik", "kakaolu", "çilekli",
    "cilekli", "muzlu", "aromalı", "aromali", "vanilyalı", "vanilyali", "zero", "light",
    "şekersiz", "sekersiz", "laktozsuz", "diet", "kafeinsiz", "çocuk", "cocuk",
    "devam", "bebek", "bitkisel", "keçi", "keci", "aromalı",
})


def postprocess_search_products(query: str, all_products: list) -> list[dict]:
    """Ham tarama/cache sonucunu kullaniciya (ve /fiyat sayfasina) gosterilen
    listeye cevirir: alaka/marka filtresi, dedup, magaza cesitliligi, limit,
    etiketler. scripts/generate_sitemap.py de cache'teki ham sonuca AYNI
    islemi uygular -- yoksa sitemap ham listeyle "3 magaza" sayip sayfanin
    filtrelenmis listede "1 magaza -> noindex" dedigi sayfalari da ekliyordu."""
    try:
        from app.query_intelligence import correct_query
        corrected_query = correct_query(query)
    except Exception:
        corrected_query = query
    corrected_query = strip_size_tokens(corrected_query)

    # Cache'ten (Supabase) gelen kayitlar eski sema olabilir -- eksik alanlari
    # tamamla, aksi halde asagidaki post-processing KeyError ile 500 doner.
    # Bazi scraper'lar dict olmayan ogeler de sizdirabiliyor (orn. N11'in
    # tuple donusu) -- once bunlari ele.
    all_products = [p for p in all_products if isinstance(p, dict)]

    # Güven filtresi: JSON-LD/yapılandırılmış veri olmayan sayfalarda son
    # çare olarak devreye giren sezgisel fiyat tarayıcı (verified=False)
    # yanlış eşleşme riski taşıyor (bkz. Rossmann "100TL üzeri kargo"
    # olayı). Kullanıcıya kesin sonuç vaadi verdiğimiz için bu sonuçlar
    # şimdilik gösterilmiyor; mağaza özelinde doğrulanınca kaldırılabilir.
    all_products = [p for p in all_products if p.get("verified", True)]

    for p in all_products:
        if not isinstance(p.get("extra_info"), dict):
            p["extra_info"] = {}
        if not isinstance(p.get("labels"), list):
            p["labels"] = []
        p.setdefault("original_price", None)
        if not isinstance(p.get("price"), (int, float)):
            p["price"] = 0
        p.setdefault("title", "")
        p.setdefault("url", "")
        if p["title"]:
            p["title"] = _clean_scraped_title(p["title"])

    # 4b. Fiyat aykırı değer kalkanı (audit #2): absürt/birleşmiş fiyatlar
    # (orn. Evidea "1.019.991.799 TL") listeye, medyana ve JSON-LD'ye girmesin.
    all_products = reject_price_outliers(all_products)

    # 4c. Kitap/medya kalkanı: "kedi maması" aramasında "Kedi Maması (Kedi
    # Yemek Kitabı)" gibi kitap/e-kitap/film sonuçları çıkmasın. Sorgu kitap
    # istemiyorsa ve kitap olmayan sonuç da varsa medya ürünleri atılır.
    if not query_wants_media(query) and any(not is_media_product(p) for p in all_products):
        all_products = [p for p in all_products if not is_media_product(p)]

    # 5. Filter out accessory/irrelevant products (like cloth, case, cables)
    filtered_products = [p for p in all_products if is_logical_product(corrected_query, p["title"])]

    # 5b. Model/varyant/olcu uyumu: "iphone 15" aramasinda iPhone 14/17, kilif,
    # kablo ve "gorunumlu" taklitleri elenir; "En Ucuz" etiketi bunlara dusmesin.
    # Hicbir urun uymazsa liste degismez (bkz. brands.filter_relevant_products).
    try:
        from app.brands import is_specific_query, title_matches_query
        # Eş adlarla zenginleştirilmiş başlık: "ps5" sorgusu "PlayStation 5"
        # başlığını, "playstation 5" sorgusu "PS5" başlığını da kabul etsin.
        _kept = [p for p in filtered_products
                 if title_matches_query(corrected_query, alias_augmented_title(str(p.get("title") or "")))]
        # Ölçülü sorguda ("coca cola 1 lt") tekli ürün azsa aynı ürünün çoklu
        # paketleri de gelsin (34 ham sonucun 30'u paketti, liste 3 üründe
        # kalıyordu). Paketler ikincil sıralanır; birim fiyat kıyası korunur.
        from app.brands import extract_pack_count, product_signature
        _q_sig = product_signature(corrected_query)
        if (len(_kept) < 4 and _q_sig.specs
                and not any(k == "adet" for k, _ in _q_sig.specs)):
            _kept_ids = {id(p) for p in _kept}
            for p in filtered_products:
                if id(p) in _kept_ids:
                    continue
                _t = alias_augmented_title(str(p.get("title") or ""))
                _n = extract_pack_count(_t) or 1
                if not (1 < _n <= 12):
                    continue  # 24/96'lı koliler bireysel alışveriş değil
                if not product_signature(_t).variants <= _q_sig.variants:
                    continue  # Zero/Light/şekersiz başka ürün
                _t_words = set(re.findall(r"[a-z0-9%çğıöşü]+", _lower_variants(_t)))
                _q_words = set(re.findall(r"[a-z0-9%çğıöşü]+", _lower_variants(corrected_query)))
                if (_t_words & _PACK_FALLBACK_VARIANT_WORDS) - _q_words:
                    continue  # "protein", "kakaolu", "çocuk devam" süt ≠ "süt"
                if re.search(r"%\s*\d", _lower_variants(_t)) and "%" not in corrected_query:
                    continue  # "%2,5 yağlı" ayrı varyant
                # Sorgunun her kelimesi (ek almış haliyle de) başlıkta olmalı:
                # "pınar süt" → "Pınar ... Fındık İçeceği" paketi gelmesin.
                if not all(
                    any(tw.startswith(qw) for tw in _t_words)
                    for qw in _q_words if qw.isalpha() and len(qw) >= 2 and qw not in ("lt", "ml", "gr", "kg", "gb", "tb", "cl")
                ):
                    continue
                if title_matches_query(corrected_query, _t, allow_packs=True):
                    p["_pack_fallback"] = True
                    _kept.append(p)
        if _kept:
            filtered_products = _kept
        elif is_specific_query(corrected_query):
            filtered_products = []
    except Exception:  # noqa: BLE001 -- marka/model modülü hatası aramayı düşürmesin
        logging.getLogger(__name__).warning("model/varyant filtresi atlandi", exc_info=True)

    # 6. Apply brand filter if specified in the query
    # 2026-06-12'den beri brand_filtered hesaplanip HIC kullanilmiyordu --
    # "sony hoparlor" aramasinda JBL de listelenip "En Ucuz" etiketi alabiliyordu.
    # Markayi iceren urun hic yoksa (baslikta marka yazmayan magazalar) listeyi
    # bosaltmak yerine eskisi gibi filtresiz birak.
    brand = detect_brand_in_query(corrected_query)
    if brand:
        brand_filtered = [p for p in filtered_products if title_has_brand(p["title"], brand)]
        if brand_filtered:
            filtered_products = brand_filtered
    # Sorgu kelimelerinden hicbirini icermeyen tek tek urunleri ele --
    # eskiden bu kontrol tum listeye "en az bir eslesme var mi" seklinde
    # bakiyordu, listede bir-iki alakasiz urun (orn. "makarna" aramasinda
    # bir maskara) diger gercek eslesmeler yuzunden gozden kaciyordu.
    query_words = [w.strip() for w in corrected_query.lower().split()
                   if len(w.strip()) > 2 or w.strip() in _SHORT_MEANINGFUL_TOKENS]
    if query_words:
        # Ünsüz yumuşaması: "kaşık" kelimesi "Yemek Kaşığı"nda "kaşığ" olarak geçer.
        _qw_forms = [(w, _soften_tr(w)) for w in query_words]
        matching = [
            p for p in filtered_products
            if any(w in (_mt := alias_augmented_title(p["title"]).lower()) or (sw and sw in _mt) for w, sw in _qw_forms)
        ]
        # Hicbiri eslesmiyorsa (bogus sorgu) tum listeyi degil, orijinali koru
        # -- eslesen varsa sadece eslesmeyenleri disarida birak.
        if matching:
            filtered_products = matching
        else:
            filtered_products = []

    # Tum ayirt edici kelimeleri iceren urunler yeterince varsa sadece onlari
    # goster: "kahve makinesi" aramasinda "Bulasik Makinesi Parlaticisi" ya
    # da "Turk Kahvesi 100 g" listeye girmesin. Uzun sorgularda (4+ kelime)
    # bir kelime eksigine tolerans var (magaza basliklari kisaltilabiliyor).
    if filtered_products:
        n_check = len((_meaningful_tokens(corrected_query) - _GENERIC_DESCRIPTOR_TOKENS)
                      or _meaningful_tokens(corrected_query))
        need = 1.0 if n_check <= 3 else (n_check - 1) / n_check
        for p in filtered_products:
            p["_coverage"] = query_token_coverage(corrected_query, p.get("title", ""))
        strict = [p for p in filtered_products if p["_coverage"] >= need - 1e-9]
        if len(strict) >= 3 or (strict and len(strict) * 2 >= len(filtered_products)):
            filtered_products = strict

    # Arama kelimeleri (marka/urun turu) her sonucta var -- ayni urun mu
    # kararinda sayilmamali (bkz. same_product).
    # Renk kelimeleri de: aynı mağazadaki renk varyantları tek kart olur
    # (renkler extra_info.colors'a yazılır, kartta "N renk").
    dedup_ignore = set(corrected_query.lower().split()) | set(query.lower().split()) | set(_COLOR_WORDS)
    deduped_products = []
    for p in filtered_products:
        title = p.get("title", "")
        match_idx = -1
        for idx, dp in enumerate(deduped_products):
            # Yalnizca AYNI magazanin tekrarlari (renk/varyant) birlesir. Farkli
            # magazalardaki ayni urun KALIR: karsilastirma sitesinde "iphone 15"
            # icin sadece en ucuz magazayi gostermek diger magazalari gizliyordu
            # (canlida sonuc hep tek magaza -- Amazon -- gorunuyordu).
            if (p.get("source") == dp.get("source")
                and same_product(title, dp["title"], dedup_ignore)
                and not has_capacity_conflict(title, dp["title"])
                and not has_edition_conflict(title, dp["title"])
                and not has_physical_conflict(title, dp["title"])
                and not has_tech_conflict(title, dp["title"])
                and not has_gender_conflict(title, dp["title"])
                and not has_model_conflict(title, dp["title"])):
                match_idx = idx
                break
        if match_idx == -1:
            deduped_products.append(p)
        else:
            # Birleşen aynı-mağaza varyantlarının renklerini sakla: kartta
            # "3 renk" gösterilir, yoksa diğer renkler sessizce kayboluyordu.
            kept = deduped_products[match_idx]
            colors = set(kept.get("extra_info", {}).get("colors") or [])
            for item in (kept, p):
                c = extract_variant_attrs(item.get("title", "")).get("color")
                if c:
                    colors.add(c)
            winner = p if p["price"] < kept["price"] else kept
            if len(colors) > 1:
                winner.setdefault("extra_info", {})["colors"] = sorted(colors)
            deduped_products[match_idx] = winner
    filtered_products = deduped_products

    # Separate into in-stock and out-of-stock
    in_stock = [p for p in filtered_products if not p["extra_info"].get("out_of_stock")]
    out_of_stock = [p for p in filtered_products if p["extra_info"].get("out_of_stock")]

    query_is_refurb = is_refurbished_title(corrected_query)
    for p in in_stock + out_of_stock:
        if is_refurbished_title(p.get("title", "")):
            p.setdefault("extra_info", {})["refurbished"] = True
            p["condition"] = "refurbished"
        warranty = extract_warranty_type(p.get("title", ""))
        if warranty:
            p.setdefault("extra_info", {})["warranty"] = warranty

    for p in in_stock + out_of_stock:
        p["_secondary"] = bool(p.pop("_pack_fallback", False)) or is_secondary_item(corrected_query, p.get("title", ""))

    def _sort_key(item: dict) -> tuple[int, int, float]:
        refurb_pen = 1 if (not query_is_refurb and item.get("extra_info", {}).get("refurbished")) else 0
        # Asil urun once, aksesuar/yan urun ve kismi eslesmeler sonra; her
        # grubun icinde en ucuzdan pahaliya.
        relevance_pen = (1 if item.get("_secondary") else 0) + (1 if item.get("_coverage", 1.0) < 1.0 else 0)
        return (relevance_pen, refurb_pen, float(item.get("price") or 9999999.0))

    # 7. Generic vs Specific Query details limit
    has_model = bool(re.search(r"\d", corrected_query)) or any(
        x in corrected_query.lower() for x in [" l", "gr", "kg", "gb", "tb", "ml"])
    limit = 16 if has_model else (18 if brand is not None else 20)

    # 8. Sort in-stock by price (cheapest first) + ensure multi-store diversity
    in_stock.sort(key=_sort_key)
    max_per_source = 3
    by_source: dict[str, list[dict]] = {}
    for p in in_stock:
        by_source.setdefault(p.get("source", ""), []).append(p)

    diversified: list[dict] = []
    while len(diversified) < limit and any(by_source.values()):
        progressed = False
        for items in by_source.values():
            if len(diversified) >= limit:
                break
            taken = sum(1 for d in diversified if d.get("source") == items[0].get("source")) if items else 0
            if items and taken < max_per_source:
                diversified.append(items.pop(0))
                progressed = True
        if not progressed:
            break
    # Kalan slot varsa (az mağaza döndüyse) en ucuz kalan ürünlerle tamamla
    if len(diversified) < limit:
        remaining = [item for items in by_source.values() for item in items]
        remaining.sort(key=_sort_key)
        diversified.extend(remaining[: limit - len(diversified)])
    diversified.sort(key=_sort_key)
    in_stock = diversified

    output_in_stock = in_stock[:limit]
    output_out_of_stock = out_of_stock[:2] if limit >= 15 else out_of_stock[:1]
    
    output = (output_in_stock + output_out_of_stock)[:limit]
    
    # 9. Piyasa Medyanı, Şüpheli Fiyat ve Sahte İndirim (Şişirilmiş Eski Fiyat) Denetimi
    valid_prices = [
        p["price"] for p in output_in_stock
        if p["price"] > 0 and not p["extra_info"].get("refurbished")
    ] or [p["price"] for p in output_in_stock if p["price"] > 0]

    median_price = 0.0
    if valid_prices:
        sorted_prices = sorted(valid_prices)
        n = len(sorted_prices)
        median_price = sorted_prices[n // 2] if n % 2 != 0 else (sorted_prices[n // 2 - 1] + sorted_prices[n // 2]) / 2.0

    if len(valid_prices) >= 3 and median_price > 0:
        for p in output:
            if not p["extra_info"].get("out_of_stock") and p["price"] > 0:
                if len(valid_prices) >= 5 and p["price"] < 0.25 * median_price:
                    p["extra_info"]["suspicious"] = True
                    p["extra_info"]["suspicious_warning"] = "Güvenlik Uyarısı: Bu fiyat piyasa ortalamasının şüpheli derecede altındadır. Yanlış aksesuar veya numune boy olmadığından emin olun."
                    if "Şüpheli Fiyat" not in p["labels"]:
                        p["labels"].append("Şüpheli Fiyat")
                else:
                    # Sahte İndirim Denetimi: Satıcı üstü çizili fiyatı piyasa medyanının %18+ üstüne şişirip
                    # güncel fiyatı piyasa medyanı veya üstünde satıyorsa uyar!
                    orig = p.get("original_price")
                    if orig and orig > p["price"] * 1.05:
                        if orig > median_price * 1.18 and p["price"] >= median_price * 0.97:
                            p["extra_info"]["fake_discount"] = True
                            p["extra_info"]["fake_discount_note"] = (
                                f"Üstü çizili {orig:,.0f} TL fiyat şişirilmiş görünüyor (Piyasa medyanı: {median_price:,.0f} TL)."
                            )
                    # Gerçek Fırsat: Piyasa medyanının en az %8 altında ve sıfır ürün
                    if (
                        not p["extra_info"].get("refurbished")
                        and not p["extra_info"].get("suspicious")
                        and p["price"] <= median_price * 0.92
                    ):
                        p["extra_info"]["real_discount"] = True

    # 10. Enrich labels (En Ucuz, En Yüksek İndirim)
    if output_in_stock:
        non_suspicious_in_stock = [p for p in output_in_stock if not p["extra_info"].get("suspicious")]
        if not query_is_refurb:
            non_refurb = [p for p in non_suspicious_in_stock if not p["extra_info"].get("refurbished")]
            if non_refurb:
                non_suspicious_in_stock = non_refurb
        cheapest_pool = non_suspicious_in_stock if non_suspicious_in_stock else output_in_stock
        # Aksesuar/yan urun (orn. PS5 sarj istasyonu) "En Ucuz" etiketini almasin.
        _primary_pool = [p for p in cheapest_pool if not p.get("_secondary")]
        if _primary_pool:
            cheapest_pool = _primary_pool
        cheapest = min(cheapest_pool, key=lambda x: x["price"])
        for r in output:
            if r["url"] == cheapest["url"] and not r["extra_info"].get("out_of_stock"):
                if "En Ucuz" not in r["labels"]:
                    r["labels"].append("En Ucuz")
                if "Önerilen" in r["labels"]:
                    r["labels"].remove("Önerilen")
                
        def get_discount_pct(r):
            if r["original_price"] and r["original_price"] > r["price"]:
                return (r["original_price"] - r["price"]) / r["original_price"]
            return 0
            
        discount_pool = output_in_stock
        if not query_is_refurb:
            _non_refurb_pool = [p for p in output_in_stock if not p["extra_info"].get("refurbished")]
            if _non_refurb_pool:
                discount_pool = _non_refurb_pool
        most_discounted = max(discount_pool, key=get_discount_pct)
        if get_discount_pct(most_discounted) > 0.05:
            for r in output:
                if r["url"] == most_discounted["url"] and not r["extra_info"].get("out_of_stock"):
                    if "En Yüksek İndirim" not in r["labels"]:
                        r["labels"].append("En Yüksek İndirim")
                    if "Önerilen" in r["labels"] and len(r["labels"]) > 1:
                        r["labels"].remove("Önerilen")
                        
    # Calculate unit prices and assign best unit price label if applicable
    for p in output:
        if not p["extra_info"].get("out_of_stock") and p["price"] > 0:
            volume_info = extract_volume_info(p["title"])
            if volume_info:
                val, unit = volume_info
                unit_price = p["price"] / val
                p["extra_info"]["unit_price"] = round(unit_price, 2)
                p["extra_info"]["unit"] = unit
                p["extra_info"]["volume_val"] = val

    # Label the best unit price product and identify price risks
    for unit_type in ("L", "kg", "GB", "servis", "adet", "yıkama", "rulo", "yaprak"):
        same_unit_products = [
            p for p in output 
            if not p["extra_info"].get("out_of_stock") 
            and p["price"] > 0 
            and p["extra_info"].get("unit") == unit_type
        ]
        if len(same_unit_products) >= 2:
            best_p = min(same_unit_products, key=lambda x: x["extra_info"]["unit_price"])
            best_p["extra_info"]["best_unit_price"] = True
            if "Birim Fiyat Avantajı" not in best_p["labels"]:
                best_p["labels"].append("Birim Fiyat Avantajı")
                if "Önerilen" in best_p["labels"] and len(best_p["labels"]) > 1:
                    best_p["labels"].remove("Önerilen")
            
            best_unit_price = best_p["extra_info"]["unit_price"]
            for p in same_unit_products:
                if p["extra_info"]["unit_price"] / best_unit_price >= 1.5:
                    if "Birim Fiyat Riski" not in p["labels"]:
                        p["labels"].append("Birim Fiyat Riski")
                        if "Önerilen" in p["labels"] and len(p["labels"]) > 1:
                            p["labels"].remove("Önerilen")

    # Gerçek sonuç yoksa boş dön — frontend "Arama Sonucu Bulunamadı" gösterir

    # Fallback items are created after the first analysis pass. Enrich the
    # final output so every supported comparison type behaves consistently.
    for p in output:
        if not p["extra_info"].get("out_of_stock") and p["price"] > 0:
            volume_info = extract_volume_info(p["title"])
            if volume_info:
                val, unit = volume_info
                p["extra_info"]["unit_price"] = round(p["price"] / val, 2)
                p["extra_info"]["unit"] = unit
                p["extra_info"]["volume_val"] = val

    for unit_type in ("L", "kg", "GB", "servis", "adet", "yıkama", "rulo", "yaprak"):
        comparable = [
            p for p in output
            if p["extra_info"].get("unit") == unit_type
            and not p["extra_info"].get("out_of_stock")
            and p["price"] > 0
        ]
        if len(comparable) >= 2:
            best = min(comparable, key=lambda x: x["extra_info"]["unit_price"])
            best["extra_info"]["best_unit_price"] = True
            if "Birim Fiyat Avantajı" not in best["labels"]:
                best["labels"].append("Birim Fiyat Avantajı")
                if "Önerilen" in best["labels"] and len(best["labels"]) > 1:
                    best["labels"].remove("Önerilen")
            
            best_unit_price = best["extra_info"]["unit_price"]
            for p in comparable:
                if p["extra_info"]["unit_price"] / best_unit_price >= 1.5:
                    if "Birim Fiyat Riski" not in p["labels"]:
                        p["labels"].append("Birim Fiyat Riski")
                        if "Önerilen" in p["labels"] and len(p["labels"]) > 1:
                            p["labels"].remove("Önerilen")

    for p in output:
        p.pop("_coverage", None)
        p.pop("_secondary", None)
        # Üst seviye birim fiyat alanları (audit #71) -- API tüketicileri için.
        _ei = p.get("extra_info") or {}
        if _ei.get("unit_price") and _ei.get("unit"):
            p["unit_price"] = _ei["unit_price"]
            p["unit_label"] = unit_label(_ei["unit"])

    return output


def build_market_analysis(
    query: str,
    products: list[dict],
    reference_price: float | None = None,
) -> dict:
    """
    'Alınır mı? Karar Analizi' ve Piyasa Fiyat Eğrisi motoru.
    4 durumlu karar sistemi:
      - AL (80-100 Puan): En ucuz fiyat piyasa medyanının belirgin altında / gerçek indirimde.
      - MAKUL (65-79 Puan): Fiyat adil, şişirilmiş indirim yok, güvenle alınabilir.
      - BEKLE (50-64 Puan): Fiyatlar birbirine çok yakın/yüksek veya sahte indirim şüphesi var, radar önerilir.
      - ALMA (0-49 Puan): Kaynak fiyat veya mevcut fiyatlar aşırı şişirilmiş / şüpheli.
    """
    in_stock = [
        p for p in (products or [])
        if isinstance(p, dict)
        and not (p.get("extra_info") or {}).get("out_of_stock")
        and (p.get("price") or 0) > 0
        and not (p.get("extra_info") or {}).get("suspicious")
    ]
    non_refurb = [
        p for p in in_stock
        if not (p.get("extra_info") or {}).get("refurbished")
        and p.get("condition") != "refurbished"
    ]
    pool = non_refurb if non_refurb else in_stock
    if not pool:
        return {
            "available": False,
            "verdict": "BEKLE",
            "score": 50,
            "headline": "Yeterli Piyasa Verisi Yok",
            "summary": "Karşılaştırma için yeterli stokta mağaza verisi bulunamadı.",
        }

    sorted_pool = sorted(pool, key=lambda x: float(x.get("price") or 0))
    prices = [float(p["price"]) for p in sorted_pool]
    n = len(prices)
    cheapest_item = sorted_pool[0]
    highest_item = sorted_pool[-1]
    cheapest_price = prices[0]
    highest_price = prices[-1]
    median_price = (
        prices[n // 2]
        if n % 2 == 1
        else (prices[n // 2 - 1] + prices[n // 2]) / 2.0
    )
    avg_price = sum(prices) / n

    stores = {str(p.get("source") or "").lower() for p in pool if p.get("source")}
    store_count = len(stores)
    fake_discount_count = sum(
        1 for p in pool if (p.get("extra_info") or {}).get("fake_discount")
    )
    real_discount_count = sum(
        1 for p in pool if (p.get("extra_info") or {}).get("real_discount")
    )

    max_savings_tl = round(max(0.0, highest_price - cheapest_price), 2)
    max_savings_pct = (
        round((max_savings_tl / highest_price) * 100, 1)
        if highest_price > cheapest_price and highest_price > 0
        else 0.0
    )
    median_savings_tl = round(max(0.0, median_price - cheapest_price), 2)
    median_savings_pct = (
        round((median_savings_tl / median_price) * 100, 1)
        if median_price > cheapest_price and median_price > 0
        else 0.0
    )

    # Eğer bir ürün linki yapıştırıldıysa (reference_price varsa), o linkin fiyatını değerlendir;
    # isimle arama yapıldıysa en iyi (en ucuz) seçeneğin piyasa medyanına göre fırsat gücünü değerlendir.
    target_price = float(reference_price) if (reference_price and reference_price > 0) else cheapest_price

    if reference_price and reference_price > 0 and median_price > 0:
        diff_vs_median = (median_price - target_price) / median_price
        score = int(round(70 + diff_vs_median * 140))
        if target_price <= cheapest_price * 1.02:
            score += 12
        elif target_price > highest_price * 0.98 and n >= 2:
            score -= 15
    else:
        # İsimle arama: en ucuz mağaza piyasa medyanına göre ne kadar avantajlı?
        score = 72
        if n >= 2 and median_price > 0:
            score += int(round((median_savings_pct / 100.0) * 130))
        if store_count >= 3:
            score += 6
        if cheapest_item.get("original_price") and cheapest_item["original_price"] > cheapest_price * 1.05:
            if not (cheapest_item.get("extra_info") or {}).get("fake_discount"):
                score += 6
        if (cheapest_item.get("extra_info") or {}).get("fake_discount"):
            score -= 14
        if n == 1:
            score = 66

    score = max(18, min(98, score))

    cheapest_store_name = str(cheapest_item.get("source") or "Mağaza").upper()

    # Genel aramada ("kahve makinesi") liste farkli modelleri/boylari icerir:
    # 699 TL'lik cezve makinesini 9.499 TL'lik espresso makinesinin
    # medyaniyla kiyaslayip "Gercek Firsat 98/100" demek yaniltici. En
    # pahali, en ucuzun 3 katindan fazlaysa ayni urun karsilastirmasi
    # degildir -- firsat iddiasi yerine model secimine yonlendir.
    heterogeneous = (
        not (reference_price and reference_price > 0)
        and n >= 3
        and cheapest_price > 0
        and highest_price > cheapest_price * 3
    )
    if heterogeneous:
        score = min(score, 70)
        return {
            "available": True,
            "verdict": "MAKUL",
            "score": score,
            "badge_color": "blue",
            "headline": "Farklı Modeller Listeleniyor — Önce Modeli Seç",
            "summary": (
                f"Sonuçlar {cheapest_price:,.0f} TL ile {highest_price:,.0f} TL arasında farklı model ve "
                f"boyutları kapsıyor; bu yüzden tek bir fırsat puanı vermiyoruz. Marka/model ekleyerek "
                f"(ör. \"{query} + marka\") aynı ürünün mağazalar arası fiyatını net görebilirsin."
            ),
            "store_count": store_count,
            "offer_count": n,
            "cheapest_price": round(cheapest_price, 2),
            "cheapest_store": cheapest_item.get("source") or "",
            "cheapest_url": cheapest_item.get("url") or "",
            "cheapest_title": cheapest_item.get("title") or "",
            "median_price": round(median_price, 2),
            "average_price": round(avg_price, 2),
            "highest_price": round(highest_price, 2),
            "highest_store": highest_item.get("source") or "",
            "max_savings_tl": 0.0,
            "max_savings_pct": 0.0,
            "median_savings_tl": 0.0,
            "median_savings_pct": 0.0,
            "fake_discount_count": fake_discount_count,
            "real_discount_count": real_discount_count,
            "heterogeneous": True,
        }

    if score >= 80:
        verdict = "AL"
        badge_color = "green"
        headline = "Gerçek Fırsat — Şimdi Alınır!"
        if max_savings_tl >= 10:
            summary = (
                f"En ucuz seçenek ({cheapest_store_name}) piyasa medyanının %{median_savings_pct:.0f} altında. "
                f"En pahalı satıcı yerine en ucuzunu seçersen tam {max_savings_tl:,.2f} TL (%{max_savings_pct:.0f}) cebinde kalır."
            )
        else:
            summary = (
                f"{cheapest_store_name} şu an piyasa ortalamasının altında gerçek bir fiyat avantajı sunuyor."
            )
    elif score >= 65:
        verdict = "MAKUL"
        badge_color = "blue"
        headline = "Adil Piyasa Fiyatı — Alınabilir"
        if max_savings_tl >= 10:
            summary = (
                f"Fiyatlar piyasa normlarında. {cheapest_store_name} üzerinden alarak en pahalı satıcıya göre "
                f"{max_savings_tl:,.2f} TL tasarruf edebilirsin."
            )
        else:
            summary = (
                f"Mağazalar arası fiyatlar dengeli ve şişirilmiş fiyat görünmüyor. İhtiyacın varsa {cheapest_store_name} tercih edilebilir."
            )
    elif score >= 50:
        verdict = "BEKLE"
        badge_color = "amber"
        headline = "Fiyatlar Yüksek veya Dalgalı — Radara Ekle"
        summary = (
            "Şu an belirgin bir indirim fırsatı yok veya satıcı fiyatları birbirine çok yakın/yüksek. "
            "Acil değilse 'Radara Ekle' butonuna basıp fiyat düştüğünde bildirim alabilirsin."
        )
    else:
        verdict = "ALMA"
        badge_color = "red"
        headline = "Şişirilmiş Fiyat / Sahte İndirim Riski!"
        summary = (
            "İncelenen fiyat piyasa ortalamasının üzerinde veya sözde indirim (şişirilmiş eski fiyat) içeriyor. "
            "Bu fiyattan almak yerine listedeki en ucuz alternatife yönel veya fiyat düşüşünü bekle."
        )

    return {
        "available": True,
        "verdict": verdict,
        "score": score,
        "badge_color": badge_color,
        "headline": headline,
        "summary": summary,
        "store_count": store_count,
        "offer_count": n,
        "cheapest_price": round(cheapest_price, 2),
        "cheapest_store": cheapest_item.get("source") or "",
        "cheapest_url": cheapest_item.get("url") or "",
        "cheapest_title": cheapest_item.get("title") or "",
        "median_price": round(median_price, 2),
        "average_price": round(avg_price, 2),
        "highest_price": round(highest_price, 2),
        "highest_store": highest_item.get("source") or "",
        "max_savings_tl": max_savings_tl,
        "max_savings_pct": max_savings_pct,
        "median_savings_tl": median_savings_tl,
        "median_savings_pct": median_savings_pct,
        "fake_discount_count": fake_discount_count,
        "real_discount_count": real_discount_count,
    }


def generate_search_suggestion(query: str) -> str | None:
    query_lower = query.lower().strip()
    if not query_lower:
        return None
        
    synonyms = {
        "sut": "süt",
        "sampuan": "şampuan",
        "yogurt": "yoğurt",
        "pirinc": "pirinç",
        "seker": "şeker",
        "cay": "çay",
        "ipone": "iphone",
        "iphne": "iphone",
        "ipon": "iphone",
        "ayfon": "iphone",
        "samung": "samsung",
        "samsun": "samsung",
        "karacaa": "karaca",
        "karca": "karaca",
        "vestel": "televizyon",
        "arcelik": "çamaşır makinesi",
        "arçelik": "çamaşır makinesi",
        "proteinocean": "protein tozu",
        "supplementler": "protein tozu",
        "aple": "apple",
        "adidas": "ayakkabı",
        "nike": "ayakkabı",
        "macbok": "macbook",
        "asuz": "asus",
        "lenova": "lenovo",
        "xioami": "xiaomi",
        "huavei": "huawei",
        "gübeş": "güneş",
        "gözlügü": "gözlüğü",
        "ayakkabi": "ayakkabı",
        "kullaklık": "kulaklık"
    }
    
    # Yalnizca TAM kelime eslesmesi: "samsun" -> "samsung" duzeltmesi zaten dogru
    # yazilmis "samsung" icinde calisip "samsungg" uretiyordu.
    tokens = query_lower.split()
    if any(t in synonyms for t in tokens):
        return " ".join(synonyms.get(t, t) for t in tokens)

    match = re.search(r"(\b[a-zA-Z\s]+)\s+(\d+)\b", query)
    if match:
        name = match.group(1).strip()
        num = int(match.group(2))

        # Yalnizca bilinen "en son model" kisitlari. Eskiden her sayili sorgu
        # bir eksiltiliyordu ("airpods pro 2" -> "airpods pro 1"): kullaniciya
        # var olmayan/istemedigi model oneriliyordu.
        if name.lower() == "iphone" and num > 17:
            return f"{name} 17"

    words = query.split()
    if len(words) > 1:
        return " ".join(words[:-1])
        
    return None


_GB_DEVICE_RE = re.compile(
    r"telefon|iphone|galaxy|redmi|xiaomi|huawei|oppo|realme|honor|laptop|notebook|dizüstü|dizustu|"
    r"tablet|ipad|bilgisayar|macbook|konsol|playstation|ps5|xbox|switch|televizyon|\btv\b|saat|watch|kamera"
)
_GB_STORAGE_RE = re.compile(
    r"\bssd\b|\bhdd\b|harddisk|hard disk|usb bellek|flash bellek|flash disk|hafıza kartı|hafiza karti|"
    r"micro ?sd|\bsd kart|memory card|\bm\.2\b|nvme"
)


def extract_volume_info(title: str) -> tuple[float, str] | None:
    if not title:
        return None
    title_lower = title.lower()

    # Coklu paket carpani: "4'lü 1 Lt" aslinda 4 L'dir. Carpan olmadan birim
    # fiyat 4 kat sisiyordu (649,90 TL "1 L" sanilip 649,90 TL/L gibi).
    from app.brands import extract_pack_count
    pack = extract_pack_count(title) or 1
    # "6x1 L", "12 x 0,5 L", "4x80 g": çarpanlı paket (audit #6/#71).
    _mx = re.search(r"\b(\d{1,2})\s*[x×]\s*(\d+(?:[\.,]\d+)?)\s*(l|lt|litre|ml|kg|g|gr|gram)\b", title_lower)
    if _mx:
        try:
            _cnt = int(_mx.group(1)); _amt = float(_mx.group(2).replace(",", "."))
            _u = _mx.group(3)
            if 2 <= _cnt <= 48 and _amt > 0:
                if _u in ("l", "lt", "litre"):
                    return _cnt * _amt, "L"
                if _u == "ml":
                    return _cnt * _amt / 1000.0, "L"
                if _u == "kg":
                    return _cnt * _amt, "kg"
                return _cnt * _amt / 1000.0, "kg"
        except ValueError:
            pass

    # 1. Litre/ML eşlemeleri
    match_l = re.search(r"(\d+(?:[\.,]\d+)?)\s*(?:l|lt|litre)\b", title_lower)
    if match_l:
        try:
            val = float(match_l.group(1).replace(",", "."))
            if val > 0:
                return val * pack, "L"
        except ValueError:
            pass

    match_ml = re.search(r"(\d+(?:[\.,]\d+)?)\s*(?:ml|mililitre)\b", title_lower)
    if match_ml:
        try:
            val = float(match_ml.group(1).replace(",", "."))
            if val > 0:
                return val * pack / 1000.0, "L"
        except ValueError:
            pass

    # 2. Kilogram/Gram eşlemeleri
    match_kg = re.search(r"(\d+(?:[\.,]\d+)?)\s*(?:kg|kgr|kilogram|kilo)\b", title_lower)
    if match_kg:
        try:
            val = float(match_kg.group(1).replace(",", "."))
            if val > 0:
                return val * pack, "kg"
        except ValueError:
            pass

    match_g = re.search(r"(\d+(?:[\.,]\d+)?)\s*(?:g|gr|gram)\b", title_lower)  # pack carpani asagida
    # "5G"/"4G"/"3G" gibi mobil ağ nesli ifadeleri yanlislikla gram olarak
    # eslesip (orn. "Samsung Galaxy A17 5G" -> 5 gram, 0.005 kg gibi
    # anlamsiz bir birim fiyat) telefon/tablet urunlerinde saçma
    # "kg basina fiyat" gostermesine yol aciyordu -- bu ozel durumu ele.
    is_network_gen = bool(match_g) and re.fullmatch(r"[2-5]\s*g", match_g.group(0))
    if match_g and not is_network_gen:
        try:
            val = float(match_g.group(1).replace(",", "."))
            if val > 0:
                return val * pack / 1000.0, "kg"
        except ValueError:
            pass

    # 3. GB/TB eşlemeleri (Elektronik Kapasite). ₺/GB yalnız depolama
    # ürünlerinde (SSD, USB bellek, hafıza kartı) anlamlı; telefon/laptop/
    # konsolda "₺433/GB" ve "Birim Fiyat Riski" yanıltıcıydı.
    is_device = bool(_GB_DEVICE_RE.search(title_lower)) and not _GB_STORAGE_RE.search(title_lower)
    match_tb = None if is_device else re.search(r"(\d+(?:[\.,]\d+)?)\s*(?:tb|terabayt)\b", title_lower)
    if match_tb:
        try:
            val = float(match_tb.group(1).replace(",", "."))
            if val > 0:
                return val * 1000.0, "GB"
        except ValueError:
            pass

    # Telefon/tablet basliklarinda genelde hem RAM hem depolama GB olarak
    # gecer (orn. "8GB RAM, 256GB Hafiza") -- ilk eslesmeyi (soldan) almak
    # cogunlukla daha kucuk olan RAM'i seçip birim fiyati yanlis hesaplar.
    # En buyuk GB degeri (depolama) daha anlamli bir karsilastirma sagliyor.
    gb_matches = [] if is_device else re.findall(r"(\d+(?:[\.,]\d+)?)\s*(?:gb|gigabayt)\b", title_lower)
    if gb_matches:
        try:
            val = max(float(m.replace(",", ".")) for m in gb_matches)
            if val > 0:
                return val, "GB"
        except ValueError:
            pass

    # 4. Servis/Porsiyon eşlemeleri (Sporcu Gıdaları)
    match_serv = re.search(r"(\d+(?:[\.,]\d+)?)\s*(?:servis|porsiyon)\b", title_lower)
    if match_serv:
        try:
            val = float(match_serv.group(1).replace(",", "."))
            if val > 0:
                return val, "servis"
        except ValueError:
            pass

    # 5. Sayılabilir birimler: yıkama, rulo, yaprak, adet.
    for _pat, _unit in (
        (r"(\d+)\s*(?:yıkama|yikama)\b", "yıkama"),
        (r"(\d+)\s*rulo\b", "rulo"),
        (r"(\d+)\s*(?:yaprak|çekim|cekim)\b", "yaprak"),
        (r"(\d+)\s*(?:adet|ad\.|pcs|parça|parca|tablet|kapsül|kapsul)\b", "adet"),
    ):
        _m = re.search(_pat, title_lower)
        if _m:
            val = float(_m.group(1))
            if val > 0:
                # "3'lü paket 100 yaprak" = 300 yaprak; "60 adet" kendi başına adettir.
                mult = pack if (_unit in ("rulo", "yaprak", "yıkama") and pack > 1 and pack != val) else 1
                return val * mult, _unit

    # 6. Adet/Çoklu Paket eşlemeleri (Giyim/Moda, Kozmetik, mutfak setleri)
    match_pack = re.search(r"(\d+)\s*(?:'li|'lı|'lu|'lü|’li|’lı|’lu|’lü|li|lı|lu|lü)\b(?:\s*(?:paket|set|adet|ürün|takım))?", title_lower)
    if match_pack:
        try:
            val = float(match_pack.group(1))
            if 2 <= val <= 500:
                return val, "adet"
        except ValueError:
            pass

    return None


_UNIT_LABELS = {
    "L": "₺/L", "kg": "₺/kg", "GB": "₺/GB", "servis": "₺/servis",
    "adet": "₺/adet", "yıkama": "₺/yıkama", "rulo": "₺/rulo", "yaprak": "₺/yaprak",
}


def unit_label(unit: str | None) -> str | None:
    return _UNIT_LABELS.get(unit or "")


# Yerel barkod tohumu: yalnız doğrulanmış kayıtlar. Eski tablo 31 kayıttı ve
# 19'unun EAN kontrol hanesi geçersizdi (gerçek bir taramada asla okunamaz,
# yalnız arayüzdeki "örnek ürün" listesinden seçilebilen uydurma kodlar);
# kontrol edilebilenlerden Coca-Cola da yanlış hacimle (1 L; gerçekte 330 ml)
# kayıtlıydı. Diğer barkodlar gerçek kaynaklardan (Open Food Facts,
# UPCitemdb, kullanıcı kaydı) çözülür.
BARCODE_DATABASE = {
    "5449000000996": {"title": "Coca-Cola Original 330 ml", "brand": "Coca-Cola", "search_query": "Coca Cola 330 ml"},
}


def is_valid_gtin(code: str) -> bool:
    """EAN-8 / UPC-A (12) / EAN-13 kontrol hanesi doğrulaması."""
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(digits) not in (8, 12, 13):
        return False
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def search_gamegaraj(query: str) -> list[dict]:
    try:
        url = f"https://www.gamegaraj.com/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.gamegaraj.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "gamegaraj", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_ofissepeti(query: str) -> list[dict]:
    try:
        url = f"https://www.ofissepeti.com/ara?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.ofissepeti.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "ofissepeti", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_muzikdunyasi(query: str) -> list[dict]:
    try:
        url = f"https://www.muzikdunyasi.com/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], .product")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.muzikdunyasi.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "muzikdunyasi", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_reebok(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "reebok", "https://www.reebok.com.tr/search?q={}", render_js=False, timeout=12)

def search_bershka(query: str) -> list[dict]:
    """ScrapingBee render_js ile JSON-LD araması."""
    return _scrape_jsonld_helper(query, "bershka", "https://www.bershka.com/tr/search?q={}", render_js=True, timeout=15)

def search_ulker(query: str) -> list[dict]:
    try:
        url = f"https://www.ulker.com.tr/tr/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el:
                continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None:
                continue
            if price <= 0:
                continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.ulker.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "ulker", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_lego(query: str) -> list[dict]:
    """LEGO TR — URL doğru (lego.tr'ye yönleniyor, statik HTML'de gerçek
    fiyatlar var) ama eski selector'lar sitenin güncel yapısıyla eşleşmiyordu.
    Paylaşılan sezgisel fiyat-kart tarayıcısına geçirildi."""
    return _scrape_jsonld_helper(query, "lego", "https://www.lego.com/tr-tr/search?q={}", render_js=False, timeout=12)


def search_epson(query: str) -> list[dict]:
    """epson — statik HTML'de yeterli ürün verisi bulunamadı, ScrapingBee
    render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "epson", "https://www.epson.com.tr/search?q={}", render_js=True, timeout=15)


def search_sarar(query: str) -> list[dict]:
    """Sarar — URL doğru, eski selector'lar sitenin güncel yapısıyla
    eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "sarar", "https://www.sarar.com/arama?q={}", render_js=False, timeout=12)


def search_damattween(query: str) -> list[dict]:
    """DamatTween — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "damattween", "https://www.damattween.com/search?q={}", render_js=True, timeout=15)


def search_yargici(query: str) -> list[dict]:
    """Yargıcı ürün araması — JSON-LD ItemList."""
    try:
        url = f"https://www.yargici.com/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "{}")
                items = data.get("itemListElement", [])
                if not items:
                    continue
                for item in items[:10]:
                    prod = item.get("item", item)
                    name = prod.get("name", "")
                    if not name:
                        continue
                    offers = prod.get("offers", {})
                    if isinstance(offers, list):
                        offers = offers[0]
                    try:
                        price = float(str(offers.get("price", 0)).replace(",", "."))
                    except Exception:
                        continue
                    if price <= 0:
                        continue
                    prod_url = prod.get("url", "")
                    image = prod.get("image", "")
                    if isinstance(image, list):
                        image = image[0] if image else ""
                    results.append({
                        "title": name, "price": price, "original_price": None,
                        "image_url": image, "source": "yargici", "url": prod_url,
                        "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                    })
                if results:
                    break
            except Exception:
                continue
        return results
    except Exception:
        return []


def search_sony(query: str) -> list[dict]:
    """Sony TR — doğrudan istekte 403 (bot koruması) alıyor, ScrapingBee
    render_js=True ile dener; paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "sony", "https://www.sony.com.tr/search?q={}", render_js=True, timeout=15)


def search_lg(query: str) -> list[dict]:
    """LG TR — URL doğru, statik HTML'de gerçek fiyat var, eski selector'lar
    eşleşmiyordu — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "lg", "https://www.lg.com/tr/search/?search={}", render_js=False, timeout=12)


def search_canon(query: str) -> list[dict]:
    """Canon TR — doğrudan istekte 403 (bot koruması) alıyor, ScrapingBee
    render_js=True ile dener; paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "canon", "https://www.canon.com.tr/search?q={}", render_js=True, timeout=15)


def search_oyundeposu(query: str) -> list[dict]:
    try:
        url = f"https://www.oyundeposu.com.tr/?s={urllib.parse.quote_plus(query)}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product, .product-item, [class*='product-card']")[:10]:
            name_el = item.select_one("[class*='title'], [class*='name'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name: continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el: continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None: continue
            if price <= 0: continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.oyundeposu.com.tr{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "oyundeposu", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_frigg(query: str) -> list[dict]:
    """Frigg — WordPress/WooCommerce arama URL'si doğru, eski selector'lar
    eşleşmiyordu. Paylaşılan sezgisel fiyat-kart tarayıcısına geçirildi."""
    return _scrape_jsonld_helper(query, "frigg", "https://www.frigg.com.tr/?s={}", render_js=False, timeout=12)


def search_asusrog(query: str) -> list[dict]:
    """ASUS ROG — statik HTML'de yeterli ürün verisi bulunamadı,
    ScrapingBee render_js=True ile dener."""
    return _scrape_jsonld_helper(query, "asusrog", "https://rog.asus.com/tr/search/?q={}", render_js=True, timeout=15)


def search_melodika(query: str) -> list[dict]:
    try:
        url = f"https://www.melodika.net/?s={urllib.parse.quote_plus(query)}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product, .product-item, [class*='product-card']")[:10]:
            name_el = item.select_one("[class*='title'], [class*='name'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name: continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el: continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None: continue
            if price <= 0: continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.melodika.net{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "melodika", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_ufukkirtasiye(query: str) -> list[dict]:
    """ufukkirtasiye — paylaşılan sezgisel tarayıcıya geçirildi."""
    return _scrape_jsonld_helper(query, "ufukkirtasiye", "https://www.ufukkirtasiye.com/search?q={}", render_js=True, timeout=15)


def search_evpet(query: str) -> list[dict]:
    try:
        url = f"https://www.evpet.com/search?q={urllib.parse.quote_plus(query)}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name: continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el: continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None: continue
            if price <= 0: continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.evpet.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "evpet", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_zopet(query: str) -> list[dict]:
    try:
        url = f"https://www.zopet.com/search?q={urllib.parse.quote_plus(query)}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name: continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el: continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None: continue
            if price <= 0: continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.zopet.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "zopet", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_petbis(query: str) -> list[dict]:
    try:
        url = f"https://www.petbis.com/search?q={urllib.parse.quote_plus(query)}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9", "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select(".product-item, [class*='product-card'], [class*='ProductCard']")[:10]:
            name_el = item.select_one("[class*='name'], [class*='title'], h3")
            name = name_el.get_text(strip=True) if name_el else ""
            if not name: continue
            price_el = item.select_one("[class*='price'], .price")
            if not price_el: continue
            price = parse_price(price_el.get_text(" ", strip=True))
            if price is None: continue
            if price <= 0: continue
            link_el = item.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            prod_url = f"https://www.petbis.com{href}" if href.startswith("/") else href
            img_el = item.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({"title": name, "price": price, "original_price": None, "image_url": img, "source": "petbis", "url": prod_url, "labels": ["Önerilen"], "extra_info": {"out_of_stock": False}})
        return results
    except Exception:
        return []


def search_kinetix(query: str) -> list[dict]:
    """Kinetix ürün araması — JSON-LD ItemList (ikinci script)."""
    try:
        url = f"https://www.kinetix.com.tr/search?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "{}")
                if data.get("@type") != "ItemList":
                    continue
                items = data.get("itemListElement", [])
                for item in items[:10]:
                    prod = item.get("item", item)
                    name = prod.get("name", "")
                    if not name:
                        continue
                    offers = prod.get("offers", {})
                    if isinstance(offers, list):
                        offers = offers[0]
                    try:
                        price = float(str(offers.get("price", 0)).replace(",", "."))
                    except Exception:
                        continue
                    if price <= 0:
                        continue
                    prod_url = prod.get("url", "")
                    image = prod.get("image", "")
                    if isinstance(image, list):
                        image = image[0] if image else ""
                    results.append({
                        "title": name, "price": price, "original_price": None,
                        "image_url": image, "source": "kinetix", "url": prod_url,
                        "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                    })
                if results:
                    break
            except Exception:
                continue
        return results
    except Exception:
        return []


# ── 2026-07-13: "yakında" listesinden aktif edilmeye aday yeni scraper'lar ──
# Hepsi paylasilan _scrape_jsonld_itemlist uzerinden calisiyor (render_js=True
# -- domain kontrolu curl ile yapildi ama cogu site JS-SPA oldugu icin
# gercek fiyat verisi ancak ScrapingBee render sonrasi test edilebilir).
# Canliya cikinca gunluk scraper_healthcheck.py otomatik dogruluyor --
# "HAZIR" rozeti cikana kadar admin panelden takip edilmeli.

def search_koton(query: str) -> list[dict]:
    """Koton — React SPA, render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "koton", "https://www.koton.com/arama?q={}", render_js=True, timeout=15)

def search_kigili(query: str) -> list[dict]:
    """Kiğılı — SPA, render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "kigili", "https://www.kigili.com/arama?q={}", render_js=True, timeout=15)

def search_mac(query: str) -> list[dict]:
    """MAC Cosmetics — SPA, render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "mac", "https://www.maccosmetics.com.tr/search?q={}", render_js=True, timeout=15)

def search_instreet(query: str) -> list[dict]:
    """In Street — SPA, render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "instreet", "https://www.instreet.com.tr/arama?q={}", render_js=True, timeout=15)

def search_pullandbear(query: str) -> list[dict]:
    """Pull&Bear — Inditex grubu SPA, render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "pullandbear", "https://www.pullandbear.com/tr/search?q={}", render_js=True, timeout=15)

def search_stradivarius(query: str) -> list[dict]:
    """Stradivarius — Inditex grubu SPA, render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "stradivarius", "https://www.stradivarius.com/tr/search?q={}", render_js=True, timeout=15)

def search_massimodutti(query: str) -> list[dict]:
    """Massimo Dutti — Inditex grubu SPA, render_js=True gerekiyor."""
    return _scrape_jsonld_helper(query, "massimodutti", "https://www.massimodutti.com/tr/search?q={}", render_js=True, timeout=15)

def search_hatemoglu(query: str) -> list[dict]:
    """Hatemoğlu — domain hatemoglu.com (hatemoglu.com.tr yönleniyor)."""
    return _scrape_jsonld_helper(query, "hatemoglu", "https://www.hatemoglu.com/arama?q={}", render_js=True, timeout=15)

def search_machka(query: str) -> list[dict]:
    """Machka — statik HTML'de JSON-LD dogrulandi (curl ile 200 + ld+json)."""
    return _scrape_jsonld_helper(query, "machka", "https://www.machka.com.tr/arama?q={}", render_js=False, timeout=12)

def search_suvari(query: str) -> list[dict]:
    """Süvari — render_js=True gerekiyor (ilk denemede yönlendirme cikti)."""
    return _scrape_jsonld_helper(query, "suvari", "https://www.suvari.com.tr/arama?q={}", render_js=True, timeout=15)

def search_tudors(query: str) -> list[dict]:
    """Tudors — domain tudors.com (tudors.com.tr calismiyordu)."""
    return _scrape_jsonld_helper(query, "tudors", "https://www.tudors.com/arama?q={}", render_js=True, timeout=15)

def search_ipekyol(query: str) -> list[dict]:
    """İpekyol — arama sayfasi Next.js SSR; sayfadaki __NEXT_DATA__ script'i
    icinde props.pageProps.data.response.products altinda gercek urun listesi
    (basePrice/discountPrice/salesPrice, routePath, documents[].filePath) hazir
    JSON olarak geliyor. JSON-LD'deki ItemList sadece isim/url iceriyordu (fiyatsiz);
    __NEXT_DATA__ ise dogrudan fiyat verisi tasidigi icin render_js/ScrapingBee
    gerekmeden, duz requests.get ile guvenilir sonuc alinabiliyor."""
    try:
        url = f"https://www.ipekyol.com.tr/arama?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        }
        r = requests.get(url, headers=headers, timeout=12)
        if not r.ok:
            return []
        m = re.search(
            r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
            r.text, re.S
        )
        if not m:
            return []
        try:
            data = json.loads(m.group(1))
        except Exception:
            return []
        products = (
            data.get("props", {})
            .get("pageProps", {})
            .get("data", {})
            .get("response", {})
            .get("products", [])
        )
        results = []
        for p in products[:12]:
            route_path = p.get("routePath")
            if not route_path:
                continue
            sales_price = p.get("salesPrice") or p.get("discountPrice") or p.get("basePrice")
            base_price = p.get("basePrice")
            try:
                price = float(sales_price)
            except (TypeError, ValueError):
                continue
            if price <= 0:
                continue
            try:
                original_price = float(base_price) if base_price and float(base_price) > price else None
            except (TypeError, ValueError):
                original_price = None
            name_parts = [p.get("name", ""), p.get("shortName", "")]
            title = " ".join(part for part in name_parts if part).strip() or p.get("name", "")
            if not title:
                continue
            docs = p.get("documents") or []
            image = ""
            if docs:
                file_path = docs[0].get("filePath", "")
                if file_path:
                    image = f"https://ipekyol.sm.mncdn.com/mnresize/750/-{file_path}"
            results.append({
                "title": title, "price": price, "original_price": original_price,
                "image_url": image, "source": "ipekyol",
                "url": f"https://www.ipekyol.com.tr/urun/{route_path}",
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                "verified": True,
            })
        return results
    except Exception:
        return []

def search_deichmann(query: str) -> list[dict]:
    """Deichmann Türkiye — dogru yol /tr-tr altinda."""
    return _scrape_jsonld_helper(query, "deichmann", "https://www.deichmann.com/tr-tr/search?q={}", render_js=True, timeout=15)

def search_troy(query: str) -> list[dict]:
    """Troy (ayakkabi) — domain troy.com.tr."""
    return _scrape_jsonld_helper(query, "troy", "https://www.troy.com.tr/arama?q={}", render_js=True, timeout=15)

def search_bernardo(query: str) -> list[dict]:
    """Bernardo — ayakkabi/deri, render_js=True."""
    return _scrape_jsonld_helper(query, "bernardo", "https://www.bernardo.com.tr/arama?q={}", render_js=True, timeout=15)

def search_linens(query: str) -> list[dict]:
    """Linens — ev tekstili, render_js=True."""
    return _scrape_jsonld_helper(query, "linens", "https://www.linens.com.tr/arama?q={}", render_js=True, timeout=15)

def search_pasabahce(query: str) -> list[dict]:
    """Paşabahçe — cam/kristal ev urunleri, render_js=True."""
    return _scrape_jsonld_helper(query, "pasabahce", "https://www.pasabahce.com.tr/arama?q={}", render_js=True, timeout=15)

def search_porland(query: str) -> list[dict]:
    """Porland — porselen/servis takimlari, render_js=True."""
    return _scrape_jsonld_helper(query, "porland", "https://www.porland.com.tr/arama?q={}", render_js=True, timeout=15)

def search_tekzen(query: str) -> list[dict]:
    """Tekzen — yapi/bahce market, render_js=True."""
    return _scrape_jsonld_helper(query, "tekzen", "https://www.tekzen.com.tr/arama?q={}", render_js=True, timeout=15)

def search_hakmar(query: str) -> list[dict]:
    """Hakmar — market zinciri, render_js=True."""
    return _scrape_jsonld_helper(query, "hakmar", "https://www.hakmar.com.tr/arama?q={}", render_js=True, timeout=15)

def search_happycenter(query: str) -> list[dict]:
    """Happy Center — market zinciri, render_js=True."""
    return _scrape_jsonld_helper(query, "happycenter", "https://www.happycenter.com.tr/arama?q={}", render_js=True, timeout=15)

def search_jumbo(query: str) -> list[dict]:
    """Jumbo — market zinciri, render_js=True."""
    return _scrape_jsonld_helper(query, "jumbo", "https://www.jumbo.com.tr/arama?q={}", render_js=True, timeout=15)

def search_mopas(query: str) -> list[dict]:
    """Mopaş — market zinciri, render_js=True."""
    return _scrape_jsonld_helper(query, "mopas", "https://www.mopas.com.tr/arama?q={}", render_js=True, timeout=15)

def search_onurmarket(query: str) -> list[dict]:
    """Onur Market — market zinciri, render_js=True."""
    return _scrape_jsonld_helper(query, "onurmarket", "https://www.onurmarket.com/arama?q={}", render_js=True, timeout=15)

def search_yvesrocher(query: str) -> list[dict]:
    """Yves Rocher — dogrudan istekte bot korumasi (403), render_js=True sart."""
    return _scrape_jsonld_helper(query, "yvesrocher", "https://www.yvesrocher.com.tr/arama?q={}", render_js=True, timeout=15)

def search_eveshop(query: str) -> list[dict]:
    """Eve Shop — kozmetik, render_js=True."""
    return _scrape_jsonld_helper(query, "eveshop", "https://www.eveshop.com.tr/arama?q={}", render_js=True, timeout=15)

def search_atasunoptik(query: str) -> list[dict]:
    """Atasun Optik — render_js=True."""
    return _scrape_jsonld_helper(query, "atasunoptik", "https://www.atasunoptik.com.tr/arama?q={}", render_js=True, timeout=15)

def search_mertoptik(query: str) -> list[dict]:
    """Mert Optik — domain mertoptik.com, render_js=True."""
    return _scrape_jsonld_helper(query, "mertoptik", "https://www.mertoptik.com/arama?q={}", render_js=True, timeout=15)

def search_babymall(query: str) -> list[dict]:
    """BabyMall — anne/bebek urunleri, render_js=True."""
    return _scrape_jsonld_helper(query, "babymall", "https://www.babymall.com.tr/arama?q={}", render_js=True, timeout=15)

def search_gnc(query: str) -> list[dict]:
    """GNC Türkiye — takviye/vitamin, render_js=True."""
    return _scrape_jsonld_helper(query, "gnc", "https://www.gnc.com.tr/arama?q={}", render_js=True, timeout=15)

def search_ozdilek(query: str) -> list[dict]:
    """Özdilek — AVM/tekstil, render_js=True."""
    return _scrape_jsonld_helper(query, "ozdilek", "https://www.ozdilek.com.tr/arama?q={}", render_js=True, timeout=15)

def search_superstep(query: str) -> list[dict]:
    """SuperStep — spor ayakkabi, render_js=True."""
    return _scrape_jsonld_helper(query, "superstep", "https://www.superstep.com.tr/arama?q={}", render_js=True, timeout=15)


# ── 2026-07-16: bolgesel/kucuk magazalar (Turkpatent arastirmasindan) ──
# Domain'ler curl ile 200 + title/ld+json eslesmesiyle daha once dogrulanmisti.
# Bu blokta arama sayfasi format+veri yapisi teker teker curl edilerek kontrol
# edildi; sadece gercek fiyat verisi bulunanlar icin kod yazildi.

def search_gurgencler(query: str) -> list[dict]:
    """Gürgençler (Apple Premium Partner) — Magento tabanli, arama sonuc sayfasinda
    JSON-LD ItemList yok ama sayfa icine gomulu `window.insider_object.listing.items`
    JS objesi (Insider pazarlama entegrasyonu) name/unit_sale_price/url/image alanlariyla
    dogrudan urun listesini iceriyor -- render gerekmeden duz requests ile okunuyor."""
    try:
        url = f"https://www.gurgencler.com.tr/catalogsearch/result/?q={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=12)
        if not r.ok:
            return []
        m = re.search(r'window\.insider_object\.listing\s*=\s*(\{.*?\});', r.text, re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(1))
        except Exception:
            return []
        results = []
        for item in data.get("items", [])[:10]:
            name = (item.get("name") or "").replace("\xa0", " ").strip()
            if not name:
                continue
            price = item.get("unit_sale_price") or item.get("unit_price")
            try:
                price = float(price)
            except Exception:
                continue
            if price <= 0:
                continue
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": item.get("product_image_url", ""), "source": "gurgencler",
                "url": item.get("url", ""), "labels": ["Önerilen"],
                "extra_info": {"out_of_stock": item.get("stock", 1) == 0},
                "verified": True,
            })
        return results
    except Exception:
        return []


def search_cetmen(query: str) -> list[dict]:
    """Çetmen Mobilya — Drupal tabanli site, arama /tr/arama?search_api_fulltext=
    JSON-LD yok, urunler `.views-row` icinde `.tc-title span` (baslik) ve
    `.p-price` (indirimli fiyat, `.p-list-price` orijinal fiyat) siniflariyla
    DOM'da duz metin olarak geliyor -- custom BeautifulSoup parser gerekiyor."""
    try:
        url = f"https://www.cetmen.com.tr/tr/arama?search_api_fulltext={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=12)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for row in soup.select(".views-row")[:10]:
            title_el = row.select_one(".tc-title span")
            price_el = row.select_one(".p-price")
            link_el = row.select_one("a[href]")
            if not title_el or not price_el or not link_el:
                continue
            name = title_el.get_text(strip=True)
            price_text = price_el.get_text(strip=True)
            price_num = re.sub(r"[^\d,\.]", "", price_text).replace(".", "").replace(",", ".")
            try:
                price = float(price_num)
            except Exception:
                continue
            if price <= 0:
                continue
            href = link_el.get("href", "")
            if href.startswith("/"):
                href = "https://www.cetmen.com.tr" + href
            orig_el = row.select_one(".p-list-price")
            orig_price = None
            if orig_el:
                orig_num = re.sub(r"[^\d,\.]", "", orig_el.get_text(strip=True)).replace(".", "").replace(",", ".")
                try:
                    orig_price = float(orig_num)
                except Exception:
                    orig_price = None
            img_el = row.select_one("img")
            img = img_el.get("src", "") if img_el else ""
            if img.startswith("/"):
                img = "https://www.cetmen.com.tr" + img
            results.append({
                "title": name, "price": price, "original_price": orig_price,
                "image_url": img, "source": "cetmen", "url": href,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                "verified": True,
            })
        return results
    except Exception:
        return []


def search_sevil(query: str) -> list[dict]:
    """Sevil Parfümeri — Magento tabanli, /catalogsearch/result/?q= adresinde
    JSON-LD ItemList yok (sadece Breadcrumb/Website turu var), urunler
    `li.item.product.product-item` kartlarinda `a.product-item-link` (baslik)
    ve `span.price-wrapper[data-price-amount]` (fiyat, kurus/virgul yok, dogrudan
    sayisal) ile DOM'da geliyor -- custom BeautifulSoup parser."""
    try:
        url = f"https://www.sevil.com.tr/catalogsearch/result/?q={urllib.parse.quote_plus(query)}"
        r = requests.get(url, headers=_STD_HEADERS, timeout=12)
        if not r.ok:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for item in soup.select("li.item.product.product-item")[:10]:
            link_el = item.select_one("a.product-item-link")
            price_el = item.select_one("span.price-wrapper[data-price-amount]")
            if not link_el or not price_el:
                continue
            name = link_el.get_text(strip=True)
            try:
                price = float(price_el.get("data-price-amount", "0"))
            except Exception:
                continue
            if price <= 0:
                continue
            href = link_el.get("href", "")
            img_el = item.select_one("img.product-image-photo")
            img = (img_el.get("data-src") or img_el.get("src", "")) if img_el else ""
            results.append({
                "title": name, "price": price, "original_price": None,
                "image_url": img, "source": "sevil", "url": href,
                "labels": ["Önerilen"], "extra_info": {"out_of_stock": False},
                "verified": True,
            })
        return results
    except Exception:
        return []


def search_ozsanal(query: str) -> list[dict]:
    """Özşanal (taksitli AVM) — /arama?q= adresinde JSON-LD ItemList/Product/Offer
    dogrulandi, duz requests.get ile 200 donuyor, render gerekmiyor."""
    return _scrape_jsonld_helper(query, "ozsanal", "https://www.ozsanal.com/arama?q={}", render_js=False, timeout=12)


def search_joker(query: str) -> list[dict]:
    """Joker Baby — T-Soft altyapili, /arama?q= adresinde JSON-LD ItemList/Product/Offer
    dogrulandi, duz requests.get ile 200 donuyor, render gerekmiyor."""
    return _scrape_jsonld_helper(query, "joker", "https://www.joker.com.tr/arama?q={}", render_js=False, timeout=12)

# ATLANANLAR (kod yazilmadi, sebep):
# - Yiğit AVM (yigitalisveris.com.tr): Ticimax altyapili, arama sayfasi
#   (/Arama?q=) Handlebars template'leri iceriyor, urun listesi JS/AJAX ile
#   sonradan doluyor; statik HTML'de ne ld+json ne fiyat var. Emin olunamadi.
# - Elegance Optik (eleganceos.com.tr) / Opmar Optik (opmar.com.tr): Ayni
#   Ticimax altyapisi, anasayfada ld+json var ama arama sonuc sayfasinda YOK
#   (JS-SPA render sonrasi olusuyor) -- "JS-SPA + ld+json yok" kurali geregi atlandi.
# - Çağrı Market (cagri.com): React SPA, statik HTML'de arama formu/ld+json yok,
#   API endpoint'i tespit edilemedi.
# - FİLE (file.com.tr): ASP.NET WebForms postback tabanli (form1/__doPostBack),
#   GET ile calisan bir arama URL'si bulunamadi, yapi belirsiz.
# - Hisar (hisar.com.tr): /arama?q= sayfasi statik urun karti veriyor ama fiyat
#   alani (`.product-bottom-line`) bos -- fiyat JS/AJAX ile sonradan yukleniyor,
#   ld+json de yok.


def lookup_barcode(barcode: str) -> dict | None:
    barcode_clean = barcode.strip()
    return BARCODE_DATABASE.get(barcode_clean)
