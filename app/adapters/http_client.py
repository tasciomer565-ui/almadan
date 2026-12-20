"""Merkezi HTTP / Anti-Engel Motoru (FetchEngine).

Tüm mağaza adaptörleri doğrudan `requests.get` yerine bu motoru kullanır:
  1. Gerçekçi tarayıcı profili rotasyonu (User-Agent, Sec-CH-UA, Accept-Language: tr-TR)
  2. Mağaza bazlı hafif rate-limit ve jitter
  3. 4 katmanlı akıllı istek stratejisi:
       (a) Doğrudan istek + akıllı retry (429/503/timeout)
       (b) WAF/Bot algılama (403, 429, Cloudflare "Just a moment", Akamai "Access Denied")
       (c) Yapılandırılmış Proxy havuzu:
             - PROXY_URL (virgülle ayrılmış Residential/ISP HTTP/HTTPS/SOCKS5 proxy)
             - SCRAPER_API_KEY (ScraperAPI, country_code=tr)
             - ZENROWS_API_KEY (ZenRows, proxy_country=tr)
             - SCRAPINGDOG_API_KEY / SCRAPINGBEE_API_KEY (app/scraping_proxy.py üzerinden)
       (d) Son çare: JS render (render_js=True) veya fallback servisi
  4. Ayrıntılı teşhis loglaması (hangi mağaza 403/429/timeout verdiyse net görülür)
"""
from __future__ import annotations

import json
import logging
import os
import random
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests

logger = logging.getLogger("almadan.fetch")

# Gerçekçi Chrome/Edge/Safari tarayıcı profilleri (UA + Sec-CH-UA tutarlı)
_BROWSER_PROFILES: tuple[dict[str, str], ...] = (
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Sec-CH-UA": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Windows"',
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
        ),
        "Sec-CH-UA": '"Chromium";v="130", "Google Chrome";v="130", "Not?A_Brand";v="99"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"macOS"',
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36 Edg/129.0.0.0"
        ),
        "Sec-CH-UA": '"Microsoft Edge";v="129", "Not=A?Brand";v="8", "Chromium";v="129"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Windows"',
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
        ),
        "Sec-CH-UA": '"Google Chrome";v="130", "Chromium";v="130", "Not_A Brand";v="24"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Windows"',
    },
)

# WAF / Cloudflare / Akamai / Bot engeli sinyalleri (ilk 4000 karakterde aranır)
_BOT_CHALLENGE_SIGNALS: tuple[str, ...] = (
    "just a moment...",
    "cf-browser-verification",
    "challenge-platform",
    "checking your browser",
    "<title>access denied</title>",
    "attention required! | cloudflare",
    "robot check",
    "validatecaptcha",
    "px-captcha",
    "datadome",
)


@dataclass
class FetchResult:
    ok: bool
    status_code: int = 0
    text: str = ""
    json_data: Any = None
    strategy: str = "none"  # direct | proxy_url | scraperapi | zenrows | scraping_proxy | js_proxy
    elapsed_ms: int = 0
    error: str = ""
    blocked_reason: str = ""  # http_403 | http_429 | waf_challenge | timeout | network_error


def detect_bot_block(status_code: int, text: str) -> str:
    """Yanıtın WAF/bot korumasına takılıp takılmadığını döner (boş string = temiz)."""
    if status_code == 403:
        return "http_403"
    if status_code == 429:
        return "http_429"
    if status_code == 503 and (not text or len(text) < 12000):
        return "http_503"
    if not text:
        return ""
    head = text[:4000].lower()
    for sig in _BOT_CHALLENGE_SIGNALS:
        if sig in head:
            return f"waf:{sig[:24]}"
    # Hepsiburada kısa JS challenge kabuğu (<3KB ve ürün yok)
    if len(text) < 2500 and "gtm-" in head and "<script" in head and "product" not in head:
        return "waf:js_challenge"
    return ""


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def proxy_tier_timeout() -> float:
    """Tek bir proxy katmanının (PROXY_URL / ScraperAPI / ZenRows / ScrapingBee)
    bekleme süresi. ScraperAPI TR çıkışı tipik olarak 3–10 sn sürer."""
    return _env_float("PROXY_FETCH_TIMEOUT", 10.0)


def fetch_total_budget() -> float:
    """Bir mağaza isteğinin (doğrudan deneme + tüm proxy katmanları) toplam
    üst sınırı. Arama ucu ~16 sn'lik tarama bütçesi ve Vercel maxDuration=60
    içinde kalmalı."""
    return _env_float("FETCH_TOTAL_BUDGET", 12.0)


