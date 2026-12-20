"""ÇiçekSepeti (ciceksepeti.com) mağaza adaptörü.

Not: Eski kod `?q=` parametresi ve kırık `.product-item` CSS seçicisi
kullanıyordu. Güncel arama yolu `?query=` olup her ürün kartı SSR olarak
`<a data-cs-product-box="true">` içinde başlık (`img[alt]`), fiyat ve CDN
görseliyle dönmektedir.
"""
from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


class CiceksepetiAdapter(BaseStoreAdapter):
    store_slug = "ciceksepeti"
    display_name = "ÇiçekSepeti"
    base_url = "https://www.ciceksepeti.com"
    timeout_seconds = 4.5

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.ciceksepeti.com/arama?query={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.ciceksepeti.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
        )
        if not res.ok or not res.text:
            return []
        return self.parse_html(res.text, limit=limit)

    def parse_html(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        # Güncel Next.js SSR ürün kartları: a[data-cs-product-box="true"]
        boxes = soup.select("a[data-cs-product-box='true']")
        for box in boxes[:limit * 2]:
            href = (box.get("href") or "").strip()
            if not href or href in seen:
                continue
            img_el = box.select_one("img[data-cs-pb-image='true']") or box.select_one("img")
            title = (img_el.get("alt") or "").strip() if img_el else ""
            if not title:
                title_el = box.select_one("p, h2, h3, [class*='name'], [class*='title']")
                title = title_el.get_text(" ", strip=True) if title_el else ""
            if not title:
                continue

            img = (img_el.get("src") or img_el.get("data-src") or "") if img_el else ""
            box_text = box.get_text(" ", strip=True)
            # "126.240 TL" veya "1.299,90 TL" fiyatlarını çıkar
            price_matches = re.findall(r"(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:TL|₺)", box_text)
            if not price_matches:
                continue
            prices = [p for p in (self._coerce_price(pm + " TL") for pm in price_matches) if p and p > 0]
            if not prices:
                continue
            # En son/düşük satış fiyatı (sepet fiyatı/indirimli fiyat) genelde son veya küçük olandır
            price = min(prices)
            orig = max(prices) if len(prices) > 1 and max(prices) > price else None

            prod = self.make_product(
                title=title,
                price=price,
                original_price=orig,
                url=href,
                image=img,
                seller_name="ÇiçekSepeti",
            )
            if prod:
                seen.add(href)
                results.append(prod)
                if len(results) >= limit:
                    break

        if results:
            return results

        # Yedek: JSON-LD
        return self.parse_jsonld_itemlist(html, limit=limit)


ciceksepeti_adapter = CiceksepetiAdapter()
