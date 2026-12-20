"""
Scraping proxy wrapper — IP engelli/JS-render gerektiren siteler için
(CarrefourSA, Migros, Gratis, Watsons, Sephora, vb.)

İki sağlayıcı destekleniyor, SCRAPINGDOG_API_KEY varsa o öncelikli
kullanılır (ScrapingBee'den ~%20-25 daha ucuz, aynı kredi mantığı):
  - ScrapingDog: https://www.scrapingdog.com  (SCRAPINGDOG_API_KEY)
  - ScrapingBee: https://www.scrapingbee.com  (SCRAPINGBEE_API_KEY)

Kurulum (ScrapingDog, önerilen):
  1. https://www.scrapingdog.com → ücretsiz hesap aç (1000 kredi)
  2. API key'i kopyala
  3. Vercel dashboard → Settings → Environment Variables
     SCRAPINGDOG_API_KEY = <key>

Kullanım:
  html = proxy_get("https://www.carrefoursa.com/search/?text=sut")
  # None döndüyse her iki proxy de devre dışı veya hata var
"""
from __future__ import annotations

import logging
import os

import requests

logger = logging.getLogger(__name__)

SCRAPINGDOG_KEY = os.getenv("SCRAPINGDOG_API_KEY", "").strip()
SCRAPINGDOG_URL = "https://api.scrapingdog.com/scrape"

SCRAPINGBEE_KEY = os.getenv("SCRAPINGBEE_API_KEY", "").strip()
SCRAPINGBEE_URL = "https://app.scrapingbee.com/api/v1/"

SCRAPER_API_KEY = os.getenv("SCRAPER_API_KEY", "").strip()
ZENROWS_API_KEY = os.getenv("ZENROWS_API_KEY", "").strip()
PROXY_URL = os.getenv("PROXY_URL", "").strip()

# Kredi maliyeti (her iki sağlayıcıda da aynı mantık):
#   JS render kapalı → 1 kredi/istek
#   JS render açık   → 5 kredi/istek
DEFAULT_PARAMS = {
    "block_ads": "true",
    "block_resources": "true",  # CSS/resim yükleme → daha hızlı
    "timeout": "8000",
    "country_code": "tr",       # Türk IP ile çek → Türk mağazaları daha iyi yanıt verir
}


def proxy_enabled() -> bool:
    return bool(
        SCRAPINGDOG_KEY
        or SCRAPINGBEE_KEY
        or SCRAPER_API_KEY
        or ZENROWS_API_KEY
        or PROXY_URL
        or os.getenv("PROXY_URL", "").strip()
        or os.getenv("SCRAPER_API_KEY", "").strip()
        or os.getenv("ZENROWS_API_KEY", "").strip()
    )


def _direct_get(target_url: str, timeout: int) -> str | None:
    """Proxy anahtarı yoksa (local/dev ortam) doğrudan dene."""
    try:
        resp = requests.get(
            target_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "tr-TR,tr;q=0.9",
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            },
            timeout=timeout,
        )
        return resp.text if resp.ok else None
    except Exception as exc:
        logger.warning("direct_get failed (%s): %s", target_url[:60], exc)
        return None


def _record_proxy_used(target_url: str) -> None:
    try:
        from app.admin_metrics import record_event
        record_event("proxy_used", source=target_url[:80])
    except Exception:
        pass


def _scrapingdog_get(target_url: str, render_js: bool, timeout: int) -> str | None:
    params = {
        "api_key": SCRAPINGDOG_KEY,
        "url": target_url,
        "dynamic": "true" if render_js else "false",
        # ScrapingBee'deki country_code=tr'nin karsiligi: Turk magazalari
        # yurt disi IP'lerine bos/engelli sayfa donuyor. Bu parametre
        # eksikti -- ScrapingDog oncelikli saglayici oldugu icin proxy'li
        # tum istekler rastgele ulkeden cikiyordu.
        "country": "tr",
    }
    try:
        resp = requests.get(SCRAPINGDOG_URL, params=params, timeout=timeout + 5)
        if resp.status_code == 200:
            logger.info("ScrapingDog OK: %s", target_url[:60])
            _record_proxy_used(target_url)
            return resp.text
        logger.warning("ScrapingDog %s: %s", resp.status_code, target_url[:60])
        return None
    except Exception as exc:
        logger.warning("ScrapingDog error (%s): %s", target_url[:60], exc)
        return None


def _scrapingbee_get(target_url: str, render_js: bool, timeout: int) -> str | None:
    params = {
        **DEFAULT_PARAMS,
        "api_key": SCRAPINGBEE_KEY,
        "url": target_url,
        "render_js": "true" if render_js else "false",
    }
    try:
        resp = requests.get(SCRAPINGBEE_URL, params=params, timeout=timeout + 5)
        if resp.status_code == 200:
            logger.info("ScrapingBee OK: %s", target_url[:60])
            _record_proxy_used(target_url)
            return resp.text
        logger.warning("ScrapingBee %s: %s", resp.status_code, target_url[:60])
        return None
    except Exception as exc:
        logger.warning("ScrapingBee error (%s): %s", target_url[:60], exc)
        return None


