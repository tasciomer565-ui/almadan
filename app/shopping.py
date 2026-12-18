from __future__ import annotations

from typing import Any

from app.comparator import extract_volume_info


MARKET_STORES = (
    # 1. Zincir Marketler
    "bim", "a101", "sok", "hakmarekspres",
    "migros", "5mmigros", "migrosjet", "carrefoursa", "carrefoursagurme", "tarimkredi",
    "file", "macrocenter",
    "happycenter", "onurmarket", "mopas", "hakmar", "cagrimarket",
    "bizimtoptan", "metro", "secmarket",
    # 2. Teknoloji & Elektronik
    "teknosa", "mediamarkt", "vatanbilgisayar", "troy", "gurgencer", "pozitifteknoloji",
    "samsung", "huawei", "mistore", "evkur", "cetmen", "yigitavm", "ozsanal", "itopya",
    # 3. Kozmetik & Kişisel Bakım
    "gratis", "watsons", "rossmann", "eveshop", "sephora", "sevil", "yvesrocher",
    "flormar", "goldenrose", "mac", "kikomilano",
    # 4. Giyim, Ayakkabı & Moda
    "lcwaikiki", "defacto", "koton", "mavi", "ltb", "colins", "boyner", "ozdilek", "beymen", "vakko", "trendyolmilla",
    "altinyildiz", "kigili", "sarar", "suvari", "hatemoglu", "tudors",
    "ipekyol", "twist", "machka", "penti",
    "zara", "bershka", "pullandbear", "stradivarius", "massimodutti", "hm", "mango",
    "flo", "instreet", "deichmann", "ayakkabidunyasi", "superstep", "sportive", "decathlon",
    # 5. Sağlık, Medikal & Optik
    "atasunoptik", "opmaroptik", "eleganceoptik", "mertoptik", "ebebek", "babymall", "joker", "gnc",
    # 6. Züccaciye, Ev Tekstili & Ev Yaşam
    "karaca", "pasabahce", "bernardo", "jumbo", "korkmaz", "schafer", "porland", "hisar",
    "englishhome", "madamecoco", "linens", "bellamaison", "karacahome",
    "ikea", "koctas", "koctasfix", "bauhaus", "tekzen",
    # E-Ticaret / Pazaryeri Ortakları (Arayüz uyumu için)
    "trendyol", "hepsiburada", "amazon", "n11", "supplementler", "proteinocean"
)

def get_store_distance(
    store: str,
    lat: float | None = None,
    lng: float | None = None,
    location_name: str | None = None,
) -> float | None:
    """Mağaza şubesine gerçek uzaklık.

    Şube koordinat veritabanı henüz yok; önceki sürüm sabit tablolar ve
    MD5 hash ile uydurma km değerleri üretiyordu (audit: sahte veri yok).
    Gerçek şube verisi eklenene kadar None döner -- arayüz mesafe göstermez,
    mesafe filtresi uygulanmaz.
    """
    return None


def normalize_offers(name: str, offers: dict[str, float] | None) -> dict[str, float]:
    if not offers:
        return {}

    normalized: dict[str, float] = {}
    for store, value in offers.items():
        store_key = store.casefold().strip()
        if store_key in MARKET_STORES and value is not None and float(value) > 0:
            normalized[store_key] = round(float(value), 2)
    return normalized


def calculate_unit_price(name: str, price: float) -> dict[str, Any] | None:
    res = extract_volume_info(name)
    if not res:
        return None
    amount, unit = res
    if not amount or amount <= 0 or not unit:
        return None
    return {
        "amount": amount,
        "unit": unit,
        "unit_price": round(float(price) / amount, 2),
    }


SHIPPING_RULES = {
    "trendyol": (300.0, 40.0),
    "hepsiburada": (300.0, 40.0),
    "amazon": (0.0, 0.0),
    "n11": (200.0, 35.0),
    "supplementler": (250.0, 30.0),
    "proteinocean": (250.0, 30.0),
    "migros": (750.0, 50.0),
    "5mmigros": (750.0, 50.0),
    "migrosjet": (750.0, 50.0),
    "carrefoursa": (500.0, 45.0),
    "carrefoursagurme": (500.0, 45.0),
}


def get_shipping_fee(store: str, subtotal: float) -> float:
    """Tahmini kargo ücreti (SHIPPING_RULES: genel eşik/ücret, mağazada
    değişebilir). Kuralı bilinmeyen mağaza için 0 döner -- arayüz bunu
    "ücretsiz" diye DEĞİL, shipping_known=False ile "mağazada kontrol et"
    diye göstermeli."""
    if subtotal <= 0:
        return 0.0
    limit, fee = SHIPPING_RULES.get(store, (0.0, 0.0))
    if subtotal < limit:
        return fee
    return 0.0


# ── #92: Kart Net Fiyatı Hesaplayıcı ──────────────────────────────────────────

