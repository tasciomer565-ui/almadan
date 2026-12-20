"""Modüler mağaza adaptörleri paketi."""
from app.adapters.amazon import AmazonAdapter, amazon_adapter
from app.adapters.base import BaseStoreAdapter, StandardProduct, format_freshness_tr, utc_now_iso
from app.adapters.carrefoursa import CarrefourSAAdapter, carrefoursa_adapter
from app.adapters.ciceksepeti import CiceksepetiAdapter, ciceksepeti_adapter
from app.adapters.gratis import GratisAdapter, gratis_adapter
from app.adapters.hepsiburada import HepsiburadaAdapter, hepsiburada_adapter
from app.adapters.http_client import FetchEngine, FetchResult, detect_bot_block, fetch_engine
from app.adapters.mediamarkt import MediaMarktAdapter, mediamarkt_adapter
from app.adapters.migros import MigrosAdapter, migros_adapter
from app.adapters.n11 import N11Adapter, n11_adapter
from app.adapters.pazarama import PazaramaAdapter, pazarama_adapter
from app.adapters.registry import ALL_ADAPTERS, get_adapters_for_category, parallel_adapter_scan
from app.adapters.teknosa import TeknosaAdapter, teknosa_adapter
from app.adapters.trendyol import TrendyolAdapter, trendyol_adapter
from app.adapters.vatan import VatanAdapter, vatan_adapter
from app.adapters.watsons import WatsonsAdapter, watsons_adapter

__all__ = [
    "ALL_ADAPTERS",
    "AmazonAdapter",
    "BaseStoreAdapter",
    "CarrefourSAAdapter",
    "CiceksepetiAdapter",
    "FetchEngine",
    "FetchResult",
    "GratisAdapter",
    "HepsiburadaAdapter",
    "MediaMarktAdapter",
    "MigrosAdapter",
    "N11Adapter",
    "PazaramaAdapter",
    "StandardProduct",
    "TeknosaAdapter",
    "TrendyolAdapter",
    "VatanAdapter",
    "WatsonsAdapter",
    "amazon_adapter",
    "carrefoursa_adapter",
    "ciceksepeti_adapter",
    "detect_bot_block",
    "fetch_engine",
    "format_freshness_tr",
    "get_adapters_for_category",
    "gratis_adapter",
    "hepsiburada_adapter",
    "mediamarkt_adapter",
    "migros_adapter",
    "n11_adapter",
    "parallel_adapter_scan",
    "pazarama_adapter",
    "teknosa_adapter",
    "trendyol_adapter",
    "utc_now_iso",
    "vatan_adapter",
    "watsons_adapter",
]
