"""Mağaza görünen adlarının TEK kaynağı (audit #24).

Sunucu sayfaları, JSON-LD, meta açıklamaları ve (test ile eşitliği
denetlenen) app.js STORE_BRANDS bu tabloyu kullanır.
"""
from __future__ import annotations

STORE_DISPLAY_NAMES: dict[str, str] = {
    "bim": "BİM", "a101": "A101", "sok": "ŞOK", "migros": "Migros", "carrefoursa": "CarrefourSA",
    "carrefoursagurme": "CarrefourSA Gurme", "lcwaikiki": "LC Waikiki", "boyner": "Boyner",
    "trendyol": "Trendyol", "trendyolmilla": "Trendyolmilla", "hepsiburada": "Hepsiburada", "amazon": "Amazon", "n11": "n11",
    "mac": "MAC", "kigili": "Kiğılı", "defacto": "DeFacto", "gratis": "Gratis",
    "watsons": "Watsons", "vatanbilgisayar": "Vatan Bilgisayar", "mediamarkt": "MediaMarkt",
    "5mmigros": "5M Migros", "migrosjet": "Migros Jet", "tarimkredi": "Tarım Kredi",
    "macrocenter": "Macrocenter", "happycenter": "Happy Center", "onurmarket": "Onur Market",
    "bizimtoptan": "Bizim Toptan", "secmarket": "Seç Market", "hakmarekspres": "Hakmar Ekspres",
    "pozitifteknoloji": "Pozitif Teknoloji", "mistore": "Mi Store", "ozsanal": "Özşanal",
    "eveshop": "Eve Shop", "yvesrocher": "Yves Rocher", "kikomilano": "Kiko Milano",
    "goldenrose": "Golden Rose", "beymen": "Beymen", "pullandbear": "Pull&Bear",
    "massimodutti": "Massimo Dutti", "hm": "H&M", "ayakkabidunyasi": "Ayakkabı Dünyası",
    "atasunoptik": "Atasun Optik", "opmaroptik": "Opmar Optik", "eleganceoptik": "Elegance Optik",
    "mertoptik": "Mert Optik", "ebebek": "e-bebek", "babymall": "BabyMall",
    "pasabahce": "Paşabahçe", "englishhome": "English Home", "madamecoco": "Madame Coco",
    "bellamaison": "Bella Maison", "karacahome": "Karaca Home", "koctas": "Koçtaş",
    "koctasfix": "Koçtaş Fix",
    # Scraper'larin urune yazdigi "source" degerleri magaza slug'indan
    # farkli olabiliyor ("sokmarket" vs "sok") -- /fiyat sayfalari,
    # meta description ve JSON-LD bunlari ham gosteriyordu ("Sokmarket").
    "sokmarket": "ŞOK", "hakmar": "Hakmar", "file": "File Market", "metro": "Metro",
    "cagrimarket": "Çağrı Market", "mopas": "Mopaş", "teknosa": "Teknosa",
    "cetmen": "Çetmen", "gurgencler": "Gürgençler", "gurgencer": "Gürgençler",
    "yigitavm": "Yiğit AVM", "evkur": "Evkur", "itopya": "İtopya", "huawei": "Huawei",
    "samsung": "Samsung", "rossmann": "Rossmann", "sephora": "Sephora", "sevil": "Sevil",
    "flormar": "Flormar", "ozdilek": "Özdilek", "altinyildiz": "Altınyıldız",
    "hatemoglu": "Hatemoğlu", "ipekyol": "İpekyol", "ltb": "LTB", "colins": "Colin's",
    "pierrecardin": "Pierre Cardin", "yargici": "Yargıcı", "ciceksepeti": "Çiçeksepeti",
    "evidea": "Evidea", "istikbal": "İstikbal", "vivense": "Vivense",
    "kutahyaporselen": "Kütahya Porselen", "dardanel": "Dardanel", "ulker": "Ülker",
    "kitapyurdu": "Kitapyurdu", "muzikdunyasi": "Müzik Dünyası", "oyundeposu": "Oyun Deposu",
    "gamegaraj": "Game Garaj", "ofissepeti": "Ofis Sepeti", "tazedirekt": "Tazedirekt",
    "supplementler": "Supplementler", "proteinocean": "Proteinocean", "gnc": "GNC",
    "bernardo": "Bernardo", "schafer": "Schafer", "karaca": "Karaca", "korkmaz": "Korkmaz",
    "ikea": "IKEA", "bauhaus": "Bauhaus", "tekzen": "Tekzen", "linens": "Linens",
    "shein": "SHEIN", "miniso": "Miniso", "nike": "Nike", "flo": "FLO", "mavi": "Mavi",
    "dr": "D&R", "fakir": "Fakir", "arnica": "Arnica", "evpet": "Evpet", "zopet": "Zopet",
    "petbis": "Petbis", "kinetix": "Kinetix", "namet": "Namet", "melodika": "Melodika",
}