# ── Kredi koruması ────────────────────────────────────────────────────
# Proxy sağlayıcıları istek başına kredi düşüyor (JS render 5x). Aynı arama
# dakikalar içinde defalarca (kullanıcı + /fiyat sayfası + cron) aynı URL'yi
# proxy'den çekiyordu ve aylık kota birkaç günde bitiyordu. Önlemler:
#   1. Başarılı yanıtlar URL bazında PROXY_RESPONSE_TTL saniye bellekte tutulur.
#   2. Günlük kredi bütçesi (PROXY_DAILY_CREDIT_BUDGET); aşılınca proxy'siz
#      doğrudan istek denenir, kota bitmez.
#   3. Aynı host art arda PROXY_HOST_FAIL_LIMIT kez başarısız olursa
#      PROXY_HOST_COOLDOWN saniye o host için proxy kredisi harcanmaz.
#   4. Aynı URL için eşzamanlı istekler tek proxy çağrısına indirgenir.
import threading as _threading
import time as _time
from urllib.parse import urlparse as _urlparse

PROXY_RESPONSE_TTL = int(os.getenv("PROXY_RESPONSE_TTL", "1800"))
PROXY_DAILY_CREDIT_BUDGET = int(os.getenv("PROXY_DAILY_CREDIT_BUDGET", "400"))
PROXY_HOST_FAIL_LIMIT = int(os.getenv("PROXY_HOST_FAIL_LIMIT", "3"))
PROXY_HOST_COOLDOWN = int(os.getenv("PROXY_HOST_COOLDOWN", "1800"))
_RESP_CACHE_MAX = 300

_lock = _threading.Lock()
_resp_cache: dict[tuple[str, bool], tuple[float, str]] = {}
_inflight: dict[tuple[str, bool], _threading.Event] = {}
_host_fail: dict[str, tuple[int, float]] = {}
_budget = {"day": "", "used": 0, "synced": ""}


def _today() -> str:
    return _time.strftime("%Y-%m-%d", _time.gmtime())


def _credit_cost(render_js: bool) -> int:
    return 5 if render_js else 1


def _budget_key(day: str) -> str:
    return f"proxy_credits|{day}"


def _roll_day_locked() -> None:
    if _budget["day"] != _today():
        _budget["day"] = _today()
        _budget["used"] = 0
        _budget["synced"] = ""


def _sync_budget_from_store() -> None:
    """Günün paylaşılan sayacını (Redis) bir kez oku: bellek içi sayaç her
    yeniden başlatmada / her worker'da sıfırdan başladığı için günlük bütçe
    fiilen aşılabiliyordu."""
    day = _today()
    with _lock:
        _roll_day_locked()
        if _budget["synced"] == day:
            return
        _budget["synced"] = day
    try:
        from app.redis_cache import rget_int
        stored = rget_int(_budget_key(day))
    except Exception:
        stored = None
    if stored:
        with _lock:
            if _budget["day"] == day:
                _budget["used"] = max(_budget["used"], stored)


def _budget_allows(cost: int) -> bool:
    _sync_budget_from_store()
    with _lock:
        _roll_day_locked()
        return _budget["used"] + cost <= PROXY_DAILY_CREDIT_BUDGET


def _budget_spend(cost: int) -> None:
    with _lock:
        _roll_day_locked()
        _budget["used"] += cost
        day = _budget["day"]
    try:
        from app.redis_cache import rincrby
        shared = rincrby(_budget_key(day), cost, ttl_seconds=2 * 86400)
    except Exception:
        shared = None
    if shared is not None:
        with _lock:
            if _budget["day"] == day:
                _budget["used"] = max(_budget["used"], shared)


