"""Merkezi özellik bayrakları (Feature Flags — audit #108).

Verisi boş, üçüncü parti onayı bekleyen (Meta WhatsApp şablonu vb.) veya
henüz canlı kargo verisi olmayan modüller varsayılan üretim ayarında
temizce gizlenir. Ortam değişkenleriyle (`FF_<FLAG_NAME>=1|0`) anlık
açılıp kapatılabilir.
"""
from __future__ import annotations

import os
from typing import Any


def _parse_bool(val: str | None) -> bool | None:
    if val is None or not str(val).strip():
        return None
    low = str(val).strip().lower()
    if low in {"1", "true", "yes", "on"}:
        return True
    if low in {"0", "false", "no", "off"}:
        return False
    return None


def _whatsapp_ready() -> bool:
    try:
        from app.whatsapp import whatsapp_enabled
        return bool(whatsapp_enabled())
    except Exception:
        return False


def _default_flags() -> dict[str, bool]:
    return {
        # Meta onaylı şablon + kimlik bilgisi yoksa WhatsApp UI'da gizli kalır
        "whatsapp_notifications": _whatsapp_ready(),
        # Gerçek canlı kargo API'si yok; sahte "Ücretsiz Kargo" rozetleri kapalı
        "shipping_badges": False,
        # Demo fişin gerçek bütçeye kaydedilmesi kesinlikle kapalı
        "demo_receipt_save": False,
        # Aktif, doğrulanmış özellikler
        "shopping_guides": True,
        "location_selector": True,
        "price_voting": True,
        "product_alternatives": True,
        "ocr_barcode_fallback": True,
        "deal_share_card": True,
        "personal_inflation": True,
        "store_request_board": True,
        "card_net_price": True,
        "unit_price_default_sort": True,
        "price_sparkline": True,
    }


def get_feature_flags() -> dict[str, bool]:
    """Varsayılanları ve `FF_<FLAG>` ortam değişkeni geçersiz kılmalarını döndürür."""
    flags = _default_flags()
    for name in list(flags.keys()):
        override = _parse_bool(os.getenv(f"FF_{name.upper()}"))
        if override is not None:
            flags[name] = override
    return flags


def is_feature_enabled(name: str, default: bool = False) -> bool:
    flags = get_feature_flags()
    return bool(flags.get(name, default))


def feature_flags_payload() -> dict[str, Any]:
    return {"flags": get_feature_flags()}