STORE_DISPLAY_NAMES.update({
    "suvari": "Süvari", "instreet": "In Street", "superstep": "SuperStep",
    "koton": "Koton", "sarar": "Sarar", "tudors": "Tudors", "twist": "Twist",
    "machka": "Machka", "penti": "Penti", "zara": "Zara", "bershka": "Bershka",
    "stradivarius": "Stradivarius", "mango": "Mango", "deichmann": "Deichmann",
    "sportive": "Sportive", "decathlon": "Decathlon", "vakko": "Vakko",
    "adidas": "adidas", "puma": "PUMA", "reebok": "Reebok", "lescon": "Lescon",
    "derimod": "Derimod", "damat": "Damat", "rossmann": "Rossmann", "sephora": "Sephora",
    "pazarama": "Pazarama", "arzum": "Arzum", "tefal": "Tefal", "philips": "Philips",
    "kitchenaid": "KitchenAid", "casper": "Casper", "lg": "LG", "turkcell": "Turkcell",
    "bellona": "Bellona", "dogtas": "Doğtaş", "kelebek": "Kelebek", "yatsan": "Yataş",
    "frigg": "Frigg", "lego": "LEGO", "toyzz": "Toyzz Shop", "runnutrition": "Run Nutrition",
    "petlebi": "Petlebi", "mavijeans": "Mavi", "ikeatr": "IKEA", "a101kapida": "A101 Kapıda",
})
STORE_DISPLAY_NAMES["yatsan"] = "Yataş"
STORE_DISPLAY_NAMES.update({'proteinocean': 'ProteinOcean', 'puma': 'Puma', 'tazedirekt': 'TazeDirekt', 'gamegaraj': 'GameGaraj', 'temu': 'Temu', 'xiaomi': 'Xiaomi', 'hp': 'HP', 'lenovo': 'Lenovo', 'modanisa': 'Modanisa', 'newbalance': 'New Balance', 'idefix': 'İdefix', 'bebek': 'Bebek.com', 'bosch': 'Bosch', 'bigjoy': 'BigJoy', 'remzi': 'Remzi Kitabevi', 'network': 'Network', 'farmasi': 'Farmasi', 'dsmart': 'D-Smart', 'action': 'Action', 'hopi': 'Hopi', 'pandora': 'Pandora', 'aliexpress': 'AliExpress', 'epson': 'Epson', 'damattween': 'Damat Tween', 'sony': 'Sony', 'canon': 'Canon', 'asusrog': 'Asus ROG', 'ufukkirtasiye': 'Ufuk Kırtasiye'})


def store_display_name(slug: str) -> str:
    key = (slug or "").strip().casefold()
    if key in STORE_DISPLAY_NAMES:
        return STORE_DISPLAY_NAMES[key]
    raw = (slug or "").strip()
    if not raw:
        return "Mağaza"
    # Türkçe uyumlu baş harf (i → İ)
    first = raw[0].replace("i", "İ").upper() if raw[0] == "i" else raw[0].upper()
    return first + raw[1:]