def _host(url: str) -> str:
    try:
        return (_urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _host_in_cooldown(host: str) -> bool:
    with _lock:
        fails, last = _host_fail.get(host, (0, 0.0))
        if fails >= PROXY_HOST_FAIL_LIMIT and _time.time() - last < PROXY_HOST_COOLDOWN:
            return True
        if fails >= PROXY_HOST_FAIL_LIMIT:
            _host_fail.pop(host, None)  # soğuma bitti, yeniden dene
        return False


def _host_result(host: str, ok: bool) -> None:
    with _lock:
        if ok:
            _host_fail.pop(host, None)
        else:
            fails, _ = _host_fail.get(host, (0, 0.0))
            _host_fail[host] = (fails + 1, _time.time())


def proxy_stats() -> dict:
    """Yönetim/sağlık ekranı için kredi ve devre kesici durumu."""
    with _lock:
        cooling = {h: f for h, (f, t) in _host_fail.items()
                   if f >= PROXY_HOST_FAIL_LIMIT and _time.time() - t < PROXY_HOST_COOLDOWN}
        provider = (
            "scrapingdog" if SCRAPINGDOG_KEY
            else "scrapingbee" if SCRAPINGBEE_KEY
            else "proxy_url" if (PROXY_URL or os.getenv("PROXY_URL", "").strip())
            else "scraperapi" if (SCRAPER_API_KEY or os.getenv("SCRAPER_API_KEY", "").strip())
            else "zenrows" if (ZENROWS_API_KEY or os.getenv("ZENROWS_API_KEY", "").strip())
            else "direct"
        )
        return {
            "provider": provider,
            "day": _budget["day"] or _today(),
            "credits_used_today": _budget["used"],
            "daily_budget": PROXY_DAILY_CREDIT_BUDGET,
            "cached_responses": len(_resp_cache),
            "hosts_in_cooldown": cooling,
        }


def _reset_proxy_state_for_tests() -> None:
    with _lock:
        _resp_cache.clear()
        _inflight.clear()
        _host_fail.clear()
        _budget.update(day="", used=0, synced="")


def _provider_get(target_url: str, render_js: bool, timeout: int) -> str | None:
    if SCRAPINGDOG_KEY:
        return _scrapingdog_get(target_url, render_js, timeout)
    if SCRAPINGBEE_KEY:
        return _scrapingbee_get(target_url, render_js, timeout)
    proxy_url = PROXY_URL or os.getenv("PROXY_URL", "").strip()
    if proxy_url:
        first_proxy = proxy_url.split(",")[0].strip()
        try:
            resp = requests.get(
                target_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36", "Accept-Language": "tr-TR,tr;q=0.9"},
                proxies={"http": first_proxy, "https": first_proxy},
                timeout=timeout,
            )
            if resp.ok:
                _record_proxy_used(target_url)
                return resp.text
        except Exception as exc:
            logger.warning("PROXY_URL error (%s): %s", target_url[:60], exc)
    scraper_key = SCRAPER_API_KEY or os.getenv("SCRAPER_API_KEY", "").strip()
    if scraper_key:
        try:
            resp = requests.get(
                "https://api.scraperapi.com",
                params={"api_key": scraper_key, "url": target_url, "country_code": "tr", "render": "true" if render_js else "false"},
                timeout=timeout + 5,
            )
            if resp.ok:
                _record_proxy_used(target_url)
                return resp.text
        except Exception as exc:
            logger.warning("ScraperAPI error (%s): %s", target_url[:60], exc)
    zenrows_key = ZENROWS_API_KEY or os.getenv("ZENROWS_API_KEY", "").strip()
    if zenrows_key:
        try:
            resp = requests.get(
                "https://api.zenrows.com/v1/",
                params={"apikey": zenrows_key, "url": target_url, "proxy_country": "tr", "js_render": "true" if render_js else "false"},
                timeout=timeout + 5,
            )
            if resp.ok:
                _record_proxy_used(target_url)
                return resp.text
        except Exception as exc:
            logger.warning("ZenRows error (%s): %s", target_url[:60], exc)
    return _direct_get(target_url, timeout)


def proxy_get(target_url: str, render_js: bool = False, timeout: int = 10) -> str | None:
    """
    Hedef URL'yi proxy üzerinden çek (ScrapingDog varsa öncelikli, yoksa
    ScrapingBee, o da yoksa doğrudan requests). Başarısız olursa None döner.
    Kredi koruması: yanıt önbelleği, günlük bütçe, host devre kesici.
    """
    key = (target_url, bool(render_js))
    now = _time.time()
    with _lock:
        hit = _resp_cache.get(key)
        if hit and now - hit[0] < PROXY_RESPONSE_TTL:
            return hit[1]
        ev = _inflight.get(key)
        owner = ev is None
        if owner:
            ev = _threading.Event()
            _inflight[key] = ev
    if not owner:
        ev.wait(timeout + 6)
        with _lock:
            hit = _resp_cache.get(key)
        return hit[1] if hit else None

    try:
        paid = proxy_enabled()
        host = _host(target_url)
        cost = _credit_cost(render_js)
        if paid and (_host_in_cooldown(host) or not _budget_allows(cost)):
            # Kredi harcama: doğrudan dene (yerel/TR IP'de çoğu zaman yeter).
            html = _direct_get(target_url, timeout)
        else:
            html = _provider_get(target_url, render_js, timeout)
            if paid:
                _budget_spend(cost)
                _host_result(host, bool(html))
        if html:
            with _lock:
                if len(_resp_cache) >= _RESP_CACHE_MAX:
                    oldest = min(_resp_cache, key=lambda k: _resp_cache[k][0])
                    _resp_cache.pop(oldest, None)
                _resp_cache[key] = (_time.time(), html)
        return html
    finally:
        with _lock:
            _inflight.pop(key, None)
        ev.set()


def proxy_get_json(target_url: str, timeout: int = 10) -> dict | list | None:
    """JSON döndüren API'ler için."""
    html = proxy_get(target_url, timeout=timeout)
    if not html:
        return None
    try:
        import json
        return json.loads(html)
    except Exception:
        return None