CARD_CAMPAIGNS: tuple[dict[str, Any], ...] = (
    {"id": "none", "label": "Kart Seçimi Yok", "rate": 0.0, "cap": 0.0, "min_spend": 0.0},
    {"id": "bonus", "label": "Bonus (%5 · maks 250 ₺)", "rate": 0.05, "cap": 250.0, "min_spend": 500.0},
    {"id": "world", "label": "World (%5 · maks 300 ₺)", "rate": 0.05, "cap": 300.0, "min_spend": 750.0},
    {"id": "maximum", "label": "Maximum (%4 · maks 250 ₺)", "rate": 0.04, "cap": 250.0, "min_spend": 500.0},
    {"id": "axess", "label": "Axess (%5 · maks 200 ₺)", "rate": 0.05, "cap": 200.0, "min_spend": 500.0},
    {"id": "papara", "label": "Cashback (%3 · maks 150 ₺)", "rate": 0.03, "cap": 150.0, "min_spend": 100.0},
)


def calculate_card_net_price(price: float, card_id: str) -> dict[str, Any]:
    """Kart puanı / nakit iadesi düşülmüş tahmini net fiyatı hesaplar (#92)."""
    gross = round(max(0.0, float(price or 0.0)), 2)
    camp = next((c for c in CARD_CAMPAIGNS if c["id"] == (card_id or "none")), CARD_CAMPAIGNS[0])
    min_spend = float(camp["min_spend"])
    if camp["id"] == "none" or gross <= 0 or gross < min_spend:
        return {
            "card_id": camp["id"],
            "card_label": camp["label"],
            "gross_price": gross,
            "discount_tl": 0.0,
            "net_price": gross,
            "min_spend": min_spend,
            "min_spend_met": gross >= min_spend if min_spend > 0 else True,
            "capped": False,
            "note": "Tahmini kart puanı hesabıdır; kampanya katılım koşullarını bankandan teyit et.",
        }
    raw_disc = gross * float(camp["rate"])
    cap = float(camp["cap"])
    discount = round(min(raw_disc, cap) if cap > 0 else raw_disc, 2)
    net = round(max(0.0, gross - discount), 2)
    return {
        "card_id": camp["id"],
        "card_label": camp["label"],
        "gross_price": gross,
        "discount_tl": discount,
        "net_price": net,
        "min_spend": min_spend,
        "min_spend_met": True,
        "capped": cap > 0 and raw_disc > cap,
        "note": "Tahmini kart puanı hesabıdır; kampanya katılım koşullarını bankandan teyit et.",
    }


def calculate_assignment_cost(assignment, normalized_items, allowed_stores):
    subtotals = {store: 0.0 for store in allowed_stores}
    for idx, item in enumerate(normalized_items):
        store = assignment[idx]
        subtotals[store] += item["offers"][store] * item["quantity"]
    
    total = 0.0
    for store, sub in subtotals.items():
        if sub > 0:
            total += sub + get_shipping_fee(store, sub)
    return total, subtotals


