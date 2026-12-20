"""Gratis (gratis.com) mağaza adaptörü.

Gratis Next.js App Router kullanır; ürün verileri doğrudan SSR HTML'deki
`__next_f` akışı içinde (`shareLink`, `discountedPriceLabel`, `normalPriceLabel`)
bulunur. Önce doğrudan ücretsiz/hızlı istek dener, yalnızca engellenirse
proxy'ye düşer.
"""
from __future__ import annotations

import re
import urllib.parse
from typing import Any

from app.adapters.base import BaseStoreAdapter


def _title_from_slug(url: str) -> str:
    path = urllib.parse.urlparse(url).path.rstrip("/")
    slug = path.rsplit("/", 1)[-1]
    slug = re.sub(r"-p-\d+$", "", slug)
    words = [w for w in slug.split("-") if w]
    return " ".join(w.capitalize() for w in words)


class GratisAdapter(BaseStoreAdapter):
    store_slug = "gratis"
    display_name = "Gratis"
    base_url = "https://www.gratis.com"
    timeout_seconds = 4.5

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.gratis.com/search?q={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.gratis.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
            allow_js_render=True,
            expected_marker="shareLink",
        )
        if not res.ok or not res.text:
            return []
        return self.parse_html(res.text, limit=limit)

    def parse_html(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        if "shareLink" not in html:
            return self.parse_jsonld_itemlist(html, limit=limit)

        text = html.replace('\\"', '"').replace('\\/', '/')
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        url_pattern = re.compile(r'"shareLink"\s*:\s*"(https?://[^"]*gratis\.com[^"]+)"')
        disc_pat = re.compile(r'"discountedPriceLabel"\s*:\s*"([^"]+(?:TL|₺))"')
        norm_pat = re.compile(r'"normalPriceLabel"\s*:\s*"([^"]+(?:TL|₺))"')
        img_pat = re.compile(r'"(?:imageUrl|defaultImage|thumbnailUrl)"\s*:\s*"(https?://[^"]+)"')

        for m in url_pattern.finditer(text):
            prod_url = m.group(1)
            if prod_url in seen:
                continue
            title = _title_from_slug(prod_url)
            if len(title) < 3:
                continue
            window = text[max(0, m.start() - 350): min(len(text), m.end() + 400)]
            dm = disc_pat.search(window)
            nm = norm_pat.search(window)
            price = self._coerce_price(dm.group(1)) if dm else None
            orig = self._coerce_price(nm.group(1)) if nm else None
            if not price and orig:
                price, orig = orig, None
            if not price or price <= 0:
                continue
            im = img_pat.search(window)
            img = im.group(1) if im else ""
            prod = self.make_product(
                title=title,
                price=price,
                original_price=orig,
                url=prod_url,
                image=img,
                seller_name="Gratis",
            )
            if prod:
                seen.add(prod_url)
                results.append(prod)
                if len(results) >= limit:
                    break
        return results


gratis_adapter = GratisAdapter()