def store_scan_timeouts() -> tuple[float, float]:
    """(mağaza başı, tüm tarama) zaman aşımları.

    Proxy tanımlı değilse doğrudan istek kısa sürede ya döner ya engellenir
    (5 / 9.5 sn). Proxy tanımlıysa engellenen mağaza proxy zinciriyle yeniden
    denenir; 5 sn'lik kesme bu yanıtları çöpe atardı."""
    if fetch_engine.has_any_proxy():
        per_store = fetch_total_budget() + 0.5
        return per_store, per_store + 1.0
    return 5.0, 9.5


class FetchEngine:
    """Merkezi, iş parçacığı güvenli HTTP ve anti-engel motoru."""

    def __init__(self, min_host_interval: float = 0.08, jitter_max: float = 0.12):
        self._min_host_interval = min_host_interval
        self._jitter_max = jitter_max
        self._host_lock = threading.Lock()
        self._host_last_ts: dict[str, float] = {}
        self._proxy_idx = 0

    # ── Yapılandırma okuma (dinamik env desteği — test/runtime dostu) ──

    @staticmethod
    def _proxy_urls() -> list[str]:
        raw = os.getenv("PROXY_URL", "").strip()
        if not raw:
            return []
        return [u.strip() for u in raw.split(",") if u.strip()]

    @staticmethod
    def _scraper_api_key() -> str:
        return os.getenv("SCRAPER_API_KEY", "").strip()

    @staticmethod
    def _zenrows_api_key() -> str:
        return os.getenv("ZENROWS_API_KEY", "").strip()

    def has_any_proxy(self) -> bool:
        from app.scraping_proxy import proxy_enabled
        return bool(
            self._proxy_urls()
            or self._scraper_api_key()
            or self._zenrows_api_key()
            or proxy_enabled()
        )

    def _next_proxy_url(self) -> str | None:
        pool = self._proxy_urls()
        if not pool:
            return None
        with self._host_lock:
            url = pool[self._proxy_idx % len(pool)]
            self._proxy_idx += 1
        return url

    # ── Başlık ve Rate-Limit ──────────────────────────────────────────

    @staticmethod
    def build_headers(
        *,
        accept_json: bool = False,
        referer: str | None = None,
        extra: dict[str, str] | None = None,
    ) -> dict[str, str]:
        profile = random.choice(_BROWSER_PROFILES)
        headers = {
            **profile,
            "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "empty" if accept_json else "document",
            "Sec-Fetch-Mode": "cors" if accept_json else "navigate",
            "Sec-Fetch-Site": "same-origin" if referer else "none",
            "Accept": (
                "application/json, text/plain, */*"
                if accept_json
                else "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
            ),
        }
        if referer:
            headers["Referer"] = referer
        if extra:
            headers.update(extra)
        return headers

    def _pace_host(self, url: str) -> None:
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return
        sleep_for = 0.0
        now = time.monotonic()
        with self._host_lock:
            last = self._host_last_ts.get(host, 0.0)
            gap = now - last
            if last > 0.0 and gap < self._min_host_interval:
                sleep_for = (self._min_host_interval - gap) + random.uniform(0.01, self._jitter_max)
            self._host_last_ts[host] = now + sleep_for
        if sleep_for > 0:
            time.sleep(min(sleep_for, 0.35))

    # ── Proxy Katmanları ──────────────────────────────────────────────

    def _fetch_via_proxy_url(
        self,
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
    ) -> tuple[int, str, str]:
        proxy = self._next_proxy_url()
        if not proxy:
            return 0, "", "no_proxy_url"
        try:
            r = requests.get(
                url,
                headers=headers,
                proxies={"http": proxy, "https": proxy},
                timeout=timeout,
            )
            return r.status_code, r.text, ""
        except requests.Timeout:
            return 0, "", "timeout"
        except Exception as exc:
            return 0, "", f"{type(exc).__name__}: {exc}"

    def _fetch_via_scraperapi(
        self,
        url: str,
        *,
        render_js: bool,
        timeout: float,
    ) -> tuple[int, str, str]:
        key = self._scraper_api_key()
        if not key:
            return 0, "", "no_scraperapi"
        params = {
            "api_key": key,
            "url": url,
            "country_code": "tr",
            "render": "true" if render_js else "false",
        }
        try:
            r = requests.get("https://api.scraperapi.com", params=params, timeout=timeout)
            return r.status_code, r.text, ""
        except requests.Timeout:
            return 0, "", "timeout"
        except Exception as exc:
            return 0, "", f"{type(exc).__name__}: {exc}"

    def _fetch_via_zenrows(
        self,
        url: str,
        *,
        render_js: bool,
        timeout: float,
    ) -> tuple[int, str, str]:
        key = self._zenrows_api_key()
        if not key:
            return 0, "", "no_zenrows"
        params = {
            "apikey": key,
            "url": url,
            "proxy_country": "tr",
            "js_render": "true" if render_js else "false",
        }
        try:
            r = requests.get("https://api.zenrows.com/v1/", params=params, timeout=timeout)
            return r.status_code, r.text, ""
        except requests.Timeout:
            return 0, "", "timeout"
        except Exception as exc:
            return 0, "", f"{type(exc).__name__}: {exc}"

    def _fetch_via_proxy_chain(
        self,
        url: str,
        *,
        store: str,
        headers: dict[str, str],
        timeout: float,
        allow_js_render: bool,
        deadline: float | None = None,
    ) -> FetchResult | None:
        """Engellenen isteği sırayla PROXY_URL -> ScraperAPI (country_code=tr)
        -> ZenRows -> ScrapingDog/ScrapingBee ile yeniden dener.

        Her katman en fazla ``proxy_tier_timeout()`` sn bekler ve hepsi birlikte
        ``deadline``'ı (varsayılan: şimdi + fetch_total_budget()) aşmaz; kalan
        süre 1.5 sn'nin altına düşerse sonraki katmanlar atlanır."""
        t0 = time.monotonic()
        if deadline is None:
            deadline = t0 + fetch_total_budget()

        def _budget() -> float | None:
            remaining = deadline - time.monotonic()
            if remaining < 1.5:
                return None
            return min(proxy_tier_timeout(), remaining)

        def _ok(strategy: str, code: int, text: str) -> FetchResult:
            return FetchResult(
                ok=True, status_code=code, text=text,
                strategy=strategy, elapsed_ms=int((time.monotonic() - t0) * 1000),
            )

        # 1. Rotating Residential/ISP PROXY_URL
        if self._proxy_urls() and (b := _budget()):
            code, text, err = self._fetch_via_proxy_url(url, headers=headers, timeout=b)
            block = detect_bot_block(code, text)
            if code == 200 and text and not block:
                return _ok("proxy_url", code, text)
            logger.warning("FetchEngine [%s] PROXY_URL failed: code=%s block=%s err=%s", store, code, block, err)

        # 2. ScraperAPI (country_code=tr)
        if self._scraper_api_key() and (b := _budget()):
            code, text, err = self._fetch_via_scraperapi(url, render_js=False, timeout=b)
            block = detect_bot_block(code, text)
            if code == 200 and text and not block:
                return _ok("scraperapi", code, text)
            logger.warning("FetchEngine [%s] ScraperAPI failed: code=%s block=%s err=%s", store, code, block, err)

        # 3. ZenRows (proxy_country=tr)
        if self._zenrows_api_key() and (b := _budget()):
            code, text, err = self._fetch_via_zenrows(url, render_js=False, timeout=b)
            block = detect_bot_block(code, text)
            if code == 200 and text and not block:
                return _ok("zenrows", code, text)
            logger.warning("FetchEngine [%s] ZenRows failed: code=%s block=%s err=%s", store, code, block, err)

        # 4. ScrapingDog / ScrapingBee (mevcut bütçe & cooldown korumalı proxy)
        from app.scraping_proxy import proxy_enabled, proxy_get
        if proxy_enabled() and (b := _budget()):
            html = proxy_get(url, render_js=False, timeout=max(2, int(b)))
            if html and not detect_bot_block(200, html):
                return _ok("scraping_proxy", 200, html)
            if allow_js_render and (b := _budget()):
                html_js = proxy_get(url, render_js=True, timeout=max(2, int(b)))
                if html_js and not detect_bot_block(200, html_js):
                    return _ok("js_proxy", 200, html_js)

        # 5. JS render fallback on ScraperAPI/ZenRows if allowed
        if allow_js_render:
            if self._scraper_api_key() and (b := _budget()):
                code, text, _ = self._fetch_via_scraperapi(url, render_js=True, timeout=b)
                if code == 200 and text and not detect_bot_block(code, text):
                    return _ok("js_proxy", code, text)
            if self._zenrows_api_key() and (b := _budget()):
                code, text, _ = self._fetch_via_zenrows(url, render_js=True, timeout=b)
                if code == 200 and text and not detect_bot_block(code, text):
                    return _ok("js_proxy", code, text)
        return None

    # ── Ana GET / JSON Metodları ──────────────────────────────────────

    def fetch(
        self,
        url: str,
        *,
        store: str = "unknown",
        accept_json: bool = False,
        referer: str | None = None,
        extra_headers: dict[str, str] | None = None,
        timeout: float = 4.5,
        retries: int = 1,
        use_proxy_on_block: bool = True,
        allow_js_render: bool = False,
        expected_marker: str | None = None,
    ) -> FetchResult:
        """Doğrudan istek -> akıllı retry -> engellenirse proxy havuzu."""
        t0 = time.monotonic()
        self._pace_host(url)

        last_code = 0
        last_block = ""
        last_err = ""
        headers = self.build_headers(accept_json=accept_json, referer=referer, extra=extra_headers)

        for attempt in range(retries + 1):
            if attempt > 0:
                headers = self.build_headers(accept_json=accept_json, referer=referer, extra=extra_headers)
                time.sleep(random.uniform(0.12, 0.30))
            try:
                r = requests.get(url, headers=headers, timeout=timeout)
                last_code = r.status_code
                body = r.text or ""
                block = detect_bot_block(r.status_code, body)
                # Bazı WAF kuralları (ör. CarrefourSA) Sec-CH-UA header'larına 403 verirken
                # sade tarayıcı başlıklarına 200 döner -> 1 kez hızlı sade başlık dene.
                if r.status_code == 403 and "Sec-CH-UA" in headers:
                    lite_headers = {
                        "User-Agent": headers["User-Agent"],
                        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
                        "Accept": headers["Accept"],
                    }
                    r_lite = requests.get(url, headers=lite_headers, timeout=timeout)
                    if r_lite.ok and not detect_bot_block(r_lite.status_code, r_lite.text or ""):
                        r = r_lite
                        last_code = r.status_code
                        body = r.text or ""
                        block = ""
                if r.ok and not block and not body.strip():
                    # 200 ama boş gövde: bazı WAF'lar engeli böyle gizler -> proxy'ye geç
                    last_block = "empty_body"
                    break
                if r.ok and not block:
                    if expected_marker and expected_marker not in body:
                        last_block = f"missing_marker:{expected_marker[:20]}"
                    else:
                        parsed_json = None
                        if accept_json:
                            try:
                                parsed_json = r.json()
                            except Exception:
                                try:
                                    parsed_json = json.loads(body)
                                except Exception:
                                    last_err = "invalid_json"
                                    parsed_json = None
                            if parsed_json is None:
                                continue
                        return FetchResult(
                            ok=True,
                            status_code=r.status_code,
                            text=body,
                            json_data=parsed_json,
                            strategy="direct",
                            elapsed_ms=int((time.monotonic() - t0) * 1000),
                        )
                else:
                    last_block = block or f"http_{r.status_code}"
                    # 403 WAF veya 404 için doğrudan tekrar denemek zaman kaybı -> hemen proxy'ye geç
                    if r.status_code in (403, 404):
                        break
            except requests.Timeout:
                last_err = "timeout"
                last_block = "timeout"
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                last_block = "network_error"
                break

        # Doğrudan istek engellendi veya zaman aşımına uğradı -> teşhis logu + proxy denemesi
        if last_block:
            logger.warning(
                "Store fetch blocked/failed [%s]: status=%s reason=%s err=%s url=%s",
                store, last_code, last_block, last_err, url[:90],
            )
            try:
                from app.store_health import record_diagnostic
                record_diagnostic(store, status_code=last_code, reason=last_block or last_err)
            except Exception:
                pass

        if use_proxy_on_block and self.has_any_proxy():
            proxied = self._fetch_via_proxy_chain(
                url,
                store=store,
                headers=headers,
                timeout=timeout,
                allow_js_render=allow_js_render,
                deadline=t0 + fetch_total_budget(),
            )
            if proxied and proxied.ok:
                if accept_json:
                    try:
                        proxied.json_data = json.loads(proxied.text)
                    except Exception:
                        proxied.ok = False
                        proxied.error = "proxy_invalid_json"
                if proxied.ok and (not expected_marker or expected_marker in proxied.text):
                    return proxied

        return FetchResult(
            ok=False,
            status_code=last_code,
            strategy="direct",
            elapsed_ms=int((time.monotonic() - t0) * 1000),
            error=last_err or last_block or "fetch_failed",
            blocked_reason=last_block,
        )


# Paylaşılan tekil motor
fetch_engine = FetchEngine()