def optimize_market_basket(
    items: list[dict[str, Any]],
    lat: float | None = None,
    lng: float | None = None,
    location_name: str | None = None,
    max_distance: float | None = None,
) -> dict[str, Any]:
    normalized_items: list[dict[str, Any]] = []
    missing_items: list[dict[str, Any]] = []

    # Mesafe: gerçek şube verisi yokken uydurma değer üretilmez (bkz.
    # get_store_distance). max_distance bu yüzden şimdilik etkisizdir.
    store_distances: dict[str, float] = {}
    for store in MARKET_STORES:
        dist = get_store_distance(store, lat, lng, location_name)
        if dist is not None:
            store_distances[store] = dist

    allowed_stores = list(MARKET_STORES)
    distance_fallback_applied = False

    if max_distance is not None and store_distances:
        filtered = [s for s in MARKET_STORES if store_distances.get(s, float("inf")) <= max_distance]
        if filtered:
            allowed_stores = filtered
        else:
            closest_store = min(store_distances, key=store_distances.get)
            allowed_stores = [closest_store]
            distance_fallback_applied = True

    for index, item in enumerate(items):
        name = str(item.get("name") or item.get("title") or "").strip()
        if not name:
            continue
        quantity = max(1, int(item.get("quantity") or 1))
        offers = normalize_offers(name, item.get("offers"))
        if not offers:
            missing_items.append(
                {
                    "id": item.get("id") or f"item-{index + 1}",
                    "name": name,
                }
            )
            continue
        normalized_items.append(
            {
                "id": item.get("id") or f"item-{index + 1}",
                "name": name,
                "quantity": quantity,
                "offers": offers,
            }
        )

    if missing_items:
        return {
            "available": False,
            "price_source": "unavailable",
            "message": (
                "Bu ürünler için doğrulanmış canlı mağaza fiyatı bulunamadı. "
                "Tahmini fiyat gösterilmedi."
            ),
            "missing_items": missing_items,
            "items": normalized_items,
            "single_store": None,
            "split_basket": None,
            "baseline_total": 0.0,
            "store_distances": store_distances,
            "distance_fallback_applied": False,
        }

    if not normalized_items:
        return {
            "available": False,
            "price_source": "unavailable",
            "message": "Karşılaştırılacak ürün bulunamadı.",
            "missing_items": [],
            "items": [],
            "single_store": None,
            "split_basket": None,
            "baseline_total": 0.0,
            "store_distances": store_distances,
            "distance_fallback_applied": distance_fallback_applied,
        }

    common_stores = set(normalized_items[0]["offers"])
    for item in normalized_items[1:]:
        common_stores.intersection_update(item["offers"])
    allowed_stores = [store for store in allowed_stores if store in common_stores]

    if not allowed_stores:
        return {
            "available": False,
            "price_source": "provided_offers",
            "message": "Sepetteki tüm ürünleri birlikte satan ortak bir mağaza bulunamadı.",
            "missing_items": [],
            "items": normalized_items,
            "single_store": None,
            "split_basket": None,
            "baseline_total": 0.0,
            "store_distances": store_distances,
            "distance_fallback_applied": distance_fallback_applied,
        }

    single_options: list[dict[str, Any]] = []
    for store in allowed_stores:
        breakdown = []
        subtotal = 0.0
        for item in normalized_items:
            line_total = item["offers"][store] * item["quantity"]
            subtotal += line_total
            breakdown.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "quantity": item["quantity"],
                    "unit_price": item["offers"][store],
                    "line_total": round(line_total, 2),
                }
            )
        shipping_fee = get_shipping_fee(store, subtotal)
        total = round(subtotal + shipping_fee, 2)
        single_options.append(
            {
                "store": store,
                "subtotal": round(subtotal, 2),
                "shipping_fee": round(shipping_fee, 2),
                "shipping_known": store in SHIPPING_RULES,
                "total": total,
                "items": breakdown,
            }
        )

    single_options.sort(key=lambda option: option["total"])
    best_single = single_options[0]
    baseline_total = max(option["total"] for option in single_options)
    best_single["savings"] = round(baseline_total - best_single["total"], 2)

    # Hill-climbing assignment for split basket to minimize (subtotal + shipping)
    assignment = []
    for item in normalized_items:
        allowed_offers = {s: item["offers"][s] for s in allowed_stores}
        best_store = min(allowed_offers.items(), key=lambda x: x[1])[0]
        assignment.append(best_store)

    improved = True
    while improved:
        improved = False
        current_cost, _ = calculate_assignment_cost(assignment, normalized_items, allowed_stores)
        for idx, item in enumerate(normalized_items):
            current_store = assignment[idx]
            for other_store in allowed_stores:
                if other_store == current_store:
                    continue
                assignment[idx] = other_store
                new_cost, _ = calculate_assignment_cost(assignment, normalized_items, allowed_stores)
                if new_cost < current_cost - 0.01:
                    current_cost = new_cost
                    improved = True
                    break
                else:
                    assignment[idx] = current_store
            if improved:
                break

    # Construct split groups based on the optimized assignment
    split_groups: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(normalized_items):
        store = assignment[idx]
        unit_price = item["offers"][store]
        group = split_groups.setdefault(
            store,
            {"store": store, "subtotal": 0.0, "items": []},
        )
        line_total = unit_price * item["quantity"]
        group["subtotal"] += line_total
        group["items"].append(
            {
                "id": item["id"],
                "name": item["name"],
                "quantity": item["quantity"],
                "unit_price": unit_price,
                "line_total": round(line_total, 2),
                "unit_analysis": calculate_unit_price(item["name"], unit_price),
            }
        )

    split_total = 0.0
    groups = []
    for store in sorted(split_groups):
        group = split_groups[store]
        subtotal = round(group["subtotal"], 2)
        shipping_fee = get_shipping_fee(store, subtotal)
        total = round(subtotal + shipping_fee, 2)
        group["subtotal"] = subtotal
        group["shipping_fee"] = round(shipping_fee, 2)
        group["shipping_known"] = store in SHIPPING_RULES
        group["total"] = total
        groups.append(group)
        split_total += total

    split_total = round(split_total, 2)
    return {
        "available": True,
        "price_source": "provided_offers",
        "message": None,
        "missing_items": [],
        "items": normalized_items,
        "single_store": {
            **best_single,
            "alternatives": single_options[1:],
        },
        "split_basket": {
            "stores": groups,
            "total": split_total,
            "savings": round(best_single["total"] - split_total, 2),
        },
        "baseline_total": round(baseline_total, 2),
        "store_distances": store_distances,
        "distance_fallback_applied": distance_fallback_applied,
    }
