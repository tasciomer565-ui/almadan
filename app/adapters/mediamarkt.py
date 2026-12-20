"""MediaMarkt Türkiye (mediamarkt.com.tr) mağaza adaptörü."""
from __future__ import annotations

import urllib.parse
from typing import Any

from app.adapters.base import BaseStoreAdapter


class MediaMarktAdapter(BaseStoreAdapter):
    store_slug = "mediamarkt"
    display_name = "MediaMarkt"
    base_url = "https://www.mediamarkt.com.tr"
    timeout_seconds = 4.8

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.mediamarkt.com.tr/tr/search.html?query={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.mediamarkt.com.tr/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
        )
        if not res.ok or not res.text:
            return []
        return self.parse_jsonld_itemlist(res.text, limit=limit)


mediamarkt_adapter = MediaMarktAdapter()
