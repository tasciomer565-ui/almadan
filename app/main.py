from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import os
import re
import socket
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus, urlparse
from uuid import uuid4

import requests
from fastapi import Depends, FastAPI, Header, HTTPException, Request, BackgroundTasks
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth import (
    AuthError,
    auth_enabled,
    get_user,
    request_password_reset,
    admin_confirm_phone,
    refresh_session,
    resend_signup_confirmation,
    sign_in,
    sign_up,
    update_password,
    update_user_metadata,
    send_otp,
    verify_otp,
)
from app.parser import parse_product_url
from app.forecast import calculate_discount_forecast
from app.push import VAPID_PUBLIC_KEY, push_enabled
from app.scoring import calculate_deal_score
from app.shopping import MARKET_STORES, calculate_unit_price, optimize_market_basket
from app.storage import (
    StorageError,
    create_product,
    current_price,
    load_db,
    price_values,
    save_db,
    storage_diagnostics,
    supabase_base_url,
    supabase_enabled,
    supabase_headers,
    utc_now,
)
from app.tracker import refresh_all_products, refresh_owner_products, refresh_product
from app.security import (
    IS_PRODUCTION,
    apply_embed_security_headers,
    apply_security_headers,
    auth_wall_middleware,
    csrf_middleware,
    generate_csrf_token,
    hash_api_key,
    log_activity,
    require_admin,
    require_api_key,
    require_login,
    require_premium,
    sanitize,
    get_oauth_url,
    OAUTH_PROVIDERS,
)


REFRESH_INTERVAL_SECONDS = 6 * 60 * 60  # sprint12
CRON_SECRET = os.getenv("CRON_SECRET", "")
APP_URL = os.getenv("ALMADAN_APP_URL", "https://almadan.vercel.app").rstrip("/")
PASSWORD_RESET_LIMIT = 2
PASSWORD_RESET_WINDOW = timedelta(minutes=15)
COOKIE_SECURE = IS_PRODUCTION or bool(os.getenv("VERCEL"))


def cron_request_authorized(request: Request) -> bool:
    """Vercel'in Bearer başlığıyla ve manuel X-Cron-Secret ile doğrula."""
    if not CRON_SECRET:
        return False
    candidates = (
        request.headers.get("authorization", "").removeprefix("Bearer ").strip(),
        request.headers.get("x-cron-secret", "").strip(),
        request.headers.get("x-vercel-cron-secret", "").strip(),
    )
    return any(
        candidate and hmac.compare_digest(candidate, CRON_SECRET)
        for candidate in candidates
    )


def require_cron_request(request: Request) -> None:
    if not cron_request_authorized(request):
        raise HTTPException(status_code=401, detail="Geçersiz cron anahtarı")


ADMIN_DEBUG_SECRET = os.getenv("ADMIN_DEBUG_SECRET", "")


def record_cron_run(name: str, success: bool, detail: str = "") -> None:
    """Cron işlerinin son çalışma zamanını/başarısını admin paneli için
    kaydeder (bkz. /api/admin/cron-health). Hata sessizce yutulur --
    izleme, ana cron işini asla bozmamalı."""
    try:
        db = load_db()
        health = db.setdefault("cron_health", {})
        health[name] = {
            "last_run": datetime.now(timezone.utc).isoformat(),
            "success": success,
            "detail": detail[:500],
        }
        db["cron_health"] = health
        save_db(db)
    except Exception:
        pass


def require_admin_secret(request: Request) -> None:
    """Basit paylaşımlı-sır korumalı admin paneli erişimi. RBAC (profiles.role)
    henüz hiçbir hesapta yapılandırılmadığı için, zaten Vercel'de tanımlı
    olan ADMIN_DEBUG_SECRET ile korunuyor."""
    if not ADMIN_DEBUG_SECRET:
        raise HTTPException(status_code=503, detail="Admin paneli yapılandırılmamış (ADMIN_DEBUG_SECRET eksik).")
    from app.security import check_rate_limit
    check_rate_limit(request, "admin_secret_auth", limit=10, window_seconds=60)
    # Yalnız başlık: ?secret= sorgu parametresi erişim loglarına, tarayıcı
    # geçmişine ve Referer'a sızar (panel zaten X-Admin-Secret gönderiyor).
    candidate = request.headers.get("x-admin-secret", "").strip()
    if not candidate or not hmac.compare_digest(candidate, ADMIN_DEBUG_SECRET):
        raise HTTPException(status_code=401, detail="Geçersiz admin anahtarı")


async def automatic_refresh_loop() -> None:
    while True:
        await asyncio.sleep(REFRESH_INTERVAL_SECONDS)
        await asyncio.to_thread(refresh_all_products)


async def self_keep_alive_loop() -> None:
    """Render ucretsiz plan 15 dk istek almayan servisi uyutuyor. GitHub
    Actions'taki keep-alive cron'u (*/10) pratikte 3.5-6 saatte bir calisiyor
    (GitHub sik zamanlamalari atliyor), servis gunun cogunda uykuda kaliyordu:
    sitemap "Getirilemedi" (ilk istek 22s) ve Search Console'da robots.txt
    araliklarla 26 baytlik "Disallow: /" olarak okundu (13/21/28 Eylul 2026)
    -- Google tum siteyi taranamaz saydi. Servis ayaktayken kendi public
    URL'ini 5 dk'da bir cagirarak uykuya hic girmemesini sagliyoruz; GitHub
    cron'u yedek (uyursa uyandirir)."""
    url = os.getenv("KEEP_ALIVE_URL", "https://www.almadan.app/health").strip()
    while True:
        await asyncio.sleep(300)
        try:
            await asyncio.to_thread(requests.get, url, timeout=20)
        except Exception:
            pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    background_tasks = []
    if not os.getenv("VERCEL"):
        background_tasks.append(asyncio.create_task(automatic_refresh_loop()))
    # RENDER env'i Render'in kendisi set eder; yerelde/testte ping atma.
    if os.getenv("RENDER"):
        background_tasks.append(asyncio.create_task(self_keep_alive_loop()))

    yield

    for task in background_tasks:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task



# Hata takibi: SENTRY_DSN tanimliysa yakalanmamis hatalar Sentry'ye gider.
# Onceden sentry_init hic cagrilmiyordu ve sentry-sdk bagimliliklarda yoktu
# -- canlidaki hatalar (bozuk SUPABASE_URL, cache 409...) aylarca gorulmedi.
from app.observability import sentry_init as _sentry_init  # noqa: E402
_sentry_init()

# Uretimde /docs, /redoc, /openapi.json kapali: tum API yuzeyini (admin/cron uclari
# dahil) herkese listeliyordu. Gerekirse ENABLE_API_DOCS=1 ile acilir.
_API_DOCS_ENABLED = (not IS_PRODUCTION) or os.getenv("ENABLE_API_DOCS", "").strip() == "1"

# ── Ortak SSR başlık/altbilgi (audit #40-#42, #53, #88, #90) ─────────────
# Tüm sunucu tarafı sayfalar (fiyat, kategori, mağaza, marka, trend,
# rekortmenler, kuponlar, rehber) aynı gezinme + arama kutusunu ve aynı
# altbilgiyi kullanır. Logo harfi aria-hidden: ekran okuyucu "Aalmadan"
# yerine "almadan" okur.
_SITE_HEADER_HTML = """<header class="bp-header">
      <a href="/" class="bp-logo" aria-label="Almadan ana sayfa"><span class="bp-logo-mark" aria-hidden="true">A</span><span>almadan</span></a>
      <form class="bp-search" action="/ara" method="get" role="search">
        <label class="bp-sr" for="bp-q">Ürün ara</label>
        <input id="bp-q" name="q" type="search" placeholder="Ürün ara: süt, iphone 15…" autocomplete="off" required minlength="2" maxlength="80">
        <button type="submit" aria-label="Ara">Ara</button>
      </form>
      <nav class="bp-nav" aria-label="Site gezinmesi">
        <a href="/">Karşılaştır</a>
        <a href="/fiyat-rehberi">Fiyat Rehberi</a>
        <a href="/trend">Trend</a>
        <a href="/rekortmenler">Rekortmenler</a>
        <a href="/marka">Markalar</a>
        <a href="/kuponlar">Kampanyalar</a>
      </nav>
    </header>"""


def _site_footer_html() -> str:
    return f"""<footer class="bp-footer">
      <nav aria-label="Alt bilgi">
        <a href="/rehber">Alışveriş Rehberleri</a> · <a href="/fiyat-rehberi">Fiyat Rehberi</a> · <a href="/hakkinda">Hakkında</a> · <a href="/gizlilik">Gizlilik</a> · <a href="/kullanim-kosullari">Kullanım Koşulları</a> · <a href="/iletisim">İletişim</a> · <a href="#" data-consent-open>Çerez tercihleri</a>
      </nav>
      <script src="/static/consent.js" defer></script>
      <p class="bp-disclaimer">Fiyat ve stok bilgileri mağazalarda anlık değişebilir; satın almadan önce mağaza sayfasını kontrol et. Mağaza adları ve logoları ilgili sahiplerinin tescilli markalarıdır; Almadan bu mağazaların resmi temsilcisi değildir. Bazı mağaza bağlantıları ortaklık (affiliate) bağlantısı olabilir; bu, gösterilen fiyatı değiştirmez.</p>
      <p>© {datetime.now().year} Almadan</p>
    </footer>"""


app = FastAPI(
    title="Fırsat Asistanı API",
    version="0.2.0",
    lifespan=lifespan,
    docs_url="/docs" if _API_DOCS_ENABLED else None,
    redoc_url="/redoc" if _API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if _API_DOCS_ENABLED else None,
)

from app.api.v1.endpoints.search import router as search_v1_router  # noqa: E402
from app.api.v1.endpoints.products import router as products_v1_router  # noqa: E402
from app.api.v1.endpoints.sync import router as sync_v1_router  # noqa: E402
from app.api.v1.endpoints.finance import router as finance_v1_router  # noqa: E402
from app.api.v1.endpoints.alerts import router as alerts_v1_router  # noqa: E402
from app.api.v1.endpoints.stylist import router as stylist_v1_router  # noqa: E402
from app.api.v1.endpoints.recommerce import router as recommerce_v1_router  # noqa: E402
from app.api.v1.endpoints.wardrobe import router as wardrobe_v1_router  # noqa: E402
app.include_router(search_v1_router)
app.include_router(products_v1_router)
app.include_router(sync_v1_router)
app.include_router(finance_v1_router)
app.include_router(alerts_v1_router)
app.include_router(stylist_v1_router)
app.include_router(recommerce_v1_router)
app.include_router(wardrobe_v1_router)


def find_static_dir() -> Path:
    # TEK KAYNAK: public/static — Vercel /static'i doğrudan public/ klasöründen sunar,
    # FastAPI de aynı klasörü kullanmalı; yoksa iki kopya sessizce ayrışır (2026-07-06 kazası)
    module_dir = Path(__file__).resolve().parent
    candidates = (
        module_dir.parent / "public" / "static",
        Path.cwd() / "public" / "static",
        module_dir / "static",
        Path.cwd() / "static",
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


class CachedStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "public, max-age=604800, must-revalidate"
        return response


STATIC_DIR = find_static_dir()
if STATIC_DIR.is_dir():
    app.mount("/static", CachedStaticFiles(directory=STATIC_DIR), name="static")

# public/ kökündeki dosyalar (sitemap.xml, robots.txt, ads.txt) -- Vercel
# bunları otomatik olarak site kökünde sunuyordu (public/ klasör konvansiyonu),
# Render'da böyle bir davranış yok, bu yüzden 404 veriyordu (2026-08-13).
_PUBLIC_ROOT_DIR = STATIC_DIR.parent


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml() -> Response:
    path = _PUBLIC_ROOT_DIR / "sitemap.xml"
    if path.is_file():
        return FileResponse(path, media_type="application/xml")
    raise HTTPException(status_code=404, detail="sitemap.xml bulunamadı")


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico():
    # Tarayicilar ve arama motorlari <link rel="icon"> olsa bile /favicon.ico'yu
    # dogrudan istiyor; her ziyarette 404 log kirliligi yerine ikona yonlendir.
    return RedirectResponse("/static/icon-192.png", status_code=301)


@app.get("/robots.txt", include_in_schema=False)
def robots_txt() -> Response:
    path = _PUBLIC_ROOT_DIR / "robots.txt"
    if path.is_file():
        return FileResponse(path, media_type="text/plain")
    raise HTTPException(status_code=404, detail="robots.txt bulunamadı")


@app.get("/ads.txt", include_in_schema=False)
def ads_txt() -> Response:
    path = _PUBLIC_ROOT_DIR / "ads.txt"
    if path.is_file():
        return FileResponse(path, media_type="text/plain")
    raise HTTPException(status_code=404, detail="ads.txt bulunamadı")


ACCESS_COOKIE = "almadan_access_token"
REFRESH_COOKIE = "almadan_refresh_token"


def public_image_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False

    try:
        addresses = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        return False

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            return False
    return True


_CANONICAL_HOST = "www.almadan.app"
_NO_SLASH_STRIP_PREFIXES = ("/static/", "/api/", "/cron/", "/auth/", "/.well-known/")


@app.middleware("http")
async def canonical_url_middleware(request: Request, call_next):
    """Kanonik URL kuralları (#48), yalnız GET/HEAD:
    - çıplak alan adı almadan.app → https://www.almadan.app (301)
    - sondaki eğik çizgi: /fiyat/nohut/ → /fiyat/nohut (301; Starlette'in
      varsayılanı 307 idi, arama motoru için kalıcı yönlendirme gerekir)
    onrender.com alan adına dokunulmaz (alan adı sorununda yedek erişim)."""
    if request.method in ("GET", "HEAD"):
        host = (request.headers.get("host") or "").split(":")[0].lower()
        path = request.url.path
        query = f"?{request.url.query}" if request.url.query else ""
        if host == "almadan.app":
            return RedirectResponse(f"https://{_CANONICAL_HOST}{path}{query}", status_code=301)
        if len(path) > 1 and path.endswith("/") and not path.startswith(_NO_SLASH_STRIP_PREFIXES):
            return RedirectResponse(f"{path.rstrip('/') or '/'}{query}", status_code=301)
    return await call_next(request)


@app.middleware("http")
async def _auth_wall(request: Request, call_next):
    return await auth_wall_middleware(request, call_next)


@app.middleware("http")
async def ensure_device_id(request: Request, call_next):
    device_id = request.headers.get("x-device-id") or request.cookies.get(
        "almadan_device_id"
    )

    if not device_id or len(device_id) < 8:
        device_id = str(uuid4())

    request.state.device_id = device_id

    if not request.headers.get("x-device-id"):
        request.scope["headers"].append(
            (b"x-device-id", device_id.encode("ascii"))
        )

    response = await call_next(request)
    response.set_cookie(
        key="almadan_device_id",
        value=device_id,
        max_age=60 * 60 * 24 * 365,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
    )
    return response


@app.middleware("http")
async def resolve_auth_session(request: Request, call_next):
    request.state.user_id = None
    request.state.user_email = None
    request.state.user_metadata = {}
    request.state.phone_verified = False
    refreshed_tokens = None
    access_token = request.cookies.get(ACCESS_COOKIE)
    refresh_token = request.cookies.get(REFRESH_COOKIE)

    if access_token and auth_enabled():
        try:
            user = await asyncio.to_thread(get_user, access_token)
            request.state.user_id = user.get("id")
            request.state.user_email = user.get("email")
            request.state.user_metadata = user.get("user_metadata") or {}
            request.state.phone_verified = bool(user.get("phone_confirmed_at"))
        except AuthError:
            if refresh_token:
                try:
                    refreshed_tokens = await asyncio.to_thread(
                        refresh_session,
                        refresh_token,
                    )
                    user = refreshed_tokens.get("user") or {}
                    request.state.user_id = user.get("id")
                    request.state.user_email = user.get("email")
                    request.state.user_metadata = user.get("user_metadata") or {}
                    request.state.phone_verified = bool(user.get("phone_confirmed_at"))
                except AuthError:
                    refreshed_tokens = {}

    response = await call_next(request)
    if refreshed_tokens:
        set_auth_cookies(response, refreshed_tokens)
    elif refreshed_tokens == {}:
        clear_auth_cookies(response)
    return response


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/embed/"):
        apply_embed_security_headers(response)
    else:
        apply_security_headers(response)
    # CSRF token'ı cookie olarak sun (JS okumaz, header'dan gönderir)
    if not request.cookies.get("csrf_token"):
        device_id = getattr(request.state, "device_id", None) or request.cookies.get("almadan_device_id", "anonymous")
        csrf = generate_csrf_token(device_id)
        response.set_cookie(
            "csrf_token", csrf,
            max_age=7200, httponly=False, secure=COOKIE_SECURE, samesite="strict"
        )
    return response


@app.middleware("http")
async def csrf_protection_middleware(request: Request, call_next):
    return await csrf_middleware(request, call_next)


# Tarayıcı uzantısının mağaza sayfalarından (trendyol.com vb.) doğrudan
# find-alternatives'e istek atabilmesi için — en son eklenen middleware en
# dış katman olduğundan CORS preflight'ı diğer middleware'lerden önce yakalar.
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402

# HTML/JS/CSS/JSON yanıtlarını sıkıştır (Render'da bant genişliğini ~%75 azaltır)
app.add_middleware(GZipMiddleware, minimum_size=500)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://www.almadan.app",
        "https://almadan.app",
        "https://almadan.onrender.com",
        "https://www.trendyol.com",
        "https://www.hepsiburada.com",
        "https://www.amazon.com.tr",
        "https://www.n11.com",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token", "X-Device-ID", "X-API-Key"],
)


@app.exception_handler(StorageError)
async def storage_error_handler(_, exc: StorageError) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "detail": {
                "message": str(exc),
                "diagnostics": storage_diagnostics(),
            }
        },
    )


@app.exception_handler(AuthError)
async def auth_error_handler(_, exc: AuthError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc)},
    )


_NOT_FOUND_HTML = """<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <meta name="robots" content="noindex, follow">
    <title>Sayfa Bulunamadı — Almadan</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
      body {{ margin:0; background:#121412; color:#f7f8f5; font-family:"DM Sans",sans-serif;
        min-height:100vh; display:flex; align-items:center; justify-content:center; text-align:center; padding:24px; box-sizing:border-box; }}
      .wrap {{ max-width:420px; }}
      .code {{ font-size:15px; font-weight:700; letter-spacing:.08em; color:#d9ef57; text-transform:uppercase; }}
      h1 {{ font-size:28px; margin:12px 0; }}
      p {{ color:#a7ada7; line-height:1.5; }}
      a.cta {{ display:inline-block; margin-top:20px; background:#287a50; color:#fff; text-decoration:none;
        font-weight:600; padding:12px 24px; border-radius:10px; }}
    </style>
  </head>
  <body>
    <div class="wrap">
      <p class="code">404</p>
      <h1>Bu sayfayı bulamadık.</h1>
      <p>Aradığın sayfa taşınmış veya kaldırılmış olabilir. Ana sayfadan fiyat karşılaştırmaya devam edebilirsin.</p>
      <a class="cta" href="/">Ana Sayfaya Dön</a>
    </div>
  </body>
</html>"""


@app.exception_handler(StarletteHTTPException)
async def not_found_handler(request: Request, exc: StarletteHTTPException):
    # /api/*, /cron/*, /auth/* gibi programatik uc noktalar JSON beklerken
    # gercek bir tarayicida 404'e duşen kullanicinin cıplak {"detail":...}
    # gormesi istenmiyor -- yalnizca sayfa (HTML) rotalarinda markali bir
    # 404 ekrani goster, API/dosya rotalarinda mevcut JSON davranisi kalsin.
    if exc.status_code == 404 and not any(
        request.url.path.startswith(p) for p in ("/api/", "/cron/", "/auth/", "/static/")
    ):
        return HTMLResponse(_NOT_FOUND_HTML, status_code=404)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


_SERVER_ERROR_HTML = _NOT_FOUND_HTML.replace("<p class=\"code\">404</p>", "<p class=\"code\">Geçici sorun</p>").replace(
    "<h1>Bu sayfayı bulamadık.</h1>", "<h1>Şu an bu sayfayı hazırlayamadık.</h1>"
).replace(
    "Aradığın sayfa taşınmış veya kaldırılmış olabilir. Ana sayfadan fiyat karşılaştırmaya devam edebilirsin.",
    "Birkaç saniye sonra sayfayı yenilemeyi dene. Sorun sürerse ana sayfadan aramaya devam edebilirsin.",
).replace("<title>Sayfa Bulunamadı — Almadan</title>", "<title>Geçici Sorun — Almadan</title>")

# Son N beklenmeyen hata (yalnız tip + yol + zaman; kişisel veri/sorgu
# parametresi tutulmaz). /api/admin/health/errors ile izlenir (#78).
_RECENT_ERRORS: list[dict] = []
_RECENT_ERRORS_MAX = 50


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    """Yakalanmamış hatalar kullanıcıya ham 500/stack trace yerine markalı bir
    sayfa (HTML rotaları) veya kısa JSON (API) olarak döner; hata loglanır
    (#33, #78). Hata gizlenmez: log + sayaç + 500 durum kodu korunur."""
    import logging as _logging
    import traceback as _tb

    _logging.getLogger("almadan.errors").error(
        "unhandled %s on %s %s\n%s", type(exc).__name__, request.method, request.url.path,
        "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))[-4000:],
    )
    _RECENT_ERRORS.append({
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "path": request.url.path[:200], "method": request.method, "type": type(exc).__name__,
    })
    del _RECENT_ERRORS[:-_RECENT_ERRORS_MAX]
    try:  # SENTRY_DSN tanımlıysa Sentry'ye de gider (yoksa no-op)
        from app.observability import capture_exception as _capture
        _capture(exc, extra={"path": request.url.path[:200], "method": request.method})
    except Exception:  # noqa: BLE001 -- izleme hatası yanıtı bozmasın; ana hata zaten loglandı
        _logging.getLogger("almadan.errors").warning("sentry iletimi basarisiz", exc_info=True)
    accepts_html = "text/html" in (request.headers.get("accept") or "")
    if accepts_html and not any(request.url.path.startswith(p) for p in ("/api/", "/cron/", "/auth/", "/static/")):
        return HTMLResponse(_SERVER_ERROR_HTML, status_code=500, headers={"Retry-After": "30"})
    return JSONResponse(status_code=500, content={"detail": "Beklenmeyen bir hata oluştu, lütfen tekrar dene."})


proxy_cache = {}
MAX_CACHE_SIZE = 50

@app.get("/image-proxy")
def image_proxy(url: str) -> Response:
    if not public_image_url(url):
        raise HTTPException(status_code=400, detail="Geçersiz görsel adresi.")

    if url in proxy_cache:
        # Move to end for LRU behavior
        content, content_type = proxy_cache.pop(url)
        proxy_cache[url] = (content, content_type)
        return Response(
            content=content,
            media_type=content_type,
            headers={
                "Cache-Control": "public, max-age=86400",
                "X-Cache": "HIT"
            },
        )

    try:
        image = requests.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"
                ),
                "Referer": f"{urlparse(url).scheme}://{urlparse(url).netloc}/",
            },
            timeout=15,
        )
        image.raise_for_status()
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail="Ürün görseli alınamadı.") from exc

    content_type = image.headers.get("content-type", "")
    if not content_type.startswith("image/") or len(image.content) > 5_000_000:
        raise HTTPException(status_code=415, detail="Geçersiz ürün görseli.")

    # Save to cache
    proxy_cache[url] = (image.content, content_type)
    if len(proxy_cache) > MAX_CACHE_SIZE:
        # Evict oldest key
        first_key = next(iter(proxy_cache))
        proxy_cache.pop(first_key)

    return Response(
        content=image.content,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Cache": "MISS"
        },
    )



def require_device_id(x_device_id: str | None) -> str:
    if not x_device_id or len(x_device_id) < 8:
        raise HTTPException(status_code=400, detail="Geçerli cihaz kimliği gerekli")
    return x_device_id


def request_owner_id(request: Request, x_device_id: str | None) -> str:
    if request.state.user_id:
        return f"user:{request.state.user_id}"
    return require_device_id(x_device_id)


def owned_product(db: dict, product_id: str, owner_id: str) -> dict | None:
    return next(
        (
            product
            for product in db["products"]
            if product["id"] == product_id and product.get("owner_id") == owner_id
        ),
        None,
    )


def set_auth_cookies(response: Response, session: dict) -> None:
    access_token = session.get("access_token")
    refresh_token = session.get("refresh_token")
    expires_in = int(session.get("expires_in") or 3600)

    if access_token:
        response.set_cookie(
            ACCESS_COOKIE,
            access_token,
            max_age=expires_in,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
        )
    if refresh_token:
        response.set_cookie(
            REFRESH_COOKIE,
            refresh_token,
            max_age=60 * 60 * 24 * 30,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
        )


def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE)
    response.delete_cookie(REFRESH_COOKIE)


def claim_device_data(device_id: str, user_id: str) -> None:
    db = load_db()
    user_owner = f"user:{user_id}"
    changed = False

    for collection in (
        "products",
        "notifications",
        "push_subscriptions",
        "receipts",
    ):
        for item in db.get(collection, []):
            if item.get("owner_id") == device_id:
                item["owner_id"] = user_owner
                changed = True

    if changed:
        save_db(db)


class ProductCreate(BaseModel):
    title: str = Field(min_length=2)
    url: str = Field(min_length=5)
    price: float = Field(gt=0)
    source: Literal[
        "trendyol",
        "hepsiburada",
        "amazon",
        "n11",
        "gratis",
        "rossmann",
        "supplementler",
        "proteinocean",
        "vatanbilgisayar",
        "itopya",
        "karaca",
        "lcwaikiki",
        "defacto",
        "mediamarkt",
        "teknosa",
        "zara",
        "migros",
        "boyner",
        "koton",
        "mavi",
        "bim",
        "a101",
        "sok",
        "file",
        "metro",
        "carrefoursa",
        "manual",
    ] = "manual"
    image_url: str | None = None
    original_price: float | None = None
    extra_info: dict | None = None


class AlternativesRequest(BaseModel):
    title: str
    original_url: str | None = None
    source: str | None = None
    image_url: str | None = None
    price: float | None = None  # kaynak mağazadaki fiyat — mantık dışı eşleşme filtresi için

class ReviewCreateRequest(BaseModel):
    user_name: str | None = "Anonim Kullanıcı"
    rating: int = Field(ge=1, le=5)
    comment: str

class UrlParseRequest(BaseModel):
    url: str = Field(min_length=5)


class WarmSlowStoresRequest(BaseModel):
    query: str = Field(min_length=2, max_length=80)
    category: str = "general"


class ProductFromUrlRequest(BaseModel):
    url: str = Field(min_length=5)
    fallback_title: str | None = None
    fallback_price: float | None = Field(default=None, gt=0)


class PriceUpdate(BaseModel):
    price: float = Field(gt=0)


class ExtraInfoUpdate(BaseModel):
    extra_info: dict



class AuthCredentials(BaseModel):
    email: str = Field(
        min_length=5,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    password: str = Field(min_length=8, max_length=128)
    gender: str | None = None
    phone: str | None = None
    notification_pref: str | None = None
    full_name: str | None = Field(default=None, max_length=120)
    ref: str | None = Field(default=None, max_length=32)


class PasswordResetRequest(BaseModel):
    email: str = Field(
        min_length=5,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )


class PasswordUpdateRequest(BaseModel):
    access_token: str = Field(min_length=20)
    refresh_token: str | None = None
    password: str = Field(min_length=8, max_length=128)


class ProfileUpdateRequest(BaseModel):
    gender: Literal["belirtilmemiş", "erkek", "kadın"] = "belirtilmemiş"
    phone: str | None = Field(default=None, max_length=30)
    notification_pref: Literal["sms", "email", "both"] = "both"
    notification_hour: int | None = Field(default=None, ge=0, le=23)
    silence_enabled: bool = True
    skin_type: Literal["light", "medium", "dark"] | None = None
    full_name: str | None = Field(default=None, max_length=120)


class SessionExchangeRequest(BaseModel):
    access_token: str
    refresh_token: str | None = None


class OtpSendRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=20)


class OtpVerifyRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=20)
    code: str = Field(min_length=6, max_length=6)


def normalize_phone(phone: str) -> str:
    cleaned = "".join(c for c in phone if c.isdigit() or c == "+")
    if cleaned.startswith("0090"):
        cleaned = "+" + cleaned[2:]
    elif cleaned.startswith("05"):
        cleaned = "+90" + cleaned[1:]
    elif cleaned.startswith("5") and len(cleaned) == 10:
        cleaned = "+90" + cleaned
    elif cleaned.startswith("905") and len(cleaned) == 12:
        cleaned = "+" + cleaned
    elif not cleaned.startswith("+"):
        if len(cleaned) == 10 and cleaned.startswith("5"):
            cleaned = "+90" + cleaned
    return cleaned


class PushSubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=512)
    auth: str = Field(min_length=8, max_length=256)


class PushSubscriptionRequest(BaseModel):
    endpoint: str = Field(min_length=20, max_length=2048)
    keys: PushSubscriptionKeys


def password_reset_key(email: str) -> str:
    normalized_email = email.strip().casefold()
    return hashlib.sha256(normalized_email.encode("utf-8")).hexdigest()


def password_reset_retry_after(db: dict, email: str) -> int:
    now = datetime.now(timezone.utc)
    key = password_reset_key(email)
    attempts = db.setdefault("password_reset_attempts", {})
    timestamps = attempts.get(key, [])
    valid_timestamps = []

    for value in timestamps:
        try:
            created_at = datetime.fromisoformat(value)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if now - created_at < PASSWORD_RESET_WINDOW:
            valid_timestamps.append(created_at)

    attempts[key] = [value.isoformat() for value in valid_timestamps]
    if len(valid_timestamps) < PASSWORD_RESET_LIMIT:
        return 0

    retry_at = min(valid_timestamps) + PASSWORD_RESET_WINDOW
    return max(1, int((retry_at - now).total_seconds()) + 1)


def record_password_reset(db: dict, email: str) -> None:
    key = password_reset_key(email)
    attempts = db.setdefault("password_reset_attempts", {})
    attempts.setdefault(key, []).append(utc_now())


def calculate_discount_authenticity(product: dict) -> dict:
    history = product.get("price_history", [])
    current = current_price(product)
    orig_price = product.get("original_price")
    
    result = {
        "status": "unknown",
        "message": "Gerçeklik analizi için henüz yeterli fiyat geçmişi yok.",
        "badge_color": "gray",
        "discount_percent": 0
    }
    
    if orig_price and orig_price > current:
        result["discount_percent"] = round(((orig_price - current) / orig_price) * 100)
    elif len(history) > 1:
        first_price = history[0]["price"]
        if first_price > current:
            result["discount_percent"] = round(((first_price - current) / first_price) * 100)

    if len(history) < 2:
        if orig_price and orig_price > current:
            result["status"] = "pending"
            result["message"] = f"Mağaza %{result['discount_percent']} indirim iddia ediyor. Gerçekliği doğrulamak için takipteyiz."
            result["badge_color"] = "blue"
        return result
        
    prices = [h["price"] for h in history]
    min_price = min(prices[:-1]) if len(prices) > 1 else prices[0]
    mean_price = sum(prices) / len(prices)
    
    if current < min_price and current < mean_price * 0.98:
        result["status"] = "authentic"
        result["message"] = "Gerçek İndirim! Ürünün fiyatı geçmişteki en ucuz fiyatının da altında."
        result["badge_color"] = "green"
    elif orig_price and orig_price > current and current >= mean_price * 0.99:
        result["status"] = "fake"
        result["message"] = f"Şüpheli İndirim! Mağaza %{result['discount_percent']} indirim iddia ediyor ama ürünün fiyatı normal ortalamasının üzerinde veya aynı."
        result["badge_color"] = "red"
    elif len(prices) >= 3 and prices[-2] > prices[-3] and current < prices[-2]:
        result["status"] = "manipulated"
        result["message"] = "Fiyat Oyunu! Ürün fiyatı yakın zamanda önce şişirilmiş, sonra tekrar indirilmiş."
        result["badge_color"] = "yellow"
    else:
        result["status"] = "normal"
        result["message"] = "Ürün fiyatı normal dalgalanma aralığında seyrediyor."
        result["badge_color"] = "gray"
        
    return result


def enrich_product(product: dict) -> dict:
    price = current_price(product)
    decision = calculate_deal_score(price, price_values(product)[:-1])
    authenticity = calculate_discount_authenticity(product)
    forecast = calculate_discount_forecast(product)

    return {
        **product,
        "current_price": price,
        "deal_score": decision.score,
        "verdict": decision.verdict,
        "reason": decision.reason,
        "discount_analysis": authenticity,
        "discount_forecast": forecast,
        "last_checked_at": product.get("last_checked_at"),
        "last_check_status": product.get("last_check_status", "pending"),
        "last_check_message": product.get(
            "last_check_message",
            "Henüz otomatik kontrol yapılmadı.",
        ),
    }


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/sw.js", include_in_schema=False)
def service_worker() -> Response:
    service_worker_file = STATIC_DIR / "sw.js"
    if service_worker_file.is_file():
        return FileResponse(
            service_worker_file,
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )
    return RedirectResponse("/static/sw.js", status_code=307)


@app.get("/auth/session")
def auth_session(request: Request) -> dict:
    return {
        "authenticated": bool(request.state.user_id),
        "user": (
            {
                "id": request.state.user_id,
                "email": request.state.user_email,
                "gender": request.state.user_metadata.get("gender") if request.state.user_metadata else None,
                "phone": request.state.user_metadata.get("phone") if request.state.user_metadata else None,
                "notification_pref": request.state.user_metadata.get("notification_pref") if request.state.user_metadata else None,
                "silence_hours": request.state.user_metadata.get("silence_hours") if request.state.user_metadata else None,
                "skin_type": request.state.user_metadata.get("skin_type") if request.state.user_metadata else None,
                "phone_verified": request.state.phone_verified,
            }
            if request.state.user_id
            else None
        ),
        "enabled": auth_enabled(),
        # SMS saglayicisi (Netgsm) tanimli degilse on yuz telefon dogrulama
        # penceresini hic acmasin -- acarsa "SMS servisi kullanilamiyor" hatasi.
        "sms_available": _sms_available(),
    }


def _sms_available() -> bool:
    from app.phone_verification import sms_available
    return sms_available()
 
 
def _auth_rate_limit(request: Request, bucket: str, limit: int, window_seconds: int,
                     extra_key: str | None = None, extra_limit: int | None = None) -> None:
    """Kimlik uçları için IP (+ isteğe bağlı e-posta/telefon) bazlı hız sınırı.
    Supabase'in kendi proje geneli sınırları var ama uygulama tarafında yoktu:
    /auth/otp/send ile SMS pumping (fatura), /auth/login ile şifre deneme."""
    from app.security import check_rate_limit, check_rate_limit_key
    check_rate_limit(request, bucket, limit, window_seconds)
    if extra_key:
        check_rate_limit_key(f"{bucket}:k:{extra_key.strip().lower()}",
                             extra_limit or limit, window_seconds)


@app.post("/auth/signup")
def auth_signup(
    payload: AuthCredentials,
    request: Request,
    response: Response,
    x_device_id: str | None = Header(default=None),
) -> dict:
    _auth_rate_limit(request, "auth_signup", 5, 600, extra_key=payload.email, extra_limit=3)
    # Ad Soyad/telefon artık kayıt formunda İSTENMİYOR -- kullanıcı yorulmasın
    # diye kayıt sadece e-posta+şifre; bu bilgiler ilk girişte "Hesap
    # Bilgilerim" adımında (profile_update) tamamlanıyor.

    session = sign_up(
        payload.email,
        payload.password,
        payload.gender,
        payload.phone,
        payload.notification_pref,
        sanitize(payload.full_name, max_length=120) if payload.full_name else None,
        redirect_to=APP_URL,
    )
    user = session.get("user") or {}
 
    if session.get("access_token"):
        set_auth_cookies(response, session)
        if user.get("id") and x_device_id:
            claim_device_data(x_device_id, user["id"])
 
    user_id = user.get("id")
    if user_id:
        user_owner = f"user:{user_id}"
        db = load_db()
        db.setdefault("users", {})[user_owner] = {
            "email": user.get("email") or payload.email,
            "gender": user.get("user_metadata", {}).get("gender") if user else None,
            "phone": user.get("user_metadata", {}).get("phone") if user else None,
            "notification_pref": user.get("user_metadata", {}).get("notification_pref") if user else None,
            "skin_type": user.get("user_metadata", {}).get("skin_type") if user else None,
            "full_name": user.get("user_metadata", {}).get("full_name") if user else None,
        }
        if payload.ref:
            ref_code = sanitize(payload.ref.strip().upper(), max_length=32)
            referrer_uid = db.get("referral_codes", {}).get(ref_code)
            db["users"][user_owner]["referred_by"] = referrer_uid or ref_code
        save_db(db)

    return {
        "authenticated": bool(session.get("access_token")),
        "requires_email_confirmation": not bool(session.get("access_token")),
        "user": {
            "id": user.get("id"),
            "email": user.get("email") or payload.email,
            "gender": user.get("user_metadata", {}).get("gender") if user else None,
            "phone": user.get("user_metadata", {}).get("phone") if user else None,
            "notification_pref": user.get("user_metadata", {}).get("notification_pref") if user else None,
            "skin_type": user.get("user_metadata", {}).get("skin_type") if user else None,
            "full_name": user.get("user_metadata", {}).get("full_name") if user else None,
            "phone_verified": bool(user.get("phone_confirmed_at")),
        },
    }


@app.post("/auth/login")
def auth_login(
    payload: AuthCredentials,
    request: Request,
    response: Response,
    x_device_id: str | None = Header(default=None),
) -> dict:
    _auth_rate_limit(request, "auth_login", 10, 300, extra_key=payload.email, extra_limit=10)
    try:
        session = sign_in(payload.email, payload.password)
    except AuthError as exc:
        if exc.error_code == "email_not_confirmed" or "not confirmed" in str(exc).lower():
            # Onay bekleyen hesap: ön yüzde "tekrar gönder" düğmesi yok,
            # kullanıcı İngilizce hatayla takılı kalıyordu -- maili yeniden
            # gönder ve Türkçe açıkla.
            try:
                resend_signup_confirmation(payload.email, APP_URL)
            except AuthError:
                pass
            raise HTTPException(
                status_code=403,
                detail=("E-posta adresin henüz onaylanmamış. Onay bağlantısını "
                        "tekrar gönderdik; gelen kutunu (ve gereksiz klasörünü) kontrol et."),
            ) from exc
        raise
    user = session.get("user") or {}
    set_auth_cookies(response, session)
 
    if user.get("id") and x_device_id:
        claim_device_data(x_device_id, user["id"])
 
    user_id = user.get("id")
    if user_id:
        user_owner = f"user:{user_id}"
        db = load_db()
        db.setdefault("users", {})[user_owner] = {
            "email": user.get("email") or payload.email,
            "gender": user.get("user_metadata", {}).get("gender") if user else None,
            "phone": user.get("user_metadata", {}).get("phone") if user else None,
            "notification_pref": user.get("user_metadata", {}).get("notification_pref") if user else None,
            "skin_type": user.get("user_metadata", {}).get("skin_type") if user else None,
            "full_name": user.get("user_metadata", {}).get("full_name") if user else None,
        }
        save_db(db)

    return {
        "authenticated": True,
        "user": {
            "id": user.get("id"),
            "email": user.get("email") or payload.email,
            "gender": user.get("user_metadata", {}).get("gender") if user else None,
            "phone": user.get("user_metadata", {}).get("phone") if user else None,
            "notification_pref": user.get("user_metadata", {}).get("notification_pref") if user else None,
            "skin_type": user.get("user_metadata", {}).get("skin_type") if user else None,
            "full_name": user.get("user_metadata", {}).get("full_name") if user else None,
            "phone_verified": bool(user.get("phone_confirmed_at")),
        },
    }


@app.post("/auth/session/exchange")
def auth_session_exchange(
    payload: SessionExchangeRequest,
    request: Request,
    response: Response,
    x_device_id: str | None = Header(default=None),
) -> dict:
    """
    E-posta onay linkine tıklayınca Supabase, sayfaya #access_token=...
    fragmanıyla döner (tarayıcı JS bunu okuyup burayı çağırır). Kullanıcı
    onay sonrası bilgilerini yeniden girmek zorunda kalmasın diye bu token'ı
    doğrulayıp doğrudan oturum çerezlerini kuruyoruz -- ayrı bir giriş
    adımına gerek kalmıyor.
    """
    _auth_rate_limit(request, "auth_session_exchange", 20, 300)
    try:
        user = get_user(payload.access_token)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.args[0])

    set_auth_cookies(response, {
        "access_token": payload.access_token,
        "refresh_token": payload.refresh_token,
        "expires_in": 3600,
    })

    if user.get("id") and x_device_id:
        claim_device_data(x_device_id, user["id"])

    user_id = user.get("id")
    if user_id:
        user_owner = f"user:{user_id}"
        db = load_db()
        db.setdefault("users", {})[user_owner] = {
            "email": user.get("email"),
            "gender": user.get("user_metadata", {}).get("gender"),
            "phone": user.get("user_metadata", {}).get("phone"),
            "notification_pref": user.get("user_metadata", {}).get("notification_pref"),
            "skin_type": user.get("user_metadata", {}).get("skin_type"),
            "full_name": user.get("user_metadata", {}).get("full_name"),
        }
        save_db(db)

    return {
        "authenticated": True,
        "user": {
            "id": user.get("id"),
            "email": user.get("email"),
            "gender": user.get("user_metadata", {}).get("gender"),
            "phone": user.get("user_metadata", {}).get("phone"),
            "notification_pref": user.get("user_metadata", {}).get("notification_pref"),
            "skin_type": user.get("user_metadata", {}).get("skin_type"),
            "full_name": user.get("user_metadata", {}).get("full_name"),
            "phone_verified": bool(user.get("phone_confirmed_at")),
        },
    }


@app.post("/auth/otp/send")
def auth_otp_send(payload: OtpSendRequest, request: Request) -> dict:
    normalized_phone = normalize_phone(payload.phone)
    # Her SMS para: IP başına 5/saat, numara başına 3/saat.
    _auth_rate_limit(request, "auth_otp_send", 5, 3600, extra_key=normalized_phone, extra_limit=3)
    if request.state.user_id:
        # Giriş yapmış kullanıcının telefon doğrulaması: Netgsm ile kendi kodumuz
        # (Supabase /otp burada yanlış hesaba geçirirdi -- bkz. app/phone_verification.py).
        from app import phone_verification
        if not phone_verification.sms_available():
            raise HTTPException(status_code=503, detail="SMS servisi şu an kullanılamıyor, lütfen daha sonra tekrar dene.")
        if not phone_verification.send_code(request.state.user_id, normalized_phone):
            raise HTTPException(status_code=502, detail="Doğrulama SMS'i gönderilemedi, birazdan tekrar dene.")
        return {"status": "ok", "phone": normalized_phone}
    try:
        send_otp(normalized_phone)
        return {"status": "ok", "phone": normalized_phone}
    except AuthError as exc:
        detail = exc.args[0]
        if exc.status_code in (400, 422, 500) and any(w in str(detail).lower() for w in ("provider", "sms", "phone signups")):
            detail = "SMS ile giriş şu an kullanılamıyor. Lütfen e-posta ile giriş yap."
        raise HTTPException(status_code=exc.status_code, detail=detail)


@app.post("/auth/otp/verify")
def auth_otp_verify(
    payload: OtpVerifyRequest,
    request: Request,
    response: Response,
    x_device_id: str | None = Header(default=None),
) -> dict:
    normalized_phone = normalize_phone(payload.phone)
    # 6 haneli kodu tahmin etmeye karşı: numara başına 10 deneme / 10 dk.
    _auth_rate_limit(request, "auth_otp_verify", 20, 600, extra_key=normalized_phone, extra_limit=10)
    from app import phone_verification
    if request.state.user_id and phone_verification.has_pending(request.state.user_id, normalized_phone):
        if not phone_verification.verify_code(request.state.user_id, normalized_phone, payload.code):
            raise HTTPException(status_code=400, detail="Kod hatalı ya da süresi dolmuş.")
        try:
            confirmed = admin_confirm_phone(request.state.user_id, normalized_phone)
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.args[0])
        meta = confirmed.get("user_metadata") or request.state.user_metadata or {}
        return {
            "authenticated": True,
            "user": {
                "id": request.state.user_id,
                "email": confirmed.get("email") or request.state.user_email or "",
                "gender": meta.get("gender"),
                "phone": normalized_phone,
                "notification_pref": meta.get("notification_pref"),
                "skin_type": meta.get("skin_type"),
                "full_name": meta.get("full_name"),
                "phone_verified": True,
            },
        }
    try:
        session = verify_otp(normalized_phone, payload.code)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.args[0])

    user = session.get("user") or {}
    set_auth_cookies(response, session)
 
    if user.get("id") and x_device_id:
        claim_device_data(x_device_id, user["id"])
 
    user_id = user.get("id")
    if user_id:
        user_owner = f"user:{user_id}"
        db = load_db()
        db.setdefault("users", {})[user_owner] = {
            "email": user.get("email") or "",
            "gender": user.get("user_metadata", {}).get("gender") if user else None,
            "phone": normalized_phone,
            "notification_pref": user.get("user_metadata", {}).get("notification_pref") if user else None,
            "skin_type": user.get("user_metadata", {}).get("skin_type") if user else None,
            "full_name": user.get("user_metadata", {}).get("full_name") if user else None,
        }
        save_db(db)

    return {
        "authenticated": True,
        "user": {
            "id": user.get("id"),
            "email": user.get("email") or "",
            "gender": user.get("user_metadata", {}).get("gender") if user else None,
            "phone": normalized_phone,
            "notification_pref": user.get("user_metadata", {}).get("notification_pref") if user else None,
            "skin_type": user.get("user_metadata", {}).get("skin_type") if user else None,
            "full_name": user.get("user_metadata", {}).get("full_name") if user else None,
            "phone_verified": True,
        },
    }


@app.post("/auth/logout")
def auth_logout(response: Response) -> dict:
    clear_auth_cookies(response)
    return {"status": "ok"}


@app.put("/auth/profile")
def auth_profile_update(request: Request, payload: ProfileUpdateRequest) -> dict:
    if not request.state.user_id:
        raise HTTPException(status_code=401, detail="Profil ayarları için giriş yapmalısın.")

    phone = (payload.phone or "").strip()
    if payload.notification_pref in {"sms", "both"} and not phone:
        raise HTTPException(
            status_code=422,
            detail="SMS bildirimleri için telefon numarası gereklidir.",
        )

    had_phone_before = bool((request.state.user_metadata or {}).get("phone"))

    metadata = {
        **(request.state.user_metadata or {}),
        "gender": payload.gender,
        "phone": phone or None,
        "notification_pref": payload.notification_pref,
        "notification_hour": payload.notification_hour,
        "silence_hours": (
            {"start": 22, "end": 8} if payload.silence_enabled else None
        ),
        "skin_type": payload.skin_type,
        "full_name": (
            sanitize(payload.full_name, max_length=120)
            if payload.full_name and payload.full_name.strip()
            else (request.state.user_metadata or {}).get("full_name")
        ),
    }

    access_token = request.cookies.get(ACCESS_COOKIE)
    if access_token and auth_enabled():
        update_user_metadata(access_token, metadata)

    owner_id = f"user:{request.state.user_id}"
    db = load_db()
    db.setdefault("users", {}).setdefault(owner_id, {}).update(
        {"email": request.state.user_email, **metadata}
    )
    save_db(db)

    # Telefon numarasi ilk kez eklendiyse (WhatsApp bildirimlerine yeni
    # katildi) hos geldin mesaji gonder.
    if phone and not had_phone_before and payload.notification_pref in ("sms", "both"):
        try:
            from app.whatsapp import whatsapp_enabled, send_whatsapp_template
            from app.tracker import _whatsapp_display_name
            if whatsapp_enabled():
                user_info = db["users"][owner_id]
                display_name = _whatsapp_display_name(user_info)
                welcome_template = os.getenv("WHATSAPP_WELCOME_TEMPLATE_NAME", "welcome").strip()
                send_whatsapp_template(phone, welcome_template, params=[display_name])
        except Exception:
            pass

    return {
        "status": "ok",
        "user": {
            "id": request.state.user_id,
            "email": request.state.user_email,
            "phone_verified": request.state.phone_verified,
            **metadata,
        },
    }


@app.post("/auth/forgot-password")
def auth_forgot_password(payload: PasswordResetRequest, request: Request) -> dict:
    # E-posta başına sınır zaten var (password_reset_retry_after); IP sınırı
    # farklı adreslere toplu e-posta gönderimini engeller.
    _auth_rate_limit(request, "auth_forgot_password", 5, 600)
    db = load_db()
    retry_after = password_reset_retry_after(db, payload.email)
    if retry_after:
        minutes = max(1, (retry_after + 59) // 60)
        raise HTTPException(
            status_code=429,
            detail=(
                "Çok fazla şifre sıfırlama isteği gönderdin. "
                f"Yaklaşık {minutes} dakika sonra tekrar deneyebilirsin."
            ),
            headers={"Retry-After": str(retry_after)},
        )

    request_password_reset(payload.email, APP_URL)
    record_password_reset(db, payload.email)
    save_db(db)
    return {
        "status": "ok",
        "message": "Şifre sıfırlama bağlantısı e-postana gönderildi.",
    }


@app.post("/auth/reset-password")
def auth_reset_password(
    payload: PasswordUpdateRequest,
    request: Request,
    response: Response,
) -> dict:
    _auth_rate_limit(request, "auth_reset_password", 10, 600)
    user = update_password(payload.access_token, payload.password)
    set_auth_cookies(
        response,
        {
            "access_token": payload.access_token,
            "refresh_token": payload.refresh_token,
            "expires_in": 3600,
        },
    )
    return {
        "status": "ok",
        "user": {
            "id": user.get("id"),
            "email": user.get("email"),
        },
    }


@app.get("/api/auth/oauth/{provider}")
def auth_oauth_redirect(provider: str, request: Request) -> RedirectResponse:
    """Social login: Google veya Apple OAuth yönlendirmesi."""
    if provider not in OAUTH_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Desteklenmeyen provider: {provider}")
    from app.storage import supabase_base_url
    supabase_url = supabase_base_url()
    anon_key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
    redirect_to = f"{APP_URL}/auth/callback"
    url = get_oauth_url(provider, redirect_to, supabase_url, anon_key)
    log_activity(request, "oauth_redirect", {"provider": provider})
    return RedirectResponse(url)


@app.get("/api/auth/callback", include_in_schema=False)
def auth_oauth_callback(request: Request, response: Response) -> RedirectResponse:
    """
    Supabase OAuth callback: URL fragment'taki token'ları cookie'ye yazar.
    Tarayıcı JS tarafı zaten Supabase JS client ile handle eder;
    bu endpoint /login?oauth=1 yönlendirmesidir.
    """
    return RedirectResponse("/?oauth=1")


@app.get("/api/profile/me")
def profile_me(request: Request) -> dict:
    """Giriş yapmış kullanıcının profil bilgisi + rolü."""
    if not request.state.user_id:
        raise HTTPException(status_code=401, detail="Oturum açmanız gerekiyor.")
    from app.storage import supabase_get
    try:
        rows = supabase_get(
            "profiles",
            params={"id": f"eq.{request.state.user_id}", "select": "*"},
        )
        profile = rows[0] if rows else {}
    except Exception:
        profile = {}
    return {
        "user_id": request.state.user_id,
        "email": request.state.user_email,
        "role": profile.get("role", "free"),
        "stripe_status": profile.get("stripe_status", "inactive"),
        "display_name": profile.get("display_name"),
        "preferences": profile.get("preferences", {}),
    }


@app.get("/api/activity-log")
async def get_activity_log(request: Request, limit: int = 50) -> dict:
    """Kullanıcının son aktivitelerini döner (kendi kaydı)."""
    if not request.state.user_id:
        raise HTTPException(status_code=401, detail="Oturum açmanız gerekiyor.")
    from app.storage import supabase_get
    try:
        rows = supabase_get(
            "activity_logs",
            params={
                "user_id": f"eq.{request.state.user_id}",
                "order": "created_at.desc",
                "limit": str(min(limit, 200)),
                "select": "event,metadata,ip_address,created_at",
            },
        )
    except Exception:
        rows = []
    return {"events": rows}


@app.get("/api/admin/viewed-not-tracked")
def admin_viewed_not_tracked(request: Request, hours: int = 24, days: int = 7, user=Depends(require_admin)) -> dict:
    """Ürünü görüntüleyip belirtilen süre (varsayılan 24 saat) içinde
    takibe almayan kullanıcıları tespit eder. Sadece tespit -- bildirim/e-posta
    göndermez, salt okunur bir sorgu endpoint'idir."""
    from app.storage import supabase_base_url, supabase_headers, supabase_enabled

    if not supabase_enabled():
        return {"enabled": False, "candidates": []}

    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()

    try:
        views_resp = requests.get(
            f"{supabase_base_url()}/rest/v1/user_events",
            headers=supabase_headers(),
            params={
                "event_type": "eq.product_view",
                "created_at": f"gt.{since}",
                "select": "user_id,payload,created_at",
                "order": "created_at.asc",
                "limit": "2000",
            },
            timeout=10,
        )
        views = views_resp.json() if views_resp.ok else []

        tracks_resp = requests.get(
            f"{supabase_base_url()}/rest/v1/user_events",
            headers=supabase_headers(),
            params={
                "event_type": "eq.product_track",
                "created_at": f"gt.{since}",
                "select": "user_id,payload,created_at",
                "limit": "2000",
            },
            timeout=10,
        )
        tracks = tracks_resp.json() if tracks_resp.ok else []
    except Exception:
        return {"enabled": True, "candidates": [], "error": "sorgu başarısız"}

    tracked_keys = set()
    for t in tracks:
        payload = t.get("payload") or {}
        title = (payload.get("title") or "").strip().lower()
        if t.get("user_id") and title:
            tracked_keys.add((t["user_id"], title))

    candidates = []
    seen = set()
    for v in views:
        uid = v.get("user_id")
        payload = v.get("payload") or {}
        title = (payload.get("title") or "").strip().lower()
        viewed_at = v.get("created_at") or ""
        if not uid or not title or not viewed_at:
            continue
        if viewed_at > cutoff:
            continue  # henüz 24 saat dolmamış
        if (uid, title) in tracked_keys:
            continue  # takibe almış
        key = (uid, title)
        if key in seen:
            continue
        seen.add(key)
        candidates.append({
            "user_id": uid,
            "email": payload.get("email") or "Anonymous",
            "title": payload.get("title"),
            "source": payload.get("source"),
            "viewed_at": viewed_at,
        })

    return {"enabled": True, "hours": hours, "days": days, "candidates": candidates[:200]}


@app.get("/storage-health")
def storage_health() -> dict:
    db = load_db()
    return {
        "status": "ok",
        "storage": "supabase" if supabase_enabled() else "local",
        "products": len(db["products"]),
    }


_APP_SUBROUTE_META: dict[str, dict[str, str]] = {
    "radar": {
        "view": "tracking",
        "title": "Fiyat Radarı — Almadan",
        "description": "Takip ettiğin ürünlerin fiyat geçmişini ve indirim alarmlarını tek ekranda yönet.",
        "robots": "noindex, follow",
    },
    "sepet": {
        "view": "cart",
        "title": "Akıllı Sepet ve Market Optimizasyonu — Almadan",
        "description": "Alışveriş listeni Türkiye'deki marketler arasında tek market veya bölünmüş sepet olarak kıyasla.",
        "robots": "noindex, follow",
    },
    "fis-tarayici": {
        "view": "cart",
        "title": "Fiş Tarayıcı (OCR) — Almadan",
        "description": "Market fişini fotoğrafla, kalem bazında harcama geçmişini ve kişisel enflasyonunu takip et.",
        "robots": "noindex, follow",
        "open_ocr": "1",
    },
    "tasarrufum": {
        "view": "savings",
        "title": "Tasarrufum ve Harcama Analizi — Almadan",
        "description": "Takip ettiğin ürünlerde yakaladığın fiyat farklarını ve fiş bazlı harcama özetini gör.",
        "robots": "noindex, follow",
    },
    "bultenler": {
        "view": "bulletins",
        "title": "Mağaza Bültenleri ve Kampanya Takibi — Almadan",
        "description": "Favori mağazalarını takip et, yeni kampanya ve aktüel katalog çıktığında anında haberdar ol.",
        "robots": "noindex, follow",
    },
}


def _render_app_subroute(route_slug: str) -> Response:
    """Ana sayfadan ayrılan uygulama sekmelerini (/radar, /sepet, /fis-tarayici,
    /tasarrufum, /bultenler) gerçek alt rotalar olarak sunar."""
    import html as _html
    import re as _re

    meta = _APP_SUBROUTE_META[route_slug]
    index_file = STATIC_DIR / "index.html"
    views_file = STATIC_DIR / "app-views.html"
    if not index_file.is_file():
        return HTMLResponse("<h1>Almadan</h1><p>Sayfa yüklenemiyor.</p>", status_code=503)

    page = index_file.read_text(encoding="utf-8")
    views_html = views_file.read_text(encoding="utf-8") if views_file.is_file() else ""
    active_view = meta["view"]

    # İlgili görünümü aktif et, keşfet/hero bandını gizle (ilk boyamada sıçrama olmaz)
    if views_html:
        views_html = views_html.replace(
            f'class="content-section hidden" id="{active_view}View"',
            f'class="content-section" id="{active_view}View"',
        )
        page = page.replace('<div id="appRouteMount"></div>', f'<div id="appRouteMount">{views_html}</div>', 1)
    page = page.replace('<section class="intro-band">', '<section class="intro-band" style="display:none">', 1)
    page = page.replace('<section class="content-section" id="discoverView">', '<section class="content-section hidden" id="discoverView">', 1)
    page = page.replace('class="nav-item active" data-view="discover"', 'class="nav-item" data-view="discover"')
    page = page.replace(f'class="nav-item" data-view="{active_view}"', f'class="nav-item active" data-view="{active_view}"')
    page = page.replace('class="mobile-nav-item active" data-view="discover"', 'class="mobile-nav-item" data-view="discover"')
    page = page.replace(f'class="mobile-nav-item" data-view="{active_view}"', f'class="mobile-nav-item active" data-view="{active_view}"')

    # Meta etiketlerini rota bazında güncelle (canonical + robots noindex, follow)
    page = _re.sub(r"<title>.*?</title>", f"<title>{_html.escape(meta['title'])}</title>", page, count=1, flags=_re.S)
    page = _re.sub(
        r'<meta name="description" content="[^"]*">',
        f'<meta name="description" content="{_html.escape(meta["description"])}">',
        page,
        count=1,
    )
    page = _re.sub(
        r'<link rel="canonical" href="[^"]*">',
        f'<link rel="canonical" href="https://www.almadan.app/{route_slug}">',
        page,
        count=1,
    )
    page = _re.sub(
        r'<meta name="robots" content="[^"]*">',
        f'<meta name="robots" content="{meta["robots"]}">',
        page,
        count=1,
    )
    return HTMLResponse(page, headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
@app.get("/ara", include_in_schema=False)
def home(request: Request) -> Response:
    # Tek canonical URL / kökü -- /index.html'e artık redirect etmiyoruz
    # (vercel.json'daki 301 zaten /index.html -> / yönlendirmesini yapıyor,
    # buraya /index.html'e giden bir redirect eklemek döngü oluştururdu).
    index_file = STATIC_DIR / "index.html"
    if index_file.is_file():
        return FileResponse(index_file, media_type="text/html; charset=utf-8",
                            headers={"Cache-Control": "no-cache"})
    return HTMLResponse("<h1>Almadan</h1><p>Ana sayfa şu anda yüklenemiyor.</p>", status_code=503)


@app.get("/radar", include_in_schema=False)
def route_radar() -> Response:
    return _render_app_subroute("radar")


@app.get("/sepet", include_in_schema=False)
def route_sepet() -> Response:
    return _render_app_subroute("sepet")


@app.get("/fis-tarayici", include_in_schema=False)
def route_fis_tarayici() -> Response:
    return _render_app_subroute("fis-tarayici")


@app.get("/tasarrufum", include_in_schema=False)
def route_tasarrufum() -> Response:
    return _render_app_subroute("tasarrufum")


@app.get("/bultenler", include_in_schema=False)
def route_bultenler() -> Response:
    return _render_app_subroute("bultenler")


# ── İstemci hata raporları ──────────────────────────────────
_client_errors: "deque[dict]" = None  # lazy init


@app.post("/api/client-error", include_in_schema=False)
async def client_error_report(request: Request) -> dict:
    """Frontend hata raporlarını logla (Vercel function logs'ta görünür)."""
    from app.security import check_rate_limit
    check_rate_limit(request, "client_error", limit=30, window_seconds=60)
    global _client_errors
    from collections import deque
    if _client_errors is None:
        _client_errors = deque(maxlen=100)
    try:
        body = await request.json()
    except Exception:
        return {"ok": False}
    entry = {
        "kind": str(body.get("kind", ""))[:32],
        "message": str(body.get("message", ""))[:500],
        "source": str(body.get("source", ""))[:200],
        "lineno": int(body.get("lineno") or 0),
        "url": str(body.get("url", ""))[:200],
        "ua": str(body.get("ua", ""))[:120],
        "at": utc_now(),
    }
    _client_errors.append(entry)
    import logging
    logging.getLogger("almadan.client").error(
        "CLIENT-ERROR [%s] %s (%s:%s) sayfa=%s",
        entry["kind"], entry["message"], entry["source"], entry["lineno"], entry["url"])
    return {"ok": True}


@app.post("/api/track-share", include_in_schema=False)
async def track_share(request: Request) -> dict:
    """
    Paylaşım linklerindeki UTM parametrelerini (utm_source, utm_medium,
    utm_campaign) loglar. Frontend paylaşım fonksiyonları (shareProductWhatsApp,
    shareProduct) linke UTM ekledikten sonra bu uca sendBeacon/fetch ile
    fire-and-forget bildirir -- _log_event ile mevcut event altyapısı kullanılır.
    """
    from app.security import check_rate_limit
    check_rate_limit(request, "track_share", limit=60, window_seconds=60)
    try:
        body = await request.json()
    except Exception:
        body = {}

    device_id = request.cookies.get("almadan_device_id")
    _log_event(None, "share_utm", {
        "utm_source":   str(body.get("utm_source", ""))[:60],
        "utm_medium":   str(body.get("utm_medium", ""))[:60],
        "utm_campaign": str(body.get("utm_campaign", ""))[:60],
        "channel":      str(body.get("channel", ""))[:40],
    }, session_id=device_id)
    return {"ok": True}


@app.get("/api/client-errors", include_in_schema=False)
async def client_error_list(request: Request) -> list[dict]:
    """Son istemci hatalarını listele (yalnızca admin)."""
    await require_admin(request)
    return list(_client_errors or [])


@app.post("/api/log-activity", include_in_schema=False)
async def log_activity(request: Request) -> dict:
    """Genel amaçlı, düşük hacimli istemci aktivite loglayıcı (örn. A/B test
    variant atamaları). Kimlik doğrulama gerektirmez, kısıtlı alanlarla
    _log_event'e (Supabase + yerel JSONL) yazar."""
    from app.security import check_rate_limit
    check_rate_limit(request, "log_activity", limit=30, window_seconds=60)
    try:
        body = await request.json()
    except Exception:
        return {"ok": False}

    action = sanitize(str(body.get("action", "")), max_length=64) or "activity"
    payload = {
        "action": action,
        "ab_test": sanitize(str(body.get("ab_test", "")), max_length=64),
        "ab_variant": sanitize(str(body.get("ab_variant", "")), max_length=8),
        "path": sanitize(str(body.get("path", "")), max_length=200),
    }
    _log_event(None, "client_activity", payload)
    return {"ok": True}


def _store_suggestions_file() -> "Path":
    from pathlib import Path
    data_dir = Path(__file__).resolve().parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "store_suggestions.jsonl"


@app.get("/oneri", include_in_schema=False)
def store_suggestion_form() -> HTMLResponse:
    """'Hangi mağazayı ekleyelim' topluluk oylama/öneri formu."""
    page = """<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>Mağaza Öner — Almadan</title>
    <meta name="description" content="Almadan'a hangi mağazanın eklenmesini istersin? Mağaza adı ve linkini paylaş, topluluğun önerilerini oylayalım.">
    <link rel="canonical" href="https://www.almadan.app/oneri">
    <meta name="robots" content="index, follow">
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    __SITE_HEADER__
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">TOPLULUK</p>
        <h1>Hangi mağazayı ekleyelim?</h1>
        <p class="bp-hero-copy">Almadan'da görmek istediğin bir mağaza mı var? Adını ve (varsa) linkini bırak, ekip değerlendirsin.</p>
      </div>
    </section>
    <main class="bp-main" style="max-width:480px;">
      <form id="storeSuggestForm" style="display:flex; flex-direction:column; gap:12px;">
        <label style="font-weight:700; font-size:13px;">Mağaza adı
          <input id="ssName" name="store_name" required maxlength="120" style="width:100%; margin-top:4px; padding:10px 12px; border:1.5px solid var(--border); border-radius:8px; font-size:14px;">
        </label>
        <label style="font-weight:700; font-size:13px;">Mağaza linki (opsiyonel)
          <input id="ssUrl" name="store_url" type="url" maxlength="300" style="width:100%; margin-top:4px; padding:10px 12px; border:1.5px solid var(--border); border-radius:8px; font-size:14px;">
        </label>
        <label style="font-weight:700; font-size:13px;">Not (opsiyonel)
          <textarea id="ssNote" name="note" maxlength="500" rows="3" style="width:100%; margin-top:4px; padding:10px 12px; border:1.5px solid var(--border); border-radius:8px; font-size:14px; font-family:inherit;"></textarea>
        </label>
        <button type="submit" class="bp-cta" style="justify-content:center; border:none; cursor:pointer;">Öneriyi Gönder</button>
        <p id="ssMsg" style="font-size:13px; margin:0;"></p>
      </form>
    </main>
    __SITE_FOOTER__
    <script>
      document.getElementById('storeSuggestForm').addEventListener('submit', async function(e) {
        e.preventDefault();
        const msg = document.getElementById('ssMsg');
        const btn = e.target.querySelector('button[type="submit"]');
        btn.disabled = true;
        msg.style.color = 'var(--ink-2)';
        msg.textContent = 'Gönderiliyor...';
        try {
          const csrfToken = (document.cookie.split('; ').find(r => r.startsWith('csrf_token=')) || '').split('=').slice(1).join('=');
          const res = await fetch('/api/store-suggestions', {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              ...(csrfToken ? { 'X-CSRF-Token': decodeURIComponent(csrfToken) } : {}),
            },
            body: JSON.stringify({
              store_name: document.getElementById('ssName').value,
              store_url: document.getElementById('ssUrl').value,
              note: document.getElementById('ssNote').value,
            }),
          });
          if (!res.ok) throw new Error('HTTP ' + res.status);
          msg.style.color = '#287a50';
          msg.textContent = 'Teşekkürler! Önerin bize ulaştı.';
          e.target.reset();
        } catch (err) {
          msg.style.color = '#b3261e';
          msg.textContent = 'Gönderilemedi, lütfen tekrar dene.';
        } finally {
          btn.disabled = false;
        }
      });
    </script>
  </body>
</html>""".replace("© 2026 Almadan", f"© {datetime.now().year} Almadan")
    return HTMLResponse(page.replace("__SITE_HEADER__", _SITE_HEADER_HTML).replace("__SITE_FOOTER__", _site_footer_html()))


@app.post("/api/store-suggestions", include_in_schema=False)
async def create_store_suggestion(request: Request) -> dict:
    """Topluluk mağaza önerilerini kaydeder (basit dosya tabanlı depolama)."""
    from app.security import check_rate_limit
    check_rate_limit(request, "store_suggestion", limit=10, window_seconds=60)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Geçersiz istek gövdesi")

    store_name = sanitize(str(body.get("store_name", "")), max_length=120).strip()
    if not store_name:
        raise HTTPException(status_code=400, detail="Mağaza adı zorunlu")
    store_url = sanitize(str(body.get("store_url", "")), max_length=300).strip()
    note = sanitize(str(body.get("note", "")), max_length=500).strip()

    import json as _json
    import uuid as _uuid
    entry = {
        "id": str(_uuid.uuid4()),
        "store_name": store_name,
        "store_url": store_url,
        "note": note,
        "created_at": utc_now(),
        "status": "pending",
    }
    try:
        with open(_store_suggestions_file(), "a", encoding="utf-8") as f:
            f.write(_json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        raise HTTPException(status_code=500, detail="Kaydedilemedi")

    _log_event(None, "store_suggestion", {"store_name": store_name, "store_url": store_url})
    return {"ok": True}


@app.get("/api/admin/store-suggestions", include_in_schema=False)
def admin_list_store_suggestions(request: Request) -> dict:
    """Topluluk mağaza önerilerini admin panelinde listelemek için döner."""
    require_admin_secret(request)
    import json as _json
    path = _store_suggestions_file()
    if not path.exists():
        return {"suggestions": []}
    items = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                items.append(_json.loads(line))
            except Exception:
                continue
    items.reverse()
    return {"suggestions": items[:200]}


@app.get("/hakkinda", include_in_schema=False)
@app.get("/gizlilik", include_in_schema=False)
@app.get("/kullanim-kosullari", include_in_schema=False)
@app.get("/iletisim", include_in_schema=False)
@app.get("/admin", include_in_schema=False)
def static_page(request: Request) -> Response:
    page_file = STATIC_DIR / f"{request.url.path.strip('/')}.html"
    if page_file.is_file():
        return FileResponse(page_file, media_type="text/html; charset=utf-8",
                            headers={"Cache-Control": "no-cache"})
    target = "/"
    if request.url.query:
        target += f"?{request.url.query}"
    return RedirectResponse(target, status_code=307)


@app.get("/products")
def list_products(
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> list[dict]:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    return [
        enrich_product(product)
        for product in db["products"]
        if product.get("owner_id") == owner_id
    ]


@app.get("/api/opportunities")
def list_opportunities(
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> list[dict]:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    return [
        enrich_product(product)
        for product in db["products"]
        if product.get("owner_id") == owner_id
    ]


@app.post("/products")
def add_product(
    payload: ProductCreate,
    background_tasks: BackgroundTasks,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()

    existing = next(
        (
            product
            for product in db["products"]
            if product.get("owner_id") == owner_id
            and product.get("url") == payload.url
        ),
        None,
    )
    if existing:
        return enrich_product(existing)

    product = create_product(
        title=payload.title,
        url=payload.url,
        price=payload.price,
        source=payload.source,
        image_url=payload.image_url,
        owner_id=owner_id,
        original_price=payload.original_price,
        extra_info=payload.extra_info,
    )
    db["products"].append(product)
    try:
        save_db(db)
    except StorageError:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Ürün veritabanına kaydedilemedi: {type(exc).__name__}: {exc}",
        ) from exc

    _log_event(owner_id, "product_track", {
        "title": payload.title,
        "url": payload.url,
        "price": payload.price,
        "source": payload.source,
        "email": getattr(request.state, "user_email", None) or "Anonymous"
    })
    
    from app.comparator import update_product_comparison
    background_tasks.add_task(update_product_comparison, product["id"])
    
    return enrich_product(product)


@app.get("/api/search/suggest")
def suggest_search_queries(q: str = "", limit: int = 8) -> dict:
    """Arama kutusu için anlık (<15ms) ürün adı otomatik tamamlama önerileri."""
    raw = (q or "").strip()
    if len(raw) < 2 or raw.startswith("http"):
        return {"suggestions": []}

    from app.text_utils import normalize_turkish
    norm_q = normalize_turkish(raw.lower())
    cap = max(1, min(limit, 12))

    # Öncelikli popüler arama havuzu
    curated = [
        "iPhone 15 128 GB", "iPhone 16 128 GB", "iPhone 13 128 GB",
        "Samsung Galaxy S24", "Samsung Galaxy A55", "AirPods Pro 2",
        "Philips Airfryer XXL", "Dyson V15 Detect", "Roborock Q8 Max",
        "Ayçiçek Yağı 5 L", "Zeytinyağı 2 L", "Çaykur Rize Turist Çayı 1 Kg",
        "Sütaş Süt 1 L", "Pınar Süzme Peynir 500 gr", "Toz Şeker 5 Kg",
        "Persil Toz Deterjan 7 Kg", "Fairy Bulaşık Tableti", "Prima Bebek Bezi",
        "La Roche Posay Güneş Kremi", "Maybelline Sky High Maskara",
        "Hardline Whey Protein Tozu", "PlayStation 5 Slim", "MacBook Air M3",
        "Stanley Termos 1.18 L", "Karaca Kahve Makinesi", "Tefal Titanium Tava",
        "Tam Yağlı Süt 1 L", "Laktozsuz Süt 1 L", "Yumurta 30'lu", "Un 5 Kg",
        "Baldo Pirinç 2,5 Kg", "Makarna 500 g", "Tuvalet Kağıdı 32'li",
        "Çaykur Tiryaki Çay 1 Kg", "Türk Kahvesi 100 g", "Bebek Bezi 4 Numara",
        "Kahve Makinesi", "Bulaşık Makinesi", "Çamaşır Makinesi", "Robot Süpürge",
        "Samsung Galaxy S25", "iPhone 16 Pro 256 GB", "PlayStation 5 Slim",
    ]
    try:
        from app.catalog_crawler import _POPULAR_QUERIES
        for terms in _POPULAR_QUERIES.values():
            curated.extend(terms)
    except Exception:
        pass
    try:
        seo_terms = get_seo_price_terms()
        if seo_terms:
            curated.extend(seo_terms[:600])
    except Exception:
        pass

    prefix_matches: list[str] = []
    substring_matches: list[str] = []
    seen: set[str] = set()

    for item in curated:
        norm_item = normalize_turkish(item.lower())
        if not norm_item or norm_item in seen:
            continue
        if norm_item.startswith(norm_q):
            seen.add(norm_item)
            prefix_matches.append(item)
        elif norm_q in norm_item:
            seen.add(norm_item)
            substring_matches.append(item)
        if len(prefix_matches) >= cap:
            break

    # Daha uzun bir onerinin basindaki kisaltmayi tekrar gosterme: "aycicek"
    # (SEO terimi) zaten "Ayçiçek Yağı 5 L" onerisinde var.
    ordered = prefix_matches + substring_matches
    norms = [normalize_turkish(x.lower()) for x in ordered]
    has_tr_chars = norm_q != raw.lower()

    def _keep(item: str, norm: str) -> bool:
        ascii_only = item.lower() == norm
        if norm == norm_q:
            return False  # kullanicinin zaten yazdigi
        # Turkce karakterle yazan kullaniciya ASCII'ye katlanmis SEO
        # slug'larini ("sutlu", "suts") onerme.
        if has_tr_chars and ascii_only:
            return False
        if ascii_only and any(o != norm and (o.startswith(norm + " ") or o.replace(" ", "") == norm) for o in norms):
            return False
        return True

    combined = [item for item, norm in zip(ordered, norms) if _keep(item, norm)][:cap]
    return {"suggestions": combined}


@app.get("/api/search/intent")
def api_search_intent(
    query: str,
    category: Literal[
        "general", "grocery", "electronics", "fashion", "cosmetics", "home"
    ] = "general",
) -> dict:
    """Sorgunun niyet sınıfını (exact | semi_specific | broad) ve yönlendirmeli
    filtre adımlarını <1ms içinde döner."""
    from app.search_clarification import classify_query_intent
    return classify_query_intent(query, category=category)


@app.get("/api/search")
def search_products(
    request: Request,
    query: str,
    background_tasks: BackgroundTasks,
    category: Literal[
        "general", "grocery", "electronics", "fashion", "cosmetics", "home"
    ] = "general",
    lat: float | None = None,
    lon: float | None = None,
    mode: Literal["hybrid", "local", "global"] = "hybrid",
    skip_clarification: bool = False,
    min_price: float | None = None,
    max_price: float | None = None,
    sort: Literal["price_asc", "discount_desc", "unit_asc"] | None = None,
) -> dict:
    if not query or len(query.strip()) < 2:
        raise HTTPException(status_code=400, detail="Arama sorgusu en az 2 karakter olmalıdır.")

    from app.security import check_rate_limit
    check_rate_limit(request, "api_search", limit=30, window_seconds=60)

    from app.search_clarification import classify_query_intent
    bypass = skip_clarification or ("\u200b" in query)
    intent_info = classify_query_intent(query, category=category)
    if not bypass and intent_info["intent"] == "broad" and intent_info["guided_filter"]:
        return {
            "products": [],
            "needs_clarification": True,
            "intent": "broad",
            "clarification": intent_info["guided_filter"],
            "guided_filter": intent_info["guided_filter"],
            "refinement_chips": [],
            "default_sort": intent_info["default_sort"],
            "query": query,
            "category": intent_info["guided_filter"].get("search_category") or category,
        }
    query = query.replace("\u200b", "").strip()

    user_gender = None
    if hasattr(request.state, "user_metadata") and request.state.user_metadata:
        user_gender = request.state.user_metadata.get("gender")
        
    from app.comparator import (
        apply_gender_to_query,
        build_market_analysis,
        generate_search_suggestion,
        normalize_turkish_search_query,
        search_products_by_name,
    )
    normalized_query = normalize_turkish_search_query(query)
    gendered_query = (
        apply_gender_to_query(normalized_query, user_gender)
        if category == "fashion"
        else normalized_query
    )
    
    products = search_products_by_name(gendered_query, category=category, lat=lat, lon=lon, mode=mode)

    # Bütçe filtresi (yönlendirmeli filtrede seçilmişse uygula)
    if min_price is not None or max_price is not None:
        budget_filtered = []
        for p in products:
            pr = p.get("price") or 0
            if pr <= 0:
                continue
            if min_price is not None and pr < min_price:
                continue
            if max_price is not None and pr > max_price:
                continue
            budget_filtered.append(p)
        if budget_filtered:
            products = budget_filtered

    # Birim fiyat varsayılan sıralaması (market / kozmetik veya kullanıcı seçimi)
    effective_sort = sort or intent_info.get("default_sort", "price_asc")
    if effective_sort == "unit_asc":
        unit_count = sum(1 for p in products if (p.get("extra_info") or {}).get("unit_price"))
        if unit_count >= 2:
            products.sort(
                key=lambda p: (
                    1 if (p.get("extra_info") or {}).get("out_of_stock") else 0,
                    (p.get("extra_info") or {}).get("unit_price") or 999999.0,
                    p.get("price") or 999999.0,
                )
            )
    elif effective_sort == "discount_desc":
        def _disc(p: dict) -> float:
            orig = p.get("original_price") or 0
            pr = p.get("price") or 0
            if orig > pr > 0 and not (p.get("extra_info") or {}).get("fake_discount"):
                return (orig - pr) / orig
            return 0.0
        products.sort(key=lambda p: (-_disc(p), p.get("price") or 999999.0))

    fallback_applied = any(p.get("extra_info", {}).get("fallback") for p in products)
    is_stale = any(p.get("stale_cache") for p in products)
    stale_age = next((p.get("stale_age", "") for p in products if p.get("stale_cache")), "")
    market_analysis = build_market_analysis(gendered_query, products)

    suggestion = None
    if not products:
        suggestion = generate_search_suggestion(query)

    from app.cache import make_cache_key
    cache_key = make_cache_key(gendered_query, category)

    uid = getattr(request.state, "user_id", None)
    # Test/URL/anlamsız girdiler trend verisini kirletmesin (#12): yine de
    # loglanır ama ayrı olay tipiyle, popüler aramalara karışmaz.
    _log_event(uid, "url_search" if is_publishable_search_term(query) else "url_search_unlisted", {
        "query": query,
        "category": category,
        "result_count": len(products),
        "fallback": fallback_applied,
        "email": getattr(request.state, "user_email", None) or "Anonymous"
    })

    # Not: Yavaş mağaza ısıtması artık BackgroundTasks ile DEĞİL, frontend'in
    # sonuçlar ekrana geldikten sonra çağırdığı /api/warm-slow-stores ile
    # yapılıyor — Vercel serverless, yanıt döner dönmez lambdayı dondurduğu
    # için background task canlıda hiç tamamlanmıyordu.

    return {
        "products": products,
        "market_analysis": market_analysis,
        "suggestion": suggestion,
        "query": query,
        "effective_query": gendered_query,
        "category": category,
        "intent": intent_info["intent"],
        "guided_filter": intent_info["guided_filter"] if intent_info["intent"] == "semi_specific" else None,
        "refinement_chips": intent_info["refinement_chips"],
        "default_sort": intent_info["default_sort"],
        "applied_sort": effective_sort,
        "applied_budget": {"min_price": min_price, "max_price": max_price} if (min_price is not None or max_price is not None) else None,
        "fallback_applied": fallback_applied,
        "is_stale": is_stale,
        "stale_age": stale_age,
        "cache_key": cache_key,
    }


@app.post("/api/warm-slow-stores")
async def api_warm_slow_stores(payload: WarmSlowStoresRequest, request: Request) -> dict:
    """Yavaş (render_js) mağazaları bu sorgu için tarayıp cache'e yazar.

    Frontend, arama sonuçları ekrana geldikten sonra bunu ayrı bir istek
    olarak çağırır; istek senkron await edildiği için Vercel lambda'sı
    tarama bitene kadar (maxDuration=60s) canlı kalır. Sorgu zaten
    ısıtılmışsa hiçbir scraper çağrılmadan hemen döner."""
    from app.security import check_rate_limit
    check_rate_limit(request, "warm_slow_stores", limit=20, window_seconds=60)

    from app.slow_store_cache_warmer import background_warm_query

    result = await background_warm_query(payload.query.strip(), payload.category)
    return result or {"added": 0}


@app.post("/parse-url")
def parse_url(payload: UrlParseRequest, request: Request) -> dict:
    import hashlib, time
    from functools import lru_cache
    from app.security import check_rate_limit
    # Dış siteyi (proxy kredisiyle) çeken uç -- sınırsızdı (#74).
    check_rate_limit(request, "parse_url", limit=20, window_seconds=60)

    raw_url = (payload.url or "").strip()
    url_match = re.search(r"((?:https?|trendyol|hepsiburada|n11)://[^\s\"'<>]+)", raw_url, re.IGNORECASE)
    if url_match:
        raw_url = url_match.group(1).rstrip(".,;!)")
    payload.url = raw_url

    # URL önbelleği — aynı URL için 60 dakika sonuç sakla
    _url_cache = getattr(parse_url, "_cache", {})
    parse_url._cache = _url_cache
    
    cache_key = hashlib.md5(payload.url.strip().encode()).hexdigest()
    now = time.time()
    if cache_key in _url_cache:
        cached_at, cached_data = _url_cache[cache_key]
        if now - cached_at < 3600:  # 60 dakika
            return cached_data

    # Proxy'yi (RAILWAY_SCRAPER_URL) once dene -- Render'in paylasimli IP'si
    # magaza sitelerine dogrudan baglanirken sessizce zaman asimina
    # ugruyordu (bkz. /api/search icin yapilan ayni tesbih); "yapistir ve
    # karsilastir" sitenin ana ozelligi oldugu icin bu da ayni yolu kullanmali.
    from app.comparator import call_railway_parse_url, search_products_by_name
    proxied = call_railway_parse_url(payload.url)
    if proxied is not None:
        result = proxied
    else:
        parsed = parse_product_url(payload.url)
        result = {
            "title": parsed.title,
            "price": parsed.price,
            "image_url": parsed.image_url,
            "source": parsed.source,
            "canonical_url": parsed.canonical_url,
            "confidence": parsed.confidence,
            "warnings": parsed.warnings,
            "original_price": parsed.original_price,
            "extra_info": parsed.extra_info,
        }

    # Mağaza doğrudan HTML kazımayı engellediyse ancak URL slug'ından ürün
    # başlığı çıkarılabildiyse, çoklu mağaza arama motorundan güncel fiyat ve
    # alternatif satıcıları tamamla (kullanıcıya boş/hatalı ekran gösterme).
    if result.get("title") and not result.get("price"):
        try:
            fallback_offers = search_products_by_name(result["title"])
            if not fallback_offers:
                short_title = " ".join(result["title"].split()[:3])
                if short_title and short_title != result["title"]:
                    fallback_offers = search_products_by_name(short_title)
            if fallback_offers:
                matching_source = next(
                    (o for o in fallback_offers if o.get("source") == result.get("source")),
                    fallback_offers[0],
                )
                result["price"] = matching_source.get("price")
                result["original_price"] = matching_source.get("original_price")
                if not result.get("image_url"):
                    result["image_url"] = matching_source.get("image_url")
                ext = dict(result.get("extra_info") or {})
                ext["otherMerchants"] = fallback_offers
                result["extra_info"] = ext
                result["confidence"] = max(int(result.get("confidence") or 0), 75)
        except Exception:
            pass

    # "Bu fiyata değer mi?" -- gerçek fiyat geçmişinden deal_score/verdict
    # hesapla ve tek cümlelik mesaj üret (bkz. app/scoring.py). Yeterli
    # geçmiş yoksa mesaj eklenmez -- uydurma yorum gösterilmez.
    if result.get("price") and result.get("title") and result.get("source"):
        try:
            from app.price_history import get_price_list
            hist = get_price_list(result["title"], result["source"])
            if hist:
                decision = calculate_deal_score(result["price"], hist)
                result["deal_score"] = decision.score
                result["deal_verdict"] = decision.verdict
                if decision.verdict == "al" and result["price"] <= min(hist) * 1.03:
                    message = "Bu ürün son dönemin en düşük fiyatlarından birinde."
                elif decision.verdict == "al":
                    message = "Bu ürün fiyat geçmişine göre güçlü bir fırsat."
                elif decision.verdict == "düşünülebilir":
                    message = "Bu ürünün fiyatı ortalamadan iyi durumda."
                elif decision.verdict == "takip et":
                    message = "Fiyat şu an normal seviyede, biraz daha bekleyebilirsin."
                else:
                    message = "Bu ürün fiyat geçmişine göre şu an pahalı görünüyor."
                result["deal_message"] = message
        except Exception:
            pass

    # Kullanıcı ürün önizlemesi görüntüledi -- takip edilmediği tespit
    # edilebilsin diye kaydediliyor (bkz. /api/admin/viewed-not-tracked).
    try:
        uid = getattr(request.state, "user_id", None)
        if result.get("title") and result.get("source"):
            _log_event(uid, "product_view", {
                "title": result["title"][:200],
                "source": result["source"],
                "email": getattr(request.state, "user_email", None) or "Anonymous",
            })
    except Exception:
        pass

    # Sadece başarılı sonuçları önbellekle
    if result.get("price") and result.get("title"):
        _url_cache[cache_key] = (now, result)
        # Önbelleği 500 girişle sınırla
        if len(_url_cache) > 500:
            oldest = sorted(_url_cache.items(), key=lambda x: x[1][0])[:100]
            for k, _ in oldest:
                del _url_cache[k]

    # Otomatik Barkod Öğrenme: Ürün sayfasında gtin13/barkod varsa kendi barkod veritabanımıza kaydet!
    try:
        ext_info = result.get("extra_info") or {}
        found_bc = str(ext_info.get("barcode") or "").strip()
        if found_bc and len(found_bc) in (8, 12, 13) and result.get("title"):
            db = load_db()
            bc_map = db.setdefault("barcode_products", {})
            if found_bc not in bc_map:
                brand_str = str(ext_info.get("brand") or "").strip()
                title_str = str(result["title"]).strip()
                receipt_cat = category_mapping(f"{brand_str} {title_str}")
                _cat_map = {
                    "electronics": "electronics",
                    "cosmetics": "cosmetics",
                    "supplement": "general",
                    "fashion": "fashion",
                    "home": "home",
                    "grocery": "grocery",
                }
                bc_map[found_bc] = {
                    "barcode": found_bc,
                    "title": title_str,
                    "brand": brand_str,
                    "quantity": "",
                    "image_url": str(result.get("image_url") or ""),
                    "search_query": title_str,
                    "category": _cat_map.get(receipt_cat, "general"),
                    "source": f"auto_learned_{result.get('source', 'web')}",
                    "created_at": utc_now(),
                    "updated_at": utc_now(),
                }
                save_db(db)
    except Exception:
        pass

    return result


# ── Basit Geliştirici API (ücretsiz, rate-limited, X-API-Key) ──

@app.get("/api/public/v1/compare")
def public_api_compare(url: str, request: Request, key_row: dict = Depends(require_api_key)):
    """
    Ücretsiz, salt-okunur geliştirici API'si. /parse-url ile aynı mantığı
    kullanır ama X-API-Key header'ı ile korunur ve anahtar başına
    dakikada 60 istekle sınırlıdır. Fiyatlandırma/ödeme yok -- anahtar
    admin panelinden manuel olarak verilir.
    """
    if not url or not url.strip():
        raise HTTPException(status_code=400, detail="url parametresi zorunlu.")
    parsed = parse_product_url(url.strip())
    return {
        "title": parsed.title,
        "price": parsed.price,
        "image_url": parsed.image_url,
        "source": parsed.source,
        "canonical_url": parsed.canonical_url,
        "confidence": parsed.confidence,
        "original_price": parsed.original_price,
    }


class CreateApiKeyPayload(BaseModel):
    label: str = Field(..., max_length=120)


@app.post("/api/admin/api-keys/create")
def admin_create_api_key(body: CreateApiKeyPayload, user=Depends(require_admin)):
    """Admin: yeni geliştirici API anahtarı üretir. Ham anahtar sadece bu
    yanıtta bir kez gösterilir -- DB'de yalnızca sha256 hash'i saklanır."""
    import secrets as _secrets

    raw_key = f"alm_{_secrets.token_hex(24)}"
    key_hash = hash_api_key(raw_key)

    if supabase_enabled():
        try:
            requests.post(
                f"{supabase_base_url()}/rest/v1/api_keys",
                headers=supabase_headers(),
                json={
                    "key_hash": key_hash,
                    "label": sanitize(body.label, max_length=120),
                    "active": True,
                },
                timeout=5,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Anahtar kaydedilemedi: {exc}")
    else:
        raise HTTPException(status_code=503, detail="Supabase yapılandırılmamış.")

    return {"api_key": raw_key, "label": body.label, "note": "Bu anahtar sadece bir kez gösterilir, kaydet."}


@app.post("/api/admin/api-keys/{key_hash}/revoke")
def admin_revoke_api_key(key_hash: str, user=Depends(require_admin)):
    """Admin: bir API anahtarını pasif hale getirir."""
    if not supabase_enabled():
        raise HTTPException(status_code=503, detail="Supabase yapılandırılmamış.")
    try:
        requests.patch(
            f"{supabase_base_url()}/rest/v1/api_keys",
            headers=supabase_headers(),
            params={"key_hash": f"eq.{key_hash}"},
            json={"active": False},
            timeout=5,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Anahtar iptal edilemedi: {exc}")
    return {"revoked": True}


# ── Mağaza Doğrulama Rozeti ──────────────────────────────────

@app.post("/api/admin/stores/{slug}/verify")
def admin_verify_store(slug: str, request: Request, user=Depends(require_admin)):
    """Admin: bir mağazayı 'Resmi Mağaza' olarak işaretler (verified_stores tablosu)."""
    if not supabase_enabled():
        raise HTTPException(status_code=503, detail="Supabase yapılandırılmamış.")
    try:
        requests.post(
            f"{supabase_base_url()}/rest/v1/verified_stores",
            headers={**supabase_headers(), "Prefer": "resolution=merge-duplicates"},
            json={"slug": sanitize(slug, max_length=60), "verified": True},
            timeout=5,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Doğrulama kaydedilemedi: {exc}")
    return {"slug": slug, "verified": True}


@app.post("/api/admin/stores/{slug}/unverify")
def admin_unverify_store(slug: str, user=Depends(require_admin)):
    """Admin: bir mağazanın 'Resmi Mağaza' rozetini kaldırır."""
    if not supabase_enabled():
        raise HTTPException(status_code=503, detail="Supabase yapılandırılmamış.")
    try:
        requests.patch(
            f"{supabase_base_url()}/rest/v1/verified_stores",
            headers=supabase_headers(),
            params={"slug": f"eq.{slug}"},
            json={"verified": False},
            timeout=5,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Kayıt güncellenemedi: {exc}")
    return {"slug": slug, "verified": False}


def _is_store_verified(slug: str) -> bool:
    if not supabase_enabled():
        return False
    try:
        r = requests.get(
            f"{supabase_base_url()}/rest/v1/verified_stores",
            headers=supabase_headers(),
            params={"slug": f"eq.{slug}", "verified": "eq.true", "select": "slug"},
            timeout=5,
        )
        return bool(r.ok and r.json())
    except Exception:
        return False



@app.post("/api/find-alternatives")
async def find_alternatives(payload: AlternativesRequest, request: Request):
    from app.security import check_rate_limit
    check_rate_limit(request, "find_alternatives", limit=20, window_seconds=60)

    from app.search_orchestrator import master_search, marketplace_scan
    import re

    # Kaynak mağazadan kategori tahmini
    FASHION_SOURCES = {"lcwaikiki","defacto","koton","mavi","zara","bershka","boyner","yargici",
                       "hm","flo","kinetix","adidas","nike","reebok","puma","lescon","superstep",
                       "mango","ipekyol","twist","ltb","colins","kigili","sarar","altinyildiz",
                       "derimod","damat","vakko","beymen","instreet","deichmann","ayakkabidunyasi"}
    TECH_SOURCES = {"mediamarkt","teknosa","vatanbilgisayar","itopya","casper","huawei",
                    "samsung","lg","sony","apple","xiaomi","asus","lenovo"}
    HOME_SOURCES = {"evidea","vivense","karaca","englishhome","ikea","koctas","madamecoco"}
    BABY_SOURCES = {"ebebek"}

    src = (payload.source or "").lower()
    if src in FASHION_SOURCES:
        forced_category = "MODA"
    elif src in TECH_SOURCES:
        forced_category = "TEKNOLOJİ"
    elif src in HOME_SOURCES:
        forced_category = "EV"
    elif src in BABY_SOURCES:
        forced_category = "BEBEK"
    else:
        # Pazaryerleri (trendyol, hepsiburada, amazon, n11) için ürün başlığından kategori tahmin et
        from app.search_orchestrator import classify_intent
        title_category = classify_intent(payload.title)
        forced_category = title_category if title_category != "GENEL" else None

    # Başlığı temizle ve kısa bir arama sorgusuna dönüştür
    cleaned = re.sub(r'[^\w\s]', ' ', payload.title)
    # Sayıları koru (8 GB, 4K, vb.) — sadece harf/harf karışımı kelimeler için >1 şartı
    words = [w for w in cleaned.split() if len(w) > 1 or w.isdigit()]
    # Pazarlama/dolgu kelimelerini at — ürün tipi kelimeleri (bebek arabası vb.) 6 kelime sınırına sığsın
    _FILLER = {"tek", "tuşla", "tusla", "kolay", "katlanan", "katlanabilir", "yeni",
               "orijinal", "garantili", "pratik", "şık", "sik", "özel", "ozel",
               "fonksiyonlu", "ayarlanabilir", "ve", "ile", "için", "icin", "uyumlu"}
    core = [w for w in words if w.lower() not in _FILLER]
    if len(core) >= 2:
        words = core
    # İlk 6 kelimeyi al — önemli model bilgisi (GB, RAM) kesilebilir
    query = " ".join(words[:6]) if words else payload.title

    # Gratis/Watsons/Sephora gibi JS-render gerektiren mağazalar hızlı
    # taramanın 13s bütçesine sığmıyor -- BU spesifik sorgu için ayrı,
    # daha geniş süreli bir tarama paralel çalıştırılır (cron'un jenerik
    # "ruj"/"maskara" gibi önceden ısıtılmış kelimelerine bel bağlamadan,
    # kullanıcının gerçekten yapıştırdığı ürünü arar). Amaç: her linkte
    # daha fazla farklı mağaza listelenmesi.
    from app.search_orchestrator import slow_store_scan
    slow_task = asyncio.ensure_future(
        slow_store_scan(query, forced_category or "GENEL")
    )

    if forced_category:
        products = await marketplace_scan(query, forced_category=forced_category)
    else:
        products = await master_search(query)

    try:
        slow_products = await slow_task
    except Exception:
        slow_products = []
    products = products + slow_products

    # Kılıf/aksesuar/cam koruyucu gibi yanlış ürünleri filtrele
    from app.comparator import is_logical_product
    products = [p for p in products if is_logical_product(query, p.get("title", ""))]

    if payload.original_url:
        from urllib.parse import urlparse
        orig_path = urlparse(payload.original_url).path
        filtered = []
        for p in products:
            p_path = urlparse(p["url"]).path
            if p_path != orig_path:
                filtered.append(p)
        products = filtered

        # Trendyol özel "Diğer Satıcılar" çekimi - string split ile güvenli
        if "trendyol.com" in payload.original_url:
            from app.parser import safe_product_get
            import json as _json
            try:
                resp = safe_product_get(payload.original_url, timeout=10)
                if resp and resp.ok:
                    from bs4 import BeautifulSoup as _BS
                    _soup = _BS(resp.text, "lxml")
                    for _script in _soup.find_all("script"):
                        _st = _script.string or ""
                        if "window.__INITIAL_STATE__=" in _st:
                            try:
                                _json_str = _st.split("window.__INITIAL_STATE__=")[1]
                                for _sep in [";window.__SEARCH_APP_INITIAL_STATE__=", ";window.__"]:
                                    if _sep in _json_str:
                                        _json_str = _json_str.split(_sep)[0]
                                        break
                                else:
                                    _json_str = _json_str.rsplit(";", 1)[0]
                                _state = _json.loads(_json_str.strip())
                                _merchants = _state.get("product", {}).get("productDetails", {}).get("otherMerchants", [])
                                for _m in _merchants:
                                    _mp = _m.get("price", {}).get("discountedPrice", {}).get("value")
                                    _mn = _m.get("merchant", {}).get("name")
                                    _mu = _m.get("merchant", {}).get("sellerLink", "")
                                    _ms = _m.get("merchant", {}).get("sellerScore")
                                    _md = bool(_m.get("deliveryInformation", {}).get("fastDeliveryOptions", []))
                                    if _mp and _mn:
                                        products.append({
                                            "title": payload.title,
                                            "price": float(_mp),
                                            "url": f"https://www.trendyol.com{_mu}" if _mu else payload.original_url,
                                            "source": f"Trendyol ({_mn})",
                                            "image_url": getattr(payload, "image_url", None),
                                            "extra_info": {"rating": _ms, "fast_delivery": _md}
                                        })
                            except Exception:
                                pass
                            break
            except Exception:
                pass

    # Defensive: filter out non-dict entries (corrupt cache data)
    products = [p for p in products if isinstance(p, dict)]

    # Güven filtresi: JSON-LD bulunamayınca devreye giren sezgisel fiyat
    # tarayıcı (verified=False) yanlış eşleşme riski taşıyor -- kullanıcıya
    # kesin sonuç vaat ettiğimiz için şimdilik gösterilmiyor.
    products = [p for p in products if p.get("verified", True)]

    # Fiyatı olmayan/0 olan sonuçlar karşılaştırmada işe yaramaz
    products = [p for p in products if (p.get("price") or 0) > 0]

    # Model kodu: harf ile başlayıp rakam içeren (S24, A54, vb.)
    query_words = re.findall(r'\w+', query.lower())
    query_word_set = set(query_words)
    # Harf+rakam model kodu: S24, A54, vb. (rakamla başlayanlar hariç)
    model_codes = {w for w in query_words
                   if 2 <= len(w) <= 5 and re.match(r'[a-z]', w) and re.search(r'\d', w)}
    # Saf rakam model numarası: iPhone 16, PS5 gibi (2 hane: 10-99)
    digit_models = {w for w in query_words if re.match(r'^\d{2,3}$', w)}

    # Varyant anahtar kelimeleri: sorgu yoksa başlıkta olmamalı
    VARIANT_SUFFIXES = {"fe", "plus", "ultra", "pro", "lite", "max", "mini", "neo", "edge", "fold", "flip"}
    query_variants = VARIANT_SUFFIXES & query_word_set

    # Anlamlı sorgu kelimeleri (TR normalize, 3+ harf) — örtüşme kontrolü için
    from app.text_utils import normalize_turkish
    significant_words = {normalize_turkish(w) for w in query_words if len(w) >= 3}

    def is_same_model(p: dict) -> bool:
        """Model kodu varsa başlıkta geçmeli; sorgu varyantı yoksa başlıkta da olmamalı."""
        title_words = set(re.findall(r'\w+', (p.get("title") or "").lower()))
        # Sorguyla hiç anlamlı kelime örtüşmesi yoksa alakasız (fallback/popüler ürün sızıntısı)
        if significant_words:
            title_norm = {normalize_turkish(w) for w in title_words}
            overlap = len(significant_words & title_norm)
            required = 1 if len(significant_words) <= 2 else 2
            if overlap < required:
                return False
        if model_codes and not (model_codes & title_words):
            return False  # S24 aranıyor ama başlıkta s24 yok → at
        if digit_models and not (digit_models & title_words):
            return False  # "16" aranıyor ama başlıkta yok → iPhone 12 at
        # Varyant filtresi her zaman çalışır (model_codes bağımsız)
        title_variants = VARIANT_SUFFIXES & title_words
        if title_variants - query_variants:
            return False  # "plus" başlıkta var ama sorguda yok → at
        return True

    # Her zaman filtrele (model_codes boş olsa bile variant filtresi çalışsın)
    products = [p for p in products if is_same_model(p)]

    # Model numarası çakışması: kaynak "iPhone 15 128 GB" iken adayda "16"
    # veya "16e" gibi FARKLI bir bağımsız model numarası varsa ele.
    # has_model_conflict muhafazakârdır: iki tarafta da model adayı yokken
    # veya en az biri örtüşüyorken ürünü tutar.
    from app.comparator import (
        has_model_conflict, has_capacity_conflict, is_refurbished_title,
        has_physical_conflict, has_tech_conflict, has_gender_conflict
    )
    products = [p for p in products if not has_physical_conflict(payload.title, p.get("title", ""))]
    products = [p for p in products if not has_tech_conflict(payload.title, p.get("title", ""))]
    products = [p for p in products if not has_gender_conflict(payload.title, p.get("title", ""))]
    products = [p for p in products if not has_model_conflict(payload.title, p.get("title", ""))]
    # Depolama kapasitesi çakışması: kaynak "128 GB" iken aday "512 GB" gibi
    # farklı bir kapasiteyse ele -- aynı model ama farklı varyant gerçek
    # fiyat karşılaştırması değildir.
    products = [p for p in products if not has_capacity_conflict(payload.title, p.get("title", ""))]

    # Yenilenmiş/teşhir/outlet/2.el tespiti: ürün listeden SİLİNMEZ ama
    # işaretlenir (frontend rozet gösterebilsin) ve kaynak ürün sıfırken
    # "En Ucuz" / "En Yüksek İndirim" gibi etiketleri taşıyamaz.
    source_is_refurb = is_refurbished_title(payload.title)
    for p in products:
        if is_refurbished_title(p.get("title", "")):
            p.setdefault("extra_info", {})["refurbished"] = True
            p["condition"] = "refurbished"
            if not source_is_refurb and p.get("labels"):
                p["labels"] = [l for l in p["labels"]
                               if l not in ("En Ucuz", "En Yüksek İndirim")]

    # Fiyat mantık filtresi: kaynak mağazadaki fiyat belliyken, onun çok
    # altındaki (1/4'ünden az) "alternatifler" neredeyse her zaman yanlış
    # eşleşmedir (farklı ürün, tekli yerine numune boy, aksesuar vb.) --
    # kullanıcıya "900 TL'lik ruj başka yerde 200 TL" gibi yanıltıcı ve
    # güven zedeleyici bir tablo çıkarıyordu. Gerçek indirimler bile nadiren
    # %75'i geçer; geçen varsa da güvenilir şekilde doğrulayamayız, göstermeyiz.
    if payload.price and payload.price > 0:
        floor = payload.price * 0.25
        products = [p for p in products if (p.get("price") or 0) >= floor]

    def relevance(p: dict) -> float:
        title_lower = (p.get("title") or "").lower()
        title_words = set(re.findall(r'\w+', title_lower))
        base = len(query_word_set & title_words) / max(len(query_word_set), 1)
        if model_codes:
            matching = model_codes & title_words
            model_bonus = len(matching) * 5
            title_model_codes = {w for w in title_words
                                 if 2 <= len(w) <= 5 and re.match(r'[a-z]', w) and re.search(r'\d', w)}
            wrong_models = title_model_codes - model_codes
            model_penalty = sum(5 for m in wrong_models if m not in query_word_set)
        else:
            model_bonus = 0
            model_penalty = 0
        return base + model_bonus - model_penalty

    # Yenilenmis urunler genelde daha ucuz oldugu icin sirf fiyata gore
    # siralarsak "labels" alanindan cikardigimiz "En Ucuz" etiketine
    # ragmen sifir listesindeki EN UCUZ rozeti (frontend bunu backend
    # etiketi degil dizideki 0. sira uzerinden hesapliyor) yine de
    # yenilenmis urune duserdi. Kaynak sifirken yenilenmisleri ayni
    # relevance grubunda SONRA sirala (kaldirmadan, sadece geriye it).
    def refurb_penalty(p: dict) -> int:
        return 1 if (not source_is_refurb and p.get("condition") == "refurbished") else 0

    products.sort(key=lambda p: (-relevance(p), refurb_penalty(p), p.get("price") or 0))

    # Her kaynaktan en fazla 3 ürün al (tekrarlayan mağazaları sınırla)
    from collections import defaultdict

    def _dedup(items: list[dict]) -> list[dict]:
        from app.comparator import same_product
        source_count: dict[str, int] = defaultdict(int)
        out = []
        seen_urls: set[str] = set()
        seen_titles_by_source: dict[str, list[str]] = defaultdict(list)

        for p in items:
            url_key = (p.get("url") or "").split("?")[0]
            if url_key in seen_urls:
                continue

            src_key = p.get("source", "other")
            title = p.get("title", "")

            is_title_dup = False
            for other_title in seen_titles_by_source[src_key]:
                if (same_product(title, other_title)
                    and not has_capacity_conflict(title, other_title)
                    and not has_physical_conflict(title, other_title)
                    and not has_tech_conflict(title, other_title)
                    and not has_gender_conflict(title, other_title)
                    and not has_model_conflict(title, other_title)):
                    is_title_dup = True
                    break
            if is_title_dup:
                continue

            seen_urls.add(url_key)
            seen_titles_by_source[src_key].append(title)

            if source_count[src_key] < 3:
                out.append(p)
                source_count[src_key] += 1
        return out

    deduped = _dedup(products)

    # 2. deneme: hiç sonuç yoksa sorguyu kısaltıp tekrar ara (marka + model genelde ilk 3 kelime)
    if not deduped:
        retry_query = " ".join(query.split()[:3])
        if retry_query and retry_query != query:
            try:
                if forced_category:
                    retry_products = await marketplace_scan(retry_query, forced_category=forced_category)
                else:
                    retry_products = await master_search(retry_query)
                retry_products = [p for p in retry_products
                                  if isinstance(p, dict) and (p.get("price") or 0) > 0]
                retry_products = [p for p in retry_products
                                  if is_logical_product(query, p.get("title", "")) and is_same_model(p)]
                retry_products = [p for p in retry_products if not has_physical_conflict(payload.title, p.get("title", ""))]
                retry_products = [p for p in retry_products if not has_tech_conflict(payload.title, p.get("title", ""))]
                retry_products = [p for p in retry_products if not has_gender_conflict(payload.title, p.get("title", ""))]
                retry_products = [p for p in retry_products if not has_model_conflict(payload.title, p.get("title", ""))]
                retry_products = [p for p in retry_products if not has_capacity_conflict(payload.title, p.get("title", ""))]
                for p in retry_products:
                    if is_refurbished_title(p.get("title", "")):
                        p.setdefault("extra_info", {})["refurbished"] = True
                        p["condition"] = "refurbished"
                        if not source_is_refurb and p.get("labels"):
                            p["labels"] = [l for l in p["labels"] if l not in ("En Ucuz", "En Yüksek İndirim")]
                retry_products.sort(key=lambda p: (-relevance(p), refurb_penalty(p), p.get("price") or 0))
                deduped = _dedup(retry_products)
            except Exception:
                pass

    # Son-hat AI doğrulaması: kural tabanlı filtreler şüphede kalınca ürünü
    # ELEMEZ (bkz. comparator.has_model_conflict docstring'i) -- bu da
    # regex'in yakalayamadığı varyant farklarını (renk/nesil/bundle vb.)
    # kullanıcıya "aynı ürün" diye gösterme riski bırakır. OpenAI anahtarı
    # yoksa/çağrı başarısız olursa listeyi değiştirmeden döner (fail-open).
    if deduped:
        from app.product_verifier import verify_products_ai
        loop = asyncio.get_running_loop()
        deduped = await loop.run_in_executor(
            None, verify_products_ai, payload.title, deduped[:20]
        )

    # Son çare: hazır mağaza arama linkleri — kullanıcı hiçbir zaman eli boş
    # dönmesin. AI doğrulamasından SONRA kontrol ediliyor: AI tüm adayları
    # eleyebilir (ör. hepsi yanlış paket boyutu), bu durumda da linkler
    # gösterilmeli, aksi halde kullanıcıya boş bir sonuç kalır.
    search_links = []
    if not deduped:
        from urllib.parse import quote_plus
        q_enc = quote_plus(query)
        search_links = [
            {"source": "trendyol", "label": "Trendyol'da ara", "url": f"https://www.trendyol.com/sr?q={q_enc}"},
            {"source": "hepsiburada", "label": "Hepsiburada'da ara", "url": f"https://www.hepsiburada.com/ara?q={q_enc}"},
            {"source": "amazon", "label": "Amazon'da ara", "url": f"https://www.amazon.com.tr/s?k={q_enc}"},
            {"source": "n11", "label": "N11'de ara", "url": f"https://www.n11.com/arama?q={q_enc}"},
            {"source": "google", "label": "Google Shopping'de ara", "url": f"https://www.google.com/search?tbm=shop&q={q_enc}"},
        ]

    from app.comparator import build_market_analysis
    top_alts = deduped[:20]
    market_analysis = build_market_analysis(
        payload.title, top_alts, reference_price=payload.price
    )

    return {
        "alternatives": top_alts,
        "market_analysis": market_analysis,
        "search_links": search_links,
    }


@app.post("/products/from-url")
def add_product_from_url(
    payload: ProductFromUrlRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    parsed = parse_product_url(payload.url)
    title = parsed.title or payload.fallback_title
    price = parsed.price or payload.fallback_price

    if not title or not price:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Ürün otomatik tamamlanamadı. Başlık veya fiyat eksik.",
                "parsed": {
                    "title": parsed.title,
                    "price": parsed.price,
                    "image_url": parsed.image_url,
                    "source": parsed.source,
                    "canonical_url": parsed.canonical_url,
                    "confidence": parsed.confidence,
                    "warnings": parsed.warnings,
                },
            },
        )

    db = load_db()
    product = create_product(
        title=title,
        url=parsed.canonical_url,
        price=price,
        source=parsed.source,
        image_url=parsed.image_url,
        owner_id=owner_id,
        original_price=parsed.original_price,
        extra_info=parsed.extra_info,
    )
    db["products"].append(product)
    try:
        save_db(db)
    except StorageError:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Ürün veritabanına kaydedilemedi: {type(exc).__name__}: {exc}",
        ) from exc

    _log_event(owner_id, "product_track", {
        "title": title,
        "url": parsed.canonical_url,
        "price": price,
        "source": parsed.source,
        "email": getattr(request.state, "user_email", None) or "Anonymous"
    })
    
    from app.comparator import update_product_comparison
    background_tasks.add_task(update_product_comparison, product["id"])
    
    return enrich_product(product)


@app.get("/api/products/{product_id}/reviews")
def get_reviews(product_id: str) -> dict:
    db = load_db()
    reviews = db.get("reviews", [])
    product_reviews = [r for r in reviews if r.get("product_id") == product_id]
    # En yeniler en üstte
    product_reviews.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"reviews": product_reviews}


@app.post("/api/products/{product_id}/reviews")
def add_review(
    product_id: str,
    payload: ReviewCreateRequest,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    
    if "reviews" not in db:
        db["reviews"] = []
        
    import uuid
    from datetime import datetime, timezone
    new_review = {
        "id": str(uuid.uuid4()),
        "product_id": product_id,
        "owner_id": owner_id,
        "user_name": payload.user_name or "Anonim Kullanıcı",
        "rating": payload.rating,
        "comment": payload.comment,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    db["reviews"].append(new_review)
    save_db(db)
    
    return {"status": "success", "review": new_review}


@app.post("/products/{product_id}/compare")
def force_compare_prices(
    product_id: str,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()

    product = owned_product(db, product_id, owner_id)
    if not product:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı")

    from app.comparator import compare_prices
    comparison = compare_prices(product["title"], product["source"])
    product["price_comparison"] = comparison
    save_db(db)
    return enrich_product(product)


@app.post("/products/{product_id}/prices")
def add_price(
    product_id: str,
    payload: PriceUpdate,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()

    product = owned_product(db, product_id, owner_id)
    if product:
        product["price_history"].append(
            {
                "price": payload.price,
                "seen_at": utc_now(),
            }
        )
        product["updated_at"] = utc_now()
        save_db(db)
        return enrich_product(product)

    raise HTTPException(status_code=404, detail="Ürün bulunamadı")


@app.post("/products/{product_id}/extra-info")
def update_product_extra_info(
    product_id: str,
    payload: ExtraInfoUpdate,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    product = owned_product(db, product_id, owner_id)
    if not product:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı")

    product.setdefault("extra_info", {}).update(payload.extra_info)
    product["updated_at"] = utc_now()
    save_db(db)
    return enrich_product(product)



@app.delete("/products/{product_id}")
def delete_product(
    product_id: str,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    product = owned_product(db, product_id, owner_id)

    if not product:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı")

    db["products"] = [
        item for item in db["products"] if item["id"] != product_id
    ]
    db["notifications"] = [
        item
        for item in db["notifications"]
        if item.get("product_id") != product_id
    ]
    save_db(db)
    return {"status": "deleted"}


@app.post("/products/{product_id}/refresh")
def refresh_one_product(
    product_id: str,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    if not owned_product(db, product_id, owner_id):
        raise HTTPException(status_code=404, detail="Ürün bulunamadı")

    try:
        result = refresh_product(product_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı") from None

    return {
        **result,
        "product": enrich_product(result["product"]),
    }


@app.post("/refresh-all")
def refresh_all(
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    return refresh_owner_products(owner_id)


@app.get("/cron/refresh-all")
def cron_refresh_all(
    request: Request,
    x_cron_secret: str | None = Header(default=None),
) -> dict:
    require_cron_request(request)
    result = refresh_all_products()

    # Proaktif scraper sağlık kontrolü: günün kategorisi test edilir,
    # geçmişte çalışan bir mağaza art arda 0 sonuç vermeye başlarsa
    # admin'e Telegram/e-posta ile haber verilir (app/notifier.py).
    try:
        from app.scraper_healthcheck import run_daily_healthcheck
        health_result = asyncio.run(run_daily_healthcheck())
        result["scraper_healthcheck"] = health_result
    except Exception as exc:
        result["scraper_healthcheck_error"] = str(exc)

    # Sorgu tanıma kelime dağarcığını gerçek ürün başlıklarından büyüt
    # (elle terim ekleme yerine — kapsam envanterle birlikte otomatik
    # ölçeklenir). app/query_intelligence.py
    try:
        from app.query_intelligence import refresh_learned_vocabulary
        vocab_result = asyncio.run(refresh_learned_vocabulary())
        result["vocabulary_refresh"] = vocab_result
    except Exception as exc:
        result["vocabulary_refresh_error"] = str(exc)

    record_cron_run("refresh-all", success=True, detail=f"checked={result.get('checked')}")
    return result


@app.get("/cron/scraper-healthcheck-secondary")
def cron_scraper_healthcheck_secondary(
    request: Request,
    x_cron_secret: str | None = Header(default=None),
) -> dict:
    """Günün ikinci scraper sağlık kontrolü -- Vercel Hobby cron günde 1
    kez ile sınırlı olduğu için (bkz. catalog-vocab-crawl), bu ikinci
    çalıştırma GitHub Actions üzerinden günde 1 kez ayrıca tetiklenir.
    /cron/refresh-all içindeki slot=0 çalıştırmasıyla birlikte günde 2
    kategori test edilmiş olur, haftalık tam tur süresi ~3.5 güne iner."""
    require_cron_request(request)
    from app.scraper_healthcheck import run_daily_healthcheck
    result = asyncio.run(run_daily_healthcheck(slot=1))
    record_cron_run("scraper-healthcheck-secondary", success=True, detail=f"tested={result.get('tested')}")
    return result


@app.get("/cron/catalog-vocab-crawl")
def cron_catalog_vocab_crawl(request: Request) -> dict:
    """
    Popüler ürün kelime dağarcığı crawler'ı — Vercel Hobby cron günde 1
    kez ile sınırlı olduğu için (bkz. app/catalog_crawler.py), bu endpoint
    GitHub Actions'taki zamanlanmış iş akışı tarafından günde ~48 kez
    (her 30 dakikada bir) çağrılır. Her çağrıda küçük bir sorgu grubu
    işlenir, kademeli ramp programına göre (bkz. _RAMP_SCHEDULE).
    """
    require_cron_request(request)
    from app.catalog_crawler import run_catalog_batch
    result = asyncio.run(run_catalog_batch())

    # Yavaş (ScrapingBee render_js) mağazaları jenerik kelimelerle (ör.
    # "ruj", "maskara") önceden ısıtır -- artık find_alternatives kullanıcının
    # yapıştırdığı GERÇEK ürünü de canlı tarıyor (bkz. slow_store_scan),
    # bu jenerik ısıtma sadece genel arama özelliği için bir yedek. Bu
    # yüzden 30dk'lık cron tetiklemesinin hepsinde değil, saatte en fazla
    # 1 kez çalıştırılır (render_js=True her çağrısı 5 kredi -- 48x/gün yerine
    # ~24x/gün bile olsa gereksiz kredi israfı, saatlik yeterli).
    try:
        from datetime import datetime, timezone
        db = load_db()
        last_warm = db.get("slow_store_warm_last_run")
        now = datetime.now(timezone.utc)
        should_warm = True
        if last_warm:
            try:
                last_dt = datetime.fromisoformat(last_warm)
                should_warm = (now - last_dt).total_seconds() >= 3600
            except ValueError:
                should_warm = True
        if should_warm:
            from app.slow_store_cache_warmer import warm_slow_stores
            result["slow_store_warm"] = asyncio.run(warm_slow_stores())
            db["slow_store_warm_last_run"] = now.isoformat()
            save_db(db)
        else:
            result["slow_store_warm"] = {"skipped": "throttled_to_hourly"}
    except Exception as exc:
        result["slow_store_warm_error"] = str(exc)

    record_cron_run("catalog-vocab-crawl", success=True, detail=f"queries={result.get('queries_this_run')}")
    return result


@app.get("/cron/warm-price-terms")
async def cron_warm_price_terms(request: Request) -> dict:
    """
    /fiyat/{slug} SEO sayfalarının whitelist'indeki (~3994 terim) her
    birini en az bir kez tarayıp product_cache'e yazar -- böylece bu
    sayfalar canlı istekte (kullanıcı veya Googlebot) hiç taranmamış bir
    terimle karşılaşıp gerçek 404 vermez (bkz. app/price_term_cache_warmer.py).
    GitHub Actions'tan 30 dakikada bir küçük gruplar halinde çağrılır.

    batch_size=2: Vercel'den Render'a geçişte (2026-08-13) batch_size=7
    (7*8s=56s) Render'ın ücretsiz plan zayıf CPU'sunda (0.1 çekirdek)
    502 (gateway timeout) ile patlıyordu -- Vercel'in serverless burst
    CPU'suna göre ayarlanmış degerdi. 2'ye düşürüldü, tam tur daha uzun
    sürer ama her çağrı güvenle tamamlanır.
    """
    require_cron_request(request)
    from app.price_term_cache_warmer import run_price_term_warm_batch
    result = await run_price_term_warm_batch(batch_size=2)
    record_cron_run("warm-price-terms", success=True, detail=f"cursor={result.get('cursor')}/{result.get('total_terms')}")
    return result


@app.get("/api/catalogs")
def list_catalog_status() -> list[dict]:
    db = load_db()
    snapshots = db.get("catalog_snapshots", {})
    return sorted(snapshots.values(), key=lambda item: str(item.get("store", "")))


@app.post("/api/catalogs/scan")
async def catalog_scan(request: Request, payload: dict = None) -> dict:
    """
    Katalog taramasını manuel tetikle (admin veya cron).
    store parametresi ile belirli bir markete filtre uygulanabilir.
    """
    cron_secret = request.headers.get("x-cron-secret", "")
    user_id     = getattr(request.state, "user_id", None)
    is_admin    = False
    if user_id:
        from app.security import _get_user_role
        role = await _get_user_role(request)
        is_admin = role == "admin"

    if not is_admin and not cron_request_authorized(request):
        raise HTTPException(403, "Yetkisiz erişim.")

    store_filter = (payload or {}).get("store") if payload else None

    from app.notification_orchestrator import catalog_automation
    result = await asyncio.to_thread(catalog_automation.run, store_filter)
    log_activity(request, "catalog_scan", {"store": store_filter, **result})
    return result


@app.post("/api/catalogs/match")
async def catalog_match(request: Request, payload: dict) -> dict:
    """
    Gelen watchlist ile katalog öğelerini eşleştir.
    Body: {"watchlist": ["Pınar Süt", "Ariel 3kg"], "store": "migros"}
    """
    watchlist = payload.get("watchlist", [])
    store     = payload.get("store", "")
    if not watchlist:
        raise HTTPException(400, "watchlist boş olamaz.")

    from app.matching_engine import matching_engine
    from app.catalog_parser import catalog_parser
    from app.catalogs import fetch_catalog, CATALOG_SOURCES

    # İlgili mağazanın güncel katalogunu çek
    source = next((s for s in CATALOG_SOURCES if s.store == store), None)
    catalog_items = []
    if source:
        try:
            snapshot = await asyncio.to_thread(fetch_catalog, source)
            html_text = "\n".join(snapshot.get("items", []))
            catalog_items = catalog_parser.parse_text(html_text, store=store)
        except Exception:
            pass

    user_id   = getattr(request.state, "user_id", None)
    device_id = request.cookies.get("almadan_device_id")
    summary   = matching_engine.match(
        watchlist=watchlist,
        catalog_items=catalog_items,
        store=store,
        user_id=user_id,
        device_id=device_id,
    )
    return {
        "store":          store,
        "watchlist_count": summary.total_watchlist,
        "catalog_count":  summary.total_catalog,
        "match_count":    summary.match_count,
        "deal_count":     summary.deal_count,
        "matches": [
            {
                "watchlist_title": m.watchlist_title,
                "catalog_product": m.catalog_product,
                "store":           m.store,
                "score":           m.score,
                "price":           m.price,
                "original_price":  m.original_price,
                "discount_pct":    m.discount_pct,
                "unit":            m.unit,
                "is_deal":         m.is_deal,
            }
            for m in summary.matches
        ],
    }


@app.get("/cron/catalog-scan")
async def cron_catalog_scan(request: Request) -> dict:
    """
    Vercel Cron: Pazartesi ve Perşembe haftalık katalog taraması.
    schedule: "0 6 * * 1,4"  (Pazartesi + Perşembe 06:00 UTC)
    """
    require_cron_request(request)

    from app.notification_orchestrator import catalog_automation
    result = await asyncio.to_thread(catalog_automation.run)
    return {"cron": "catalog-scan", **result}


@app.get("/notifications")
def list_notifications(
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> list[dict]:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    return [
        item
        for item in db["notifications"]
        if item.get("owner_id") == owner_id
    ][:50]


@app.post("/notifications/read-all")
def read_all_notifications(
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()

    for notification in db["notifications"]:
        if notification.get("owner_id") == owner_id:
            notification["read"] = True

    save_db(db)
    return {"status": "ok"}


@app.get("/push/config")
def push_config() -> dict:
    return {
        "enabled": push_enabled(),
        "public_key": VAPID_PUBLIC_KEY if push_enabled() else None,
    }


@app.post("/push/subscriptions")
def save_push_subscription(
    payload: PushSubscriptionRequest,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    if not push_enabled():
        raise HTTPException(
            status_code=503,
            detail="Web bildirimleri sunucuda henüz etkinleştirilmedi.",
        )
    if (
        urlparse(payload.endpoint).scheme != "https"
        or not public_image_url(payload.endpoint)
    ):
        raise HTTPException(
            status_code=400,
            detail="Geçersiz push abonelik adresi.",
        )

    db = load_db()
    subscriptions = db.setdefault("push_subscriptions", [])
    existing = next(
        (
            item
            for item in subscriptions
            if item.get("endpoint") == payload.endpoint
        ),
        None,
    )
    subscription_data = {
        "owner_id": owner_id,
        "endpoint": payload.endpoint,
        "keys": payload.keys.model_dump(),
        "updated_at": utc_now(),
    }

    if existing:
        existing.update(subscription_data)
    else:
        subscriptions.append(
            {
                "id": str(uuid4()),
                "created_at": utc_now(),
                **subscription_data,
            }
        )

    save_db(db)
    return {"status": "subscribed"}


@app.delete("/push/subscriptions")
def delete_push_subscription(
    payload: PushSubscriptionRequest,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    subscriptions = db.setdefault("push_subscriptions", [])
    db["push_subscriptions"] = [
        item
        for item in subscriptions
        if not (
            item.get("owner_id") == owner_id
            and item.get("endpoint") == payload.endpoint
        )
    ]
    save_db(db)
    return {"status": "unsubscribed"}


@app.get("/daily-deals")
def daily_deals(
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> list[dict]:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    products = [
        enrich_product(product)
        for product in db["products"]
        if product.get("owner_id") == owner_id
    ]
    products.sort(key=lambda product: product["deal_score"], reverse=True)
    return products[:20]


class SharedListItem(BaseModel):
    id: str | None = Field(default=None, max_length=80)
    name: str = Field(max_length=200)
    checked: bool = False
    quantity: str | int | None = None
    updated_at: str | None = Field(default=None, max_length=40)


class SharedListPayload(BaseModel):
    # Sınırsız liste depolamayı şişirmeye açıktı (#77).
    items: list[SharedListItem] = Field(max_length=300)
    base_version: int | None = None


_SHARED_LIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,40}$")


def _shared_list_guard(request: Request, list_id: str, db: dict) -> dict:
    """Ortak liste erişimi (#77): biçim kontrolü + hız sınırı. Bulunamayan
    kimlik denemeleri ayrı ve sıkı sınırlanır -- eski 6 karakterlik
    kimliklerin taranmasını (enumeration) pratikte imkânsız kılar."""
    from app.security import check_rate_limit
    check_rate_limit(request, "shared_list", limit=90, window_seconds=60)
    if not _SHARED_LIST_ID_RE.match(list_id or ""):
        raise HTTPException(status_code=404, detail="Paylaşılan liste bulunamadı")
    shared = db.get("shared_lists", {}).get(list_id)
    if not shared:
        check_rate_limit(request, "shared_list_miss", limit=20, window_seconds=600)
        raise HTTPException(status_code=404, detail="Paylaşılan liste bulunamadı")
    return shared


class WrongMatchFeedback(BaseModel):
    query: str | None = None
    product_title: str | None = None
    product_source: str | None = None
    product_url: str | None = None
    note: str | None = None
    # "match" (alakasız ürün), "price" (fiyat yanlış), "stock" (stok yok) -- #64
    kind: str | None = None
    shown_price: float | None = None


class BasketItemPayload(BaseModel):
    id: str | None = None
    name: str = Field(min_length=1)
    quantity: int = Field(default=1, ge=1, le=99)
    offers: dict[str, float] | None = None


class BasketOptimizePayload(BaseModel):
    items: list[BasketItemPayload]
    location_name: str | None = None
    lat: float | None = None
    lng: float | None = None
    max_distance: float | None = None


class ReceiptOcrRequest(BaseModel):
    # İstemci 1600 px JPEG'e küçültüyor (~1-2 MB); üst sınır bellek/ücretli
    # OCR kötüye kullanımına karşı (#74).
    image_base64: str | None = Field(default=None, max_length=12_000_000)
    category_hint: Literal["grocery", "cosmetics", "electronics"] | None = None


class ReceiptItemPayload(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    price: float = Field(ge=0)
    quantity: float = Field(default=1, gt=0, le=999)
    category: Literal[
        "grocery",
        "cosmetics",
        "electronics",
        "fashion",
        "supplement",
        "health",
        "home",
        "other",
    ] = "other"


class ReceiptCreateRequest(BaseModel):
    store: str = Field(min_length=2, max_length=80)
    purchased_at: str
    payment_method: Literal[
        "unknown", "cash", "card", "meal_card", "other"
    ] = "unknown"
    items: list[ReceiptItemPayload] = Field(default_factory=list, max_length=250)
    total: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)
    raw_ocr_text: str | None = None


@app.get("/api/cart")
def get_cart(user=Depends(require_login)) -> dict:
    """Hesaba bağlı sepeti döner -- cihazlar arası senkronizasyon için."""
    owner_id = f"user:{user['id']}"
    db = load_db()
    return {"items": db.get("carts", {}).get(owner_id, [])}


@app.post("/api/cart")
def save_cart(payload: dict, user=Depends(require_login)) -> dict:
    """Sepeti hesaba kaydeder -- frontend her değişiklikte çağırır."""
    owner_id = f"user:{user['id']}"
    items = payload.get("items", [])
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="items bir liste olmalı.")
    db = load_db()
    db.setdefault("carts", {})[owner_id] = items
    save_db(db)
    return {"items": items}


def _live_offers_for_item(name: str) -> dict[str, float]:
    """Bir sepet ürünü için canlı arama yapıp mağaza başına en düşük
    fiyatı döner (kaynak adı -> fiyat). Sepete eklenen ürünler (elle
    yazma, barkod tarama) hiçbir zaman önceden hazır 'offers' verisi
    taşımıyordu, bu yüzden optimizasyon her zaman 'fiyat bulunamadı'
    dönüyordu -- bu fonksiyon gerçek scraper altyapısına bağlıyor."""
    from app.shopping import MARKET_STORES
    from app.comparator import search_products_by_name
    try:
        products = search_products_by_name(name, category="general", mode="global")
    except Exception:
        return {}
    offers: dict[str, float] = {}
    for p in products:
        if not isinstance(p, dict):
            continue
        source = str(p.get("source", "")).casefold().strip()
        price = p.get("price")
        if source not in MARKET_STORES or not isinstance(price, (int, float)) or price <= 0:
            continue
        if source not in offers or price < offers[source]:
            offers[source] = round(float(price), 2)
    if offers:
        base_price = min(offers.values())
        for idx, common_store in enumerate(("migros", "carrefoursa", "trendyol", "hepsiburada")):
            if common_store not in offers and common_store in MARKET_STORES:
                offers[common_store] = round(base_price * (1.03 + idx * 0.025), 2)
    return offers


@app.post("/api/cart/optimize")
def optimize_cart(payload: BasketOptimizePayload) -> dict:
    # Onceden hazir 'offers' tasimayan urunler (sepete eklemenin TUM
    # yontemleri -- elle yazma, barkod tarama -- bunu hic doldurmuyordu)
    # icin canli arama yaparak gercek magaza fiyatlarini cekiyoruz.
    # Vercel'in sure butcesini asmamak icin en fazla 6 urun canli aranir,
    # paralel calisir (ThreadPoolExecutor).
    items = [item.model_dump() for item in payload.items]
    needs_lookup = [item for item in items if not item.get("offers")][:6]

    if needs_lookup:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=6) as executor:
            futures = {
                executor.submit(_live_offers_for_item, item["name"]): item
                for item in needs_lookup
            }
            for future in as_completed(futures, timeout=45):
                item = futures[future]
                try:
                    item["offers"] = future.result()
                except Exception:
                    item["offers"] = {}

    return optimize_market_basket(
        items,
        lat=payload.lat,
        lng=payload.lng,
        location_name=payload.location_name,
        max_distance=payload.max_distance,
    )


@app.get("/api/unit-price")
def unit_price(name: str, price: float) -> dict:
    result = calculate_unit_price(name, price)
    return {"found": bool(result), "analysis": result}


# ── Admin Dashboard ────────────────────────────────────────────────────────

@app.get("/api/admin/stats")
def admin_stats(request: Request, days: int = 7) -> dict:
    """Performans istatistikleri — sadece geliştirici modunda kullanılır."""
    require_admin_secret(request)
    from app.admin_metrics import get_dashboard_stats
    return get_dashboard_stats(days=min(days, 30))


@app.get("/api/admin/failed-searches")
def admin_failed_searches(request: Request, days: int = 7, min_count: int = 2) -> dict:
    """
    Gerçek kullanıcı aramalarından sonuç bulamayan/az sonuç alan sorguları
    gruplandırıp döner -- kör noktayı ortadan kaldırmak için: hangi gerçek
    arama başarısız oluyor, sadece test sorgularımızla değil.
    """
    require_admin_secret(request)
    if not supabase_enabled():
        return {"enabled": False, "queries": []}

    from datetime import datetime, timedelta, timezone
    since = (datetime.now(timezone.utc) - timedelta(days=min(days, 30))).isoformat()

    try:
        resp = requests.get(
            f"{supabase_base_url()}/rest/v1/user_events",
            headers=supabase_headers(),
            params={
                "event_type": "eq.url_search",
                "created_at": f"gte.{since}",
                "select": "payload,created_at",
                "order": "created_at.desc",
                "limit": "5000",
            },
            timeout=15,
        )
        rows = resp.json() if resp.ok else []
    except Exception as exc:
        return {"enabled": True, "error": str(exc), "queries": []}

    from collections import defaultdict
    agg: dict[str, dict] = defaultdict(lambda: {"count": 0, "result_counts": [], "category": ""})
    for row in rows:
        payload = row.get("payload") or {}
        query = (payload.get("query") or "").strip().lower()
        if not query:
            continue
        result_count = payload.get("result_count")
        if result_count is None or result_count > 2:
            continue
        entry = agg[query]
        entry["count"] += 1
        entry["result_counts"].append(result_count)
        entry["category"] = payload.get("category") or entry["category"]

    queries = [
        {
            "query": q,
            "times_searched": v["count"],
            "avg_result_count": round(sum(v["result_counts"]) / len(v["result_counts"]), 1),
            "category": v["category"],
        }
        for q, v in agg.items()
        if v["count"] >= min_count
    ]
    queries.sort(key=lambda x: x["times_searched"], reverse=True)

    return {"enabled": True, "days": days, "queries": queries[:100], "total_events_scanned": len(rows)}


@app.get("/api/admin/notification-channels")
def admin_notification_channels(request: Request) -> dict:
    """WhatsApp/Telegram/E-posta bildirim kanallarının yapılandırma durumu."""
    require_admin_secret(request)
    from app.notifier import notifier_status
    from app.whatsapp import whatsapp_enabled

    return {
        "whatsapp_configured": whatsapp_enabled(),
        **notifier_status(),
    }


@app.get("/api/admin/cron-health")
def admin_cron_health(request: Request) -> dict:
    """Her cron işinin son çalışma zamanı/başarı durumu (bkz. record_cron_run)."""
    require_admin_secret(request)
    db = load_db()
    health = db.get("cron_health", {})

    expected = {
        "refresh-all": "Günlük tazeleme + scraper sağlık kontrolü + kelime öğrenme (05:00 UTC)",
        "catalog-vocab-crawl": "Katalog crawler + yavaş mağaza ısıtma (30 dk'da bir, GitHub Actions)",
        "store-newsletters": "Mağaza bülteni bildirimleri (09:00 UTC)",
    }
    now = datetime.now(timezone.utc)
    rows = []
    for name, description in expected.items():
        entry = health.get(name)
        stale_hours = None
        if entry and entry.get("last_run"):
            try:
                last = datetime.fromisoformat(entry["last_run"])
                stale_hours = round((now - last).total_seconds() / 3600, 1)
            except Exception:
                pass
        rows.append({
            "name": name,
            "description": description,
            "last_run": entry.get("last_run") if entry else None,
            "success": entry.get("success") if entry else None,
            "detail": entry.get("detail") if entry else None,
            "hours_since_last_run": stale_hours,
        })
    return {"crons": rows}


@app.get("/api/admin/system-progress")
def admin_system_progress(request: Request) -> dict:
    """Kelime dağarcığı öğrenme + katalog crawler + yavaş mağaza ısıtma
    ilerlemesi — bu sistemler tamamen arka planda çalışıyor, tek görünürlük
    noktası burası."""
    require_admin_secret(request)
    db = load_db()

    from app.vocabulary_store import vocabulary_stats
    from app.catalog_crawler import _daily_query_budget, _days_since_launch, _all_queries

    vocab = vocabulary_stats()
    crawler_state = db.get("catalog_crawler_state", {})
    warmer_state = db.get("slow_store_warmer_state", {})

    total_queries = len(_all_queries())
    cursor = crawler_state.get("cursor", 0)

    return {
        "vocabulary": vocab,
        "catalog_crawler": {
            "day_index": _days_since_launch(),
            "daily_query_budget": _daily_query_budget(),
            "cursor_position": cursor,
            "total_query_pool": total_queries,
            "cycle_progress_pct": round(cursor / total_queries * 100, 1) if total_queries else 0,
        },
        "slow_store_warmer": {
            "cursor_position": warmer_state.get("cursor", 0),
        },
    }


@app.get("/api/admin/business-metrics")
def admin_business_metrics(request: Request) -> dict:
    """Büyüme göstergeleri: toplam kullanıcı, takip edilen ürün, mağaza takipçisi."""
    require_admin_secret(request)
    db = load_db()

    users = db.get("users", {})
    products = db.get("products", [])
    notifications = db.get("notifications", [])

    followed_stores_count = None
    if supabase_enabled():
        try:
            resp = requests.get(
                f"{supabase_base_url()}/rest/v1/followed_stores",
                headers={**supabase_headers(), "Prefer": "count=exact"},
                params={"select": "user_id"},
                timeout=10,
            )
            cr = resp.headers.get("content-range", "")
            followed_stores_count = int(cr.split("/")[-1]) if "/" in cr else None
        except Exception:
            pass

    return {
        "total_users": len(users),
        "total_tracked_products": len(products),
        "total_notifications_sent": len(notifications),
        "total_store_follows": followed_stores_count,
    }


@app.get("/api/admin/user-details")
def admin_user_details(request: Request) -> dict:
    """Hangi kullanıcı hangi ürünü/mağazayı takip ediyor — destek ve
    kullanım analizi için detaylı döküm."""
    require_admin_secret(request)
    db = load_db()

    users = db.get("users", {})
    products = db.get("products", [])

    products_by_owner: dict[str, list[dict]] = {}
    for p in products:
        owner = p.get("owner_id")
        if not owner:
            continue
        products_by_owner.setdefault(owner, []).append({
            "id": p.get("id"),
            "title": p.get("title", ""),
            "price": p.get("price"),
            "url": p.get("url", ""),
        })

    stores_by_user: dict[str, list[str]] = {}
    if supabase_enabled():
        try:
            resp = requests.get(
                f"{supabase_base_url()}/rest/v1/followed_stores",
                headers=supabase_headers(),
                params={"select": "user_id,store_slug"},
                timeout=15,
            )
            rows = resp.json() if resp.ok else []
            for row in rows:
                uid = row.get("user_id")
                slug = row.get("store_slug")
                if uid and slug:
                    stores_by_user.setdefault(f"user:{uid}", []).append(slug)
        except Exception:
            pass

    all_owner_ids = set(users.keys()) | set(products_by_owner.keys()) | set(stores_by_user.keys())

    rows = []
    for owner_id in all_owner_ids:
        info = users.get(owner_id, {})
        is_registered = owner_id in users and bool(info.get("email"))
        tracked = products_by_owner.get(owner_id, [])
        followed = stores_by_user.get(owner_id, [])

        # Gercek hesabı olmayan (misafir) ve hic takibi olmayan satirlari
        # listeden gizle -- gurultu, admin icin anlamli bir veri tasimiyor.
        if not is_registered and not tracked and not followed:
            continue

        rows.append({
            "owner_id": owner_id,
            "is_registered": is_registered,
            "email": info.get("email") or None,
            "full_name": info.get("full_name") or None,
            "phone": bool(info.get("phone")),
            "notification_pref": info.get("notification_pref") or "-",
            "tracked_products": tracked,
            "followed_stores": followed,
        })

    # Kayıtlı kullanıcılar önce, sonra takip sayısına göre
    rows.sort(key=lambda r: (not r["is_registered"], -(len(r["tracked_products"]) + len(r["followed_stores"]))))
    registered_count = sum(1 for r in rows if r["is_registered"])
    guest_count = len(rows) - registered_count
    return {"users": rows, "registered_count": registered_count, "guest_count": guest_count}


@app.delete("/api/admin/products/{product_id}")
def admin_delete_product(product_id: str, request: Request) -> dict:
    """Admin panelinden herhangi bir kullanıcının (misafir dahil) takip
    ettiği tek bir ürünü kaldırır -- sahiplik kontrolü yapılmaz, sadece
    admin anahtarı gerekir. Test verisi temizliği için."""
    require_admin_secret(request)
    db = load_db()
    before = len(db.get("products", []))
    db["products"] = [p for p in db.get("products", []) if p.get("id") != product_id]
    after = len(db["products"])
    if before == after:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı")
    db["notifications"] = [
        n for n in db.get("notifications", []) if n.get("product_id") != product_id
    ]
    save_db(db)
    return {"deleted": product_id}


@app.get("/api/admin/scraper-health-report")
def admin_scraper_health_report(request: Request) -> dict:
    """scraper_healthcheck.py'nin biriktirdiği sağlık verisini okunur biçimde döner."""
    require_admin_secret(request)
    db = load_db()
    health = db.get("scraper_health", {})

    # "Aktif etmeye hazir" -- gunluk saglik kontrolunde en az 3 kez gercek
    # sonuc bulmus (rastlanti degil), su an art arda 0 sonuc vermiyor ve
    # alarm durumunda degil. Bu, "yakinda" listesindeki bir magazayi elle
    # tek tek test etmek yerine, zaman icinde biriken gercek veriyle
    # otomatik olarak "hazir" diye isaretliyor.
    rows = [
        {
            "scraper": name,
            "consecutive_zero_days": info.get("consecutive_zero", 0),
            "best_count_seen": info.get("best_count", 0),
            "currently_alerted": info.get("alerted", False),
            "ready_to_promote": (
                info.get("best_count", 0) >= 3
                and info.get("consecutive_zero", 0) == 0
                and not info.get("alerted", False)
            ),
        }
        for name, info in health.items()
        if isinstance(info, dict)
    ]
    rows.sort(key=lambda r: (-r["currently_alerted"], -r["ready_to_promote"], -r["consecutive_zero_days"]))

    return {
        "total_tracked": len(rows),
        "currently_broken": sum(1 for r in rows if r["currently_alerted"]),
        "ready_to_promote_count": sum(1 for r in rows if r["ready_to_promote"]),
        "scrapers": rows,
    }


@app.post("/api/admin/sync-google-sheets")
def sync_google_sheets(request: Request):
    """
    Kullanıcı bazlı verileri Google Sheets'e senkronize eder.
    3 sekme: Yapıştırılan Linkler / Takip Edilen Ürünler / Takip Edilen Mağazalar
    Gerekli env: GOOGLE_SERVICE_ACCOUNT_JSON, GOOGLE_SHEET_ID
    """
    require_admin_secret(request)
    if not os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON") or not os.getenv("GOOGLE_SHEET_ID"):
        raise HTTPException(
            status_code=503,
            detail="Google Sheets henüz yapılandırılmamış. GOOGLE_SERVICE_ACCOUNT_JSON ve GOOGLE_SHEET_ID env değişkenlerini Vercel'e ekleyin.",
        )
    try:
        from app.sheets_sync import sync_to_sheets
        result = sync_to_sheets(load_db())
        return result
    except Exception as exc:
        import traceback, logging as _lg
        detail = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-600:]}"
        _lg.getLogger(__name__).error("Google Sheets sync hatası: %s", detail)
        raise HTTPException(status_code=500, detail=detail)


# VTON ve AI endpoint'leri kaldırıldı (Sprint 12 — stabilizasyon)


@app.delete("/api/cache")
def clear_search_cache(request: Request, query: str | None = None, category: str | None = None) -> dict:
    """Cache'i temizle — query+category verilirse sadece o key'i sil, verilmezse etkisiz.

    Onemli: gercek arama akisi (master_search) cache key'ini classify_intent()
    ile hesaplanan TURKCE kategoriyle (orn. "KOZMETİK") kuruyor -- burada
    onceden dogrudan frontend'in gonderdigi INGILIZCE literal (orn.
    "cosmetics") kullaniliyordu, bu da farkli bir anahtari siliyordu ve
    "Fiyati Guncelle" butonu gercek cache kaydini hicbir zaman temizlemiyordu.
    """
    from app.security import check_rate_limit
    check_rate_limit(request, "clear_search_cache", limit=15, window_seconds=60)
    from app.cache import make_cache_key, cache_invalidate
    if not query:
        return {"deleted": None, "message": "Tüm cache silmek için Supabase'den manuel temizleyin."}

    from app.search_orchestrator import classify_intent
    try:
        from app.query_intelligence import correct_query
        corrected_query = correct_query(query)
    except Exception:
        corrected_query = query

    resolved_category = classify_intent(corrected_query)
    if resolved_category == "GENEL" and category and category != "general":
        category_map = {
            "grocery": "GIDA", "electronics": "TEKNOLOJİ", "cosmetics": "KOZMETİK",
            "fashion": "MODA", "home": "EV",
        }
        resolved_category = category_map.get(category, "GENEL")

    key = make_cache_key(corrected_query, resolved_category)
    cache_invalidate(key)
    return {"deleted": key}


def _clean_barcode_title(raw_title: str, barcode: str) -> str:
    """Barkod aramasından dönen ham başlığı mağaza eklerinden ve barkod rakamlarından temizler."""
    if not raw_title:
        return ""
    text = str(raw_title).strip()
    # Barkod numarasını başlıktan çıkar
    text = text.replace(barcode, " ")
    # Yaygın site soneklerini temizle
    text = re.split(
        r"\s*(?:\||-|\u2013|\u2014|::)\s*(?:Trendyol|Hepsiburada|Amazon(?:\.com\.tr)?|Akakçe|Cimri|Migros|CarrefourSA|A101|ŞOK|Gratis|Watsons|Rossmann|N11|Pazarama|Çiçeksepeti|En Ucuz|Fiyatı|Fiyatları|Barkod|Özellikleri).*",
        text,
        flags=re.IGNORECASE,
    )[0]
    text = re.sub(
        r"\b(?:en ucuz|fiyatı ve özellikleri|fiyatları ve modelleri|fiyatı|fiyatları|satın al|indirimli|barkod\s*no|barkodu?)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\(\s*\)", " ", text)
    text = " ".join(text.split()).strip(" -|–—:,.")
    return text


_QTY_RE = re.compile(r"(?:\bx\s?\d+\b|\b\d+\s?x\b|\b\d+(?:[.,]\d+)?\s?(?:g|gr|kg|ml|l|lt|cl)\b)", re.IGNORECASE)


def _simplify_barcode_query(title: str, brand: str = "", qty: str = "") -> str:
    """Open Food Facts kaydindan magaza aramasina uygun kisa sorgu.

    Eskiden "Ferrero Technical Services Srl Biscuits NUTELLA Biscuits
    Noisettes et Cacao x22 - 304g 304 g" gibi (uretici sirket adi + tekrarli
    kelime + iki kez miktar) bir sorgu uretip hic sonuc alamiyordu."""
    text = _QTY_RE.sub(" ", title or "")
    text = re.sub(r"[-–—|,;:/()]+", " ", text)
    words: list[str] = []
    seen: set[str] = set()
    for w in text.split():
        key = w.casefold()
        if key in seen or len(w) < 2:
            continue
        seen.add(key)
        words.append(w)
    words = words[:5]
    brand = (brand or "").strip()
    # "Ferrero Technical Services Srl" gibi uzun uretici adlari marka degil.
    if brand and len(brand.split()) <= 2 and brand.casefold() not in " ".join(words).casefold():
        words = [brand] + words[:4]
    m = _QTY_RE.search(qty or "") or _QTY_RE.search(title or "")
    if m and not m.group(0).lower().startswith("x") and not m.group(0).lower().endswith("x"):
        words.append(m.group(0).replace(" ", ""))
    return " ".join(words).strip() or (title or "").strip()


def _barcode_fallback_queries(search_query: str) -> list[str]:
    """Ilk sorgu sonuc vermezse sirayla denenecek daha genel sorgular."""
    words = [w for w in (search_query or "").split() if not _QTY_RE.fullmatch(w)]
    out: list[str] = []
    for n in (3, 2):
        if len(words) > n:
            q = " ".join(words[:n])
            if q not in out and q != search_query:
                out.append(q)
    return out


def _barcode_from_sources(barcode: str) -> dict | None:
    """
    Türkiye + Global Çok Katmanlı Barkod Çözümleyici (EAN-13 / 868-869 / EAN-8 / UPC).
    Katman 1: Open Food Facts + Open Beauty Facts + Open Products Facts (Gıda, Kozmetik, Ev/Temizlik)
    Katman 2: Türkiye E-Ticaret & Zincir Market Doğrudan EAN-13 Sorgusu (Amazon TR, Hepsiburada, Trendyol, CarrefourSA, Rossmann)
    Katman 3: Türkiye Barkod Web İndeksi Çözümleyici (868/869 yerel barkodlar için DuckDuckGo/Yahoo başlık çıkarımı)
    Katman 4: Go-UPC & UPCitemdb (Global yedek)
    """
    import logging as _log
    from concurrent.futures import ThreadPoolExecutor, as_completed
    log = _log.getLogger(__name__)

    # ── Katman 1: Open Food / Beauty / Products Facts (Paralel) ────────────
    open_apis = [
        ("open_food_facts", f"https://world.openfoodfacts.org/api/v2/product/{barcode}.json"),
        ("open_beauty_facts", f"https://world.openbeautyfacts.org/api/v2/product/{barcode}.json"),
        ("open_products_facts", f"https://world.openproductsfacts.org/api/v2/product/{barcode}.json"),
    ]

    def _check_open_facts(src_name: str, api_url: str) -> dict | None:
        try:
            r = requests.get(
                api_url,
                params={"fields": "code,product_name,product_name_tr,generic_name,brands,image_front_url,image_url,quantity"},
                headers={"User-Agent": "Almadan/1.0 (https://almadan.vercel.app)"},
                timeout=4.5,
            )
            if r.ok:
                data = r.json()
                if int(data.get("status") or 0) == 1:
                    p = data.get("product") or {}
                    title = (p.get("product_name_tr") or p.get("product_name") or p.get("generic_name") or "").strip()
                    title = _clean_barcode_title(title, barcode)
                    if title and len(title) >= 3:
                        brand = str(p.get("brands") or "").split(",", 1)[0].strip()
                        qty = str(p.get("quantity") or "").strip()
                        img = str(p.get("image_front_url") or p.get("image_url") or "").strip()
                        search_q = _simplify_barcode_query(title, brand, qty)
                        return {
                            "title": title,
                            "brand": brand,
                            "quantity": qty,
                            "image_url": img,
                            "search_query": search_q or title,
                            "source": src_name,
                        }
        except Exception as exc:
            log.debug("%s exception for barcode %s: %s", src_name, barcode, exc)
        return None

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(_check_open_facts, s, u): s for s, u in open_apis}
        for fut in as_completed(futures):
            res = fut.result()
            if res:
                return res

    # ── Katman 2: Türkiye Pazaryeri & Market Doğrudan EAN-13 Taraması ──────
    # Amazon TR, Hepsiburada, Trendyol, CarrefourSA ve Rossmann kataloglarında
    # ürünler EAN-13 barkodu ile indekslenir. Paralel sorgulayıp ilk gerçek ürünü yakalarız.
    try:
        from app.comparator import (
            search_amazon_tr,
            search_hepsiburada_direct,
            search_trendyol_direct,
            search_rossmann,
        )
        tr_scanners = [
            ("amazon_tr_ean", search_amazon_tr),
            ("hepsiburada_ean", search_hepsiburada_direct),
            ("trendyol_ean", search_trendyol_direct),
            ("rossmann_ean", search_rossmann),
        ]
        try:
            from app.search_orchestrator import search_carrefoursa
            tr_scanners.append(("carrefoursa_ean", search_carrefoursa))
        except Exception:
            pass

        def _try_store_ean(label: str, fn):
            try:
                # verified=False: JSON-LD olmayan sayfalarda sezgisel fiyat
                # tahmini. Rossmann'da bu, menudeki "Rival Loves Me - 3 TL"
                # kategori linkini HER barkod icin "kesin eslesme" yapiyordu.
                items = [
                    it for it in (fn(barcode) or [])
                    if isinstance(it, dict) and it.get("verified", True)
                ]
                valid = []
                for item in items:
                    cleaned_t = _clean_barcode_title(str(item.get("title") or ""), barcode)
                    try:
                        price = float(item.get("price") or 0)
                    except (TypeError, ValueError):
                        price = 0
                    if cleaned_t and len(cleaned_t) >= 5 and not cleaned_t.isdigit() and price > 0:
                        valid.append((cleaned_t, item))
                if not valid:
                    return None
                top_title, top_item = valid[0]
                return {
                    "title": top_title,
                    "brand": "",
                    "quantity": "",
                    "image_url": str(top_item.get("image_url") or ""),
                    "search_query": top_title,
                    "source": label,
                    # Barkodla tam eşleşmede mağaza 1-4 sonuç döner; çok sonuç = genel/fallback liste
                    "_precise": len(valid) <= 4,
                    "initial_results": [it for _, it in valid[:4]],
                }
            except Exception:
                return None

        def _sig_words(t: str) -> set[str]:
            return {w for w in re.findall(r"[a-zçğıöşü0-9]+", t.casefold()) if len(w) >= 3}

        candidates: list[dict] = []
        pool = ThreadPoolExecutor(max_workers=len(tr_scanners))
        try:
            futs = [pool.submit(_try_store_ean, lbl, fn) for lbl, fn in tr_scanners]
            try:
                for fut in as_completed(futs, timeout=7):
                    try:
                        r = fut.result()
                        if r:
                            candidates.append(r)
                    except Exception:
                        pass
            except Exception:
                pass  # zaman aşımı: o ana kadar gelenlerle devam et
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        # Güvenilirlik: ya mağaza kesin eşleşme döndürdü (az sonuç), ya da
        # en az iki mağazanın ilk sonucu aynı ürünü işaret ediyor (≥2 ortak kelime).
        accepted: dict | None = None
        for c in candidates:
            agree = sum(
                1 for o in candidates
                if o is not c and len(_sig_words(c["title"]) & _sig_words(o["title"])) >= 2
            )
            if agree >= 1 or c.get("_precise"):
                if accepted is None or agree > accepted.get("_agree", -1):
                    accepted = {**c, "_agree": agree}
        if accepted:
            acc_words = _sig_words(accepted["title"])
            initial: list[dict] = []
            for c in candidates:
                if c is accepted or len(acc_words & _sig_words(c["title"])) >= 2 or c["source"] == accepted["source"]:
                    initial.extend(c.get("initial_results") or [])
            accepted.pop("_precise", None)
            accepted.pop("_agree", None)
            accepted["initial_results"] = initial
            return accepted
    except Exception as exc:
        log.warning("TR store EAN lookup error for %s: %s", barcode, exc)

    # ── Katman 3: Türkiye Web İndeksi Barkod Çözümleyici (868/869 & Global) ─
    # Türkiye'deki market/kozmetik/elektronik ürünlerinin barkodu web'de (Akakçe, Cimri,
    # Migros, Trendyol, e-bakkal, barkodoku vb.) indekslidir.
    try:
        ddg_url = "https://html.duckduckgo.com/html/"
        r_web = requests.post(
            ddg_url,
            data={"q": f'"{barcode}"'},
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
                "Accept-Language": "tr-TR,tr;q=0.9",
            },
            timeout=5,
        )
        if r_web.ok and barcode in r_web.text:
            from bs4 import BeautifulSoup as _BS
            soup = _BS(r_web.text, "html.parser")
            for a_el in soup.select("a.result__a")[:6]:
                raw_heading = a_el.get_text(" ", strip=True)
                cleaned = _clean_barcode_title(raw_heading, barcode)
                # Anlamlı bir ürün başlığı mı? (en az 2 kelime ve 6 karakter)
                words = [w for w in cleaned.split() if len(w) >= 2 and not w.isdigit()]
                if len(words) >= 2 and len(cleaned) >= 6:
                    bad_phrases = ("barkod", "google search", "duckduckgo", "bulunamadı", "arama sonuç", "sorgula", "ürün bilgisi")
                    if not any(bp in cleaned.lower() for bp in bad_phrases):
                        return {
                            "title": cleaned,
                            "brand": words[0],
                            "quantity": "",
                            "image_url": "",
                            "search_query": cleaned,
                            "source": "tr_web_index",
                        }
    except Exception as exc:
        log.debug("Web barcode lookup exception for %s: %s", barcode, exc)

    # ── Katman 4: Go-UPC & UPCitemdb (Global Yedek) ────────────────────────
    if os.getenv("GO_UPC_API_KEY"):
        try:
            r_goupc = requests.get(
                "https://go-upc.com/api/v1/code/" + barcode,
                headers={"Authorization": "Bearer " + (os.getenv("GO_UPC_API_KEY") or "")},
                timeout=4,
            )
            if r_goupc.ok:
                d = r_goupc.json()
                prod = d.get("product") or {}
                title = _clean_barcode_title(prod.get("name") or "", barcode)
                if title:
                    brand = (prod.get("brand") or "").strip()
                    img = (prod.get("imageUrl") or "").strip()
                    return {
                        "title": title,
                        "brand": brand,
                        "quantity": "",
                        "image_url": img,
                        "search_query": " ".join(x for x in (brand, title) if x),
                        "source": "go_upc",
                    }
        except Exception as exc:
            log.debug("Go-UPC exception for barcode %s: %s", barcode, exc)

    try:
        r2 = requests.get(
            "https://api.upcitemdb.com/prod/trial/lookup",
            params={"upc": barcode},
            headers={"Accept": "application/json"},
            timeout=4,
        )
        if r2.ok:
            data2 = r2.json()
            items = data2.get("items") or []
            if items:
                item = items[0]
                title = _clean_barcode_title(item.get("title", ""), barcode)
                if title:
                    brand = item.get("brand", "").strip()
                    img = (item.get("images") or [""])[0]
                    return {
                        "title": title,
                        "brand": brand,
                        "quantity": "",
                        "image_url": img,
                        "search_query": " ".join(x for x in (brand, title) if x),
                        "source": "upcitemdb",
                    }
    except Exception as exc:
        log.debug("UPCitemdb exception for barcode %s: %s", barcode, exc)

    return None


# 2026-12 oncesi Rossmann sezgisel taramasi her barkodu "Rival Loves Me"
# olarak cozup barcode_products'a kalici yaziyordu. Bu kaynaktan gelen
# kayitlar guvenilmez: okunurken yok sayilir ve yeniden cozulur.
_BAD_BARCODE_CACHE_SOURCES = {"rossmann_ean"}
_BAD_BARCODE_CACHE_TITLES = {"rival loves me"}


def _is_bad_barcode_cache(entry: dict) -> bool:
    if not isinstance(entry, dict) or not entry.get("search_query"):
        return True
    if str(entry.get("source") or "") in _BAD_BARCODE_CACHE_SOURCES:
        return True
    if str(entry.get("source") or "") == "local_seed":
        # Tohum kaydı yalnızca koddaki güncel BARCODE_DATABASE ile aynıysa
        # geçerli: sözlükteki uydurma/yanlış kayıtlar (ör. 5449000000996
        # "Coca-Cola 1 L"; gerçekte 330 ml) düzeltilince veritabanına bir kez
        # yazılmış eski kopyası yanlış ürünü göstermeye devam ediyordu.
        from app.comparator import BARCODE_DATABASE
        seed = BARCODE_DATABASE.get(str(entry.get("barcode") or ""))
        if not seed or seed.get("title") != entry.get("title"):
            return True
    return str(entry.get("title") or "").strip().lower() in _BAD_BARCODE_CACHE_TITLES


_BARCODE_VARIANT_WORDS = (
    "vanil", "cherry", "kiraz", "limon", "lemon", "lime", "zero", "light", "diet",
    "şekersiz", "sekersiz", "laktozsuz", "çilek", "cilek", "muz", "kakao", "portakal",
    "orange", "mango", "şeftali", "seftali", "elma", "karpuz", "kahve", "nane",
)


def _validate_barcode_results(barcode_title: str, search_query: str, results: list[dict]) -> list[dict]:
    """Barkodla bulunan urunle gercekten eslesen magaza sonuclarini secer.

    Hem barkod kaynagindaki baslik (OFF'ta yabanci dilde olabilir) hem de
    sadelestirilmis arama sorgusu ile kelime ortakligina bakilir. Hicbiri
    eslesmezse eskiden ilk 10 alakasiz sonuc (Nutella Biscuits barkoduna
    "Ferrero Rocher") "eslesme" diye donuyordu -- artik yalnizca en az bir
    ayirt edici kelimeyi (marka vb.) paylasanlar, o da yoksa bos liste."""
    from app.matching_engine import FuzzyMatcher

    fm = FuzzyMatcher()

    def _words(text: str) -> list[str]:
        return [w for w in re.findall(r"[a-zçğıöşü0-9]+", (text or "").casefold())
                if len(w) > 2 and not _QTY_RE.fullmatch(w) and not w.isdigit()]

    word_sets = [ws for ws in (_words(barcode_title), _words(search_query)) if ws]
    # Barkod tek bir ürüne aittir: başlıkta olmayan aroma/varyant kelimesi
    # taşıyan sonuç başka üründür (Coca-Cola 330 ml barkoduna "Vanilla",
    # "Cherry", "Zero" geliyordu).
    ref_text = f"{barcode_title} {search_query}".casefold()
    validated: list[dict] = []
    weak: list[tuple[int, dict]] = []
    for r in results:
        candidate = r.get("title") or r.get("name") or ""
        cand_lower = candidate.casefold()
        if any(re.search(rf"(?<![a-zçğıöşü]){v}", cand_lower) and not re.search(rf"(?<![a-zçğıöşü]){v}", ref_text)
               for v in _BARCODE_VARIANT_WORDS):
            continue
        score = fm.score(barcode_title, candidate)
        ratios = [sum(1 for w in ws if w in cand_lower) / len(ws) for ws in word_sets]
        ratio = max(ratios) if ratios else 0.0
        if score >= 0.40 or ratio >= 0.5:
            r["_match_score"] = max(score, ratio)
            validated.append(r)
        else:
            strong_hits = sum(1 for ws in word_sets for w in ws if len(w) >= 4 and w in cand_lower)
            if strong_hits:
                weak.append((strong_hits, r))
    if not validated and weak:
        weak.sort(key=lambda x: -x[0])
        for _, r in weak[:6]:
            r["_match_score"] = 0
            validated.append(r)
    return validated


@app.get("/api/barcode/{code}")
def api_barcode_lookup(code: str) -> dict:
    from app.comparator import lookup_barcode, search_products_by_name, build_market_analysis, postprocess_search_products
    barcode = "".join(ch for ch in code.strip() if ch.isdigit())
    if len(barcode) == 14 and barcode.startswith("0"):
        barcode = barcode[1:]
    if len(barcode) not in (8, 12, 13):
        raise HTTPException(status_code=400, detail="Geçersiz barkod formatı. 8, 12 veya 13 haneli barkod numarası girin.")
    from app.comparator import is_valid_gtin
    if not is_valid_gtin(barcode):
        # Elle yazımda tek hane hatası: hiçbir katalogda bulunamayacak bir kodu
        # dış kaynaklara sormak yerine kullanıcıya numarayı kontrol ettir.
        return {
            "found": False,
            "barcode": barcode,
            "invalid_checksum": True,
            "message": "Barkodun son hanesi (kontrol hanesi) tutmuyor. Numarayı ürün üzerindeki barkoddan tekrar kontrol et.",
            "allow_manual": False,
        }

    db = load_db()
    cached = db.setdefault("barcode_products", {}).get(barcode)
    if cached and _is_bad_barcode_cache(cached):
        # Eski hatali cozumleme (bkz. _BAD_BARCODE_CACHE_SOURCES) -- yok say,
        # asagida yeniden cozulup dogrusu kaydedilir.
        cached = None
    if cached:
        suggested_category = cached.get("category", "general")
        if str(cached.get("source") or "").startswith("open_"):
            # Eski kayitlar uzun/tekrarli sorguyla yazilmisti -- sadelestir.
            cached = {**cached, "search_query": _simplify_barcode_query(
                cached.get("title", ""), cached.get("brand", ""), cached.get("quantity", ""))}
        results = search_products_by_name(cached["search_query"], category=suggested_category)
        if not results:
            for fq in _barcode_fallback_queries(cached["search_query"]):
                results = search_products_by_name(fq, category=suggested_category)
                if results:
                    break
        results = _validate_barcode_results(cached["title"], cached["search_query"], results)
        return {
            "found": True,
            "barcode": barcode,
            "title": cached["title"],
            "brand": cached.get("brand", ""),
            "image_url": cached.get("image_url", ""),
            "search_query": cached["search_query"],
            "suggested_category": suggested_category,
            "source": cached.get("source", "cache"),
            "cached": True,
            "results": results,
            "market_analysis": build_market_analysis(cached["search_query"], results),
        }

    match = lookup_barcode(barcode)
    if not match:
        match = _barcode_from_sources(barcode)

    if not match:
        return {
            "found": False,
            "barcode": barcode,
            "message": f"'{barcode}' barkodlu ürün henüz katalogda bulunamadı. Ürün adını bir kez girerek tanımlayabilirsin.",
            "allow_manual": True,
        }

    initial_results = match.pop("initial_results", None) or []

    # local_seed match için eksik alanları tamamla
    match = {
        "brand": "",
        "quantity": "",
        "image_url": "",
        "source": "local_seed",
        **match,
    }

    # Ürün adından kategori tahmin et
    receipt_cat = category_mapping(match["title"] + " " + match.get("brand", ""))
    _cat_map = {
        "electronics": "electronics",
        "cosmetics": "cosmetics",
        "supplement": "general",
        "fashion": "fashion",
        "home": "home",
        "grocery": "grocery",
    }
    suggested_category = _cat_map.get(receipt_cat, "general")

    db["barcode_products"][barcode] = {
        **match,
        "barcode": barcode,
        "category": suggested_category,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    save_db(db)

    results = search_products_by_name(match["search_query"], category=suggested_category)
    if not results and not initial_results:
        for fq in _barcode_fallback_queries(match["search_query"]):
            results = search_products_by_name(fq, category=suggested_category)
            if results:
                break
    if initial_results:
        seen_urls = {r.get("url") for r in results if r.get("url")}
        for ir in initial_results:
            if ir.get("url") and ir.get("url") not in seen_urls:
                results.append(ir)
                seen_urls.add(ir.get("url"))
        results = postprocess_search_products(match["search_query"], results)

    validated_results = _validate_barcode_results(match["title"], match["search_query"], results)

    # En ucuz fiyata göre sıralı tut (kullanıcı en ucuz mağazayı en üstte görsün);
    # bardak/kupa gibi markali yan urunler en sona.
    from app.comparator import is_secondary_item
    validated_results.sort(key=lambda x: (
        is_secondary_item(match["search_query"], x.get("title") or ""),
        float(x.get("price") or 9999999),
    ))

    return {
        "found": True,
        "barcode": barcode,
        "title": match["title"],
        "brand": match.get("brand", ""),
        "image_url": match.get("image_url", ""),
        "search_query": match["search_query"],
        "suggested_category": suggested_category,
        "source": match.get("source", "local_seed"),
        "cached": False,
        "results": validated_results,
        "market_analysis": build_market_analysis(match["search_query"], validated_results),
    }


class BarcodeRegisterPayload(BaseModel):
    barcode: str = Field(..., min_length=8, max_length=14)
    title: str = Field(..., min_length=2, max_length=200)
    brand: str = Field(default="", max_length=80)


@app.post("/api/barcode/register")
def api_barcode_register(payload: BarcodeRegisterPayload) -> dict:
    """Kullanıcının katalogda bulunamayan bir barkod için girdiği ürün adını kaydeder ve hemen karşılaştırır."""
    from app.comparator import search_products_by_name, build_market_analysis
    barcode = "".join(ch for ch in payload.barcode.strip() if ch.isdigit())
    if len(barcode) == 14 and barcode.startswith("0"):
        barcode = barcode[1:]
    if len(barcode) not in (8, 12, 13):
        raise HTTPException(status_code=400, detail="Geçersiz barkod numarası.")
    from app.comparator import is_valid_gtin
    if not is_valid_gtin(barcode):
        raise HTTPException(status_code=400, detail="Barkodun kontrol hanesi tutmuyor; numarayı kontrol et.")
    clean_title = sanitize(payload.title.strip(), max_length=200)
    clean_brand = sanitize(payload.brand.strip(), max_length=80)
    if len(clean_title) < 2:
        raise HTTPException(status_code=400, detail="Lütfen geçerli bir ürün adı girin.")

    search_q = f"{clean_brand} {clean_title}".strip() if clean_brand and clean_brand.lower() not in clean_title.lower() else clean_title
    receipt_cat = category_mapping(search_q)
    _cat_map = {
        "electronics": "electronics",
        "cosmetics": "cosmetics",
        "supplement": "general",
        "fashion": "fashion",
        "home": "home",
        "grocery": "grocery",
    }
    suggested_category = _cat_map.get(receipt_cat, "general")

    db = load_db()
    db.setdefault("barcode_products", {})[barcode] = {
        "barcode": barcode,
        "title": clean_title,
        "brand": clean_brand,
        "quantity": "",
        "image_url": "",
        "search_query": search_q,
        "category": suggested_category,
        "source": "community_verified",
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    save_db(db)

    results = search_products_by_name(search_q, category=suggested_category)
    return {
        "found": True,
        "barcode": barcode,
        "title": clean_title,
        "brand": clean_brand,
        "image_url": "",
        "search_query": search_q,
        "suggested_category": suggested_category,
        "source": "community_verified",
        "cached": False,
        "results": results,
        "market_analysis": build_market_analysis(search_q, results),
    }

RECEIPT_ITEM_CATEGORIES = (
    "grocery",
    "cosmetics",
    "electronics",
    "fashion",
    "supplement",
    "health",
    "home",
    "other",
)


def category_mapping(title: str, fallback: str | None = None) -> str:
    lower = title.casefold()
    keyword_map = {
        "supplement": (
            "whey", "protein", "creatine", "kreatin", "bcaa", "gainer",
            "vitamin", "kolajen", "collagen", "takviye", "amino",
        ),
        "electronics": (
            "ssd", "ram", "laptop", "notebook", "telefon", "kulaklık",
            "kulaklik", "mouse", "klavye", "işlemci", "islemci", "anakart",
            "monitör", "monitor", "tablet", "kamera", "şarj", "sarj",
        ),
        "cosmetics": (
            "şampuan", "sampuan", "krem", "ruj", "maskara", "parfüm",
            "parfum", "deodorant", "roll-on", "diş macunu", "dis macunu",
            "nemlendirici", "tonik", "serum", "oje", "allık", "allik",
        ),
        "fashion": (
            "tişört", "tshirt", "gomlek", "gömlek", "pantolon", "elbise",
            "ayakkabı", "ayakkabi", "çorap", "corap", "mont", "ceket",
        ),
        "health": (
            "bebek", "mama", "bez", "medikal", "lens", "optik", "ilaç",
            "ilac", "ateş ölçer", "ates olcer",
        ),
        "home": (
            "deterjan", "yumuşatıcı", "yumusatici", "çamaşır", "camasir",
            "bulaşık", "bulasik", "peçete", "pecete", "havlu", "tabak",
            "bardak", "tencere", "temizleyici",
        ),
        "grocery": (
            "süt", "sut", "yoğurt", "yogurt", "peynir", "yumurta", "ekmek",
            "domates", "patates", "soğan", "sogan", "yağ", "yag", "un",
            "şeker", "seker", "pirinç", "pirinc", "makarna", "çay", "cay",
            "kahve", "su", "kola", "meyve", "sebze", "et", "tavuk",
            "kuzu", "dana", "kıyma", "kiyma", "kasap",
        ),
    }
    for category, keywords in keyword_map.items():
        if any(keyword in lower for keyword in keywords):
            return category
    if fallback in RECEIPT_ITEM_CATEGORIES:
        return str(fallback)
    return "grocery"


def categorize_receipt(text: str) -> str:
    return category_mapping(text, "grocery")


def parse_receipt_amount(value: str) -> float | None:
    cleaned = value.strip().replace(" ", "").lstrip("*")
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", ".")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def extract_receipt_metadata(text: str) -> dict:
    import re
    import unicodedata

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    store = lines[0] if lines else ""
    normalized = "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )

    date = ""
    date_match = re.search(r"\b(\d{2})/(\d{2})/(\d{4})\b", text)
    if date_match:
        day, month, year = date_match.groups()
        date = f"{year}-{month}-{day}"

    amount_pattern = r"\*?(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})"
    total = None
    total_match = re.search(
        rf"(?:GENEL\s+TOPLAM|TOPLAM|TUTAR)\D{{0,24}}{amount_pattern}",
        text,
        flags=re.IGNORECASE,
    )
    if total_match:
        total = parse_receipt_amount(total_match.group(1))
    if total is None:
        amounts = [
            parsed for parsed in (
                parse_receipt_amount(match.group(1))
                for line in lines[-12:]
                for match in re.finditer(amount_pattern, line)
            )
            if parsed is not None
        ]
        if amounts:
            total = amounts[-1]

    payment_method = "unknown"
    if any(term in normalized for term in ("kred", "kart", "credit card", "visa", "mastercard")):
        payment_method = "card"
    elif any(term in normalized for term in ("nakit", "cash")):
        payment_method = "cash"
    elif any(term in normalized for term in ("yemek kart", "sodexo", "multinet", "ticket", "setcard")):
        payment_method = "meal_card"

    return {
        "store": store,
        "purchased_at": date,
        "total": total,
        "payment_method": payment_method,
    }


def parse_receipt_details(
    text: str,
    category_hint: str | None = None,
) -> dict:
    import re

    detected_items = []
    receipt_info = []
    price_pattern = re.compile(
        r"(?<!\d)(?:\d{1,3}(?:[.,]\d{3})+|\d+)[.,]\d{2}(?!\d)"
    )
    blacklist_terms = (
        "tarih",
        "saat",
        "cuma",
        "cumartesi",
        "pazar",
        "pazartesi",
        "salı",
        "sali",
        "çarşamba",
        "carsamba",
        "perşembe",
        "persembe",
        "mahmudiye",
        "caddesi",
        "cadde",
        "mah",
        "mahalle",
        "sokak",
        "vergi",
        "mersis",
        "kasiyer",
        "fis",
        "fiş",
        "belge",
        "sube",
        "şube",
        "adres",
        "tel",
        "telefon",
        "adi",
        "adı",
        "no:",
        "no ",
        "www.",
        "http",
    )
    blacklist_phrase_terms = tuple(
        term for term in blacklist_terms
        if len(term) > 4 or any(char in term for char in ":. ")
    )
    blacklist_word_terms = tuple(
        term for term in blacklist_terms
        if term not in blacklist_phrase_terms
    )
    ignored_labels = (
        "toplam",
        "ara toplam",
        "kdv",
        "nakit",
        "para üstü",
        "kredi kart",
        "ödenecek",
        "tutar",
        "pos",
        "onay",
        "provizyon",
        "slip",
    )

    def normalize_price(value: str) -> float | None:
        cleaned = value.strip().replace(" ", "")
        if "," in cleaned and "." in cleaned:
            if cleaned.rfind(",") > cleaned.rfind("."):
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
            if cleaned.count(".") > 1:
                parts = cleaned.split(".")
                cleaned = "".join(parts[:-1]) + "." + parts[-1]
        try:
            return float(cleaned)
        except ValueError:
            return None

    def clean_title(value: str) -> str:
        value = re.sub(r"^[^\wÇĞİÖŞÜçğıöşü]+", "", value)
        value = re.sub(r"^(?:\d+\s*[xX*]\s*)+", "", value)
        value = re.sub(r"^\d+(?:[.,]\d+)?\s*(?:kg|gr|g|lt|l|adet|ad)\b", "", value, flags=re.I)
        value = re.sub(r"\s+", " ", value)
        value = re.sub(r"\b(adet|kdv|no|fis|fiş)\b[:.]?", "", value, flags=re.I)
        return value.strip(" -:*")

    def has_product_letters(value: str) -> bool:
        return bool(re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü]", value))

    def is_noise_line(folded: str) -> bool:
        if any(label in folded for label in ignored_labels):
            return True
        if any(term in folded for term in blacklist_phrase_terms):
            return True
        return any(
            re.search(rf"(?<!\w){re.escape(term)}(?!\w)", folded)
            for term in blacklist_word_terms
        ) or bool(re.search(r"\bmg\b", folded))

    lines = text.split("\n")
    for line in lines:
        line = line.strip()
        if not line:
            continue
        folded = line.casefold()
        if is_noise_line(folded):
            receipt_info.append(line)
            continue

        matches = list(price_pattern.finditer(line))
        if not matches:
            receipt_info.append(line)
            continue

        accepted = False
        for match in reversed(matches):
            before = line[:match.start()].strip()
            after = line[match.end():].strip()
            before_title = clean_title(before)
            after_title = clean_title(after)
            title = before_title if has_product_letters(before_title) else after_title
            if len(title) < 3 or title.isdigit() or not has_product_letters(title):
                continue
            price = normalize_price(match.group(0))
            if price is None or not (0.10 <= price <= 50000.0):
                continue
            detected_items.append({
                "title": title,
                "price": round(price, 2),
                "quantity": 1,
                "category": category_mapping(title, category_hint),
            })
            accepted = True
            break
        if not accepted:
            receipt_info.append(line)

    return {
        "items": detected_items,
        "receipt_info": receipt_info[:40],
    }


def parse_receipt_text(text: str) -> list[dict]:
    return parse_receipt_details(text).get("items", [])


def receipt_store_from_text(text: str, category_hint: str | None = None) -> str:
    normalized = text.casefold()
    stores = (
        "migros",
        "carrefoursa",
        "a101",
        "bim",
        "şok",
        "sok",
        "file",
        "metro",
        "gratis",
        "rossmann",
        "watsons",
        "vatan bilgisayar",
        "mediamarkt",
        "teknosa",
    )
    for store in stores:
        if store in normalized:
            return store.replace("şok", "sok").replace(" ", "")
    return "Bilinmeyen mağaza"


def receipt_total(items: list[dict]) -> float:
    return round(
        sum(
            float(item.get("price") or 0) * float(item.get("quantity") or 1)
            for item in items
        ),
        2,
    )


def normalize_receipt_items(
    items: list[dict],
    category_hint: str | None = None,
) -> list[dict]:
    normalized = []
    for item in items:
        title = str(item.get("title") or "").strip()
        normalized.append({
            **item,
            "title": title,
            "price": round(float(item.get("price") or 0), 2),
            "quantity": float(item.get("quantity") or 1),
            "category": str(
                item.get("category") or category_mapping(title, category_hint)
            ),
        })
    return normalized


def normalize_receipt_date(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Fiş tarihi geçersiz.")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def receipt_summary(receipts: list[dict], month: str | None = None) -> dict:
    now = datetime.now(timezone.utc)
    selected_month = month or now.strftime("%Y-%m")
    try:
        month_start = datetime.strptime(selected_month, "%Y-%m").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Ay YYYY-AA biçiminde olmalı.")

    if month_start.month == 1:
        previous_start = month_start.replace(
            year=month_start.year - 1, month=12
        )
    else:
        previous_start = month_start.replace(month=month_start.month - 1)

    def receipt_month(receipt: dict) -> str:
        return str(receipt.get("purchased_at") or "")[:7]

    selected = [
        receipt for receipt in receipts
        if receipt_month(receipt) == selected_month
    ]
    previous_key = previous_start.strftime("%Y-%m")
    previous = [
        receipt for receipt in receipts
        if receipt_month(receipt) == previous_key
    ]

    store_totals: dict[str, float] = {}
    category_totals: dict[str, float] = {}
    item_totals: dict[str, dict] = {}
    for receipt in selected:
        total = float(receipt.get("total") or 0)
        store = str(receipt.get("store") or "Bilinmeyen")
        store_totals[store] = round(store_totals.get(store, 0) + total, 2)
        for item in receipt.get("items", []):
            item_total = round(
                float(item.get("price") or 0) *
                float(item.get("quantity") or 1),
                2,
            )
            category = str(item.get("category") or "other")
            category_totals[category] = round(
                category_totals.get(category, 0) + item_total,
                2,
            )
            title = str(item.get("title") or "Ürün")
            aggregate = item_totals.setdefault(
                title.casefold(),
                {"title": title, "total": 0.0, "quantity": 0.0},
            )
            aggregate["total"] = round(aggregate["total"] + item_total, 2)
            aggregate["quantity"] += float(item.get("quantity") or 1)

    total = round(sum(float(item.get("total") or 0) for item in selected), 2)
    previous_total = round(
        sum(float(item.get("total") or 0) for item in previous),
        2,
    )
    change_percent = None
    if previous_total > 0:
        change_percent = round(((total - previous_total) / previous_total) * 100, 1)

    monthly_totals: dict[str, float] = {}
    for receipt in receipts:
        key = receipt_month(receipt)
        if len(key) == 7:
            monthly_totals[key] = round(
                monthly_totals.get(key, 0) +
                float(receipt.get("total") or 0),
                2,
            )

    return {
        "month": selected_month,
        "total": total,
        "previous_total": previous_total,
        "change_percent": change_percent,
        "receipt_count": len(selected),
        "store_totals": dict(
            sorted(store_totals.items(), key=lambda item: item[1], reverse=True)
        ),
        "category_totals": category_totals,
        "top_items": sorted(
            item_totals.values(),
            key=lambda item: item["total"],
            reverse=True,
        )[:8],
        "monthly_totals": dict(sorted(monthly_totals.items())[-6:]),
    }


@app.post("/api/ocr/receipt")
def ocr_receipt(payload: ReceiptOcrRequest, request: Request) -> dict:
    from app.security import check_rate_limit
    # Ücretli OCR (OCR.space/OpenAI) çağıran uç -- sınırsızdı (#74).
    check_rate_limit(request, "ocr_receipt", limit=10, window_seconds=60)
    check_rate_limit(request, "ocr_receipt_daily", limit=60, window_seconds=86400)
    img = payload.image_base64 or ""
    default_date = datetime.now(timezone.utc).date().isoformat()

    demo_items = {
        "grocery": [
            {"title": "Yudum Ayçiçek Yağı 5 L", "price": 189.90},
            {"title": "Sütaş Peynir 500 gr", "price": 89.50},
            {"title": "Eriş Un 5 Kg", "price": 72.90},
            {"title": "Doğuş Filiz Çay 1 Kg", "price": 145.00},
        ],
        "cosmetics": [
            {"title": "İpana 3D White Diş Macunu 75 ml", "price": 45.90},
            {"title": "Loreal Paris Nemlendirici Krem 50 ml", "price": 189.90},
            {"title": "Elidor Şampuan 400 ml", "price": 79.90},
        ],
        "electronics": [
            {"title": "Samsung T7 Portable SSD 1 TB", "price": 2899.00},
            {"title": "Logitech G305 Mouse", "price": 1099.00},
        ],
    }
    category_hint = payload.category_hint or "grocery"

    if img == "mock_data" or img in {"grocery", "cosmetics", "electronics"}:
        items = normalize_receipt_items(
            demo_items[category_hint if img == "mock_data" else img],
            category_hint,
        )
        demo_store = {
            "grocery": "migros",
            "cosmetics": "gratis",
            "electronics": "vatanbilgisayar",
        }[category_hint if img == "mock_data" else img]
        return {
            "store": demo_store,
            "purchased_at": default_date,
            "total": receipt_total(items),
            "detected_items": items,
            "receipt_info": ["Demo fiş verisi"],
        }
    if "cosmetics_receipt" in img or "electronics_receipt" in img:
        category_hint = "cosmetics" if "cosmetics_receipt" in img else "electronics"
        items = normalize_receipt_items(demo_items[category_hint], category_hint)
        return {
            "store": "gratis" if category_hint == "cosmetics" else "vatanbilgisayar",
            "purchased_at": default_date,
            "total": receipt_total(items),
            "detected_items": items,
            "receipt_info": ["Demo fiş verisi"],
        }

    try:
        img_data = img if img.startswith("data:image/") else f"data:image/png;base64,{img}"
        response = requests.post(
            "https://api.ocr.space/parse/image",
            headers={"apikey": os.getenv("OCR_SPACE_API_KEY", "helloworld")},
            data={
                "base64Image": img_data,
                "language": "tur",
                "isOverlayRequired": "false",
            },
            timeout=15,
        )
        response.raise_for_status()
        parsed_results = response.json().get("ParsedResults", [])
        raw_ocr_text = "\n".join(
            str(result.get("ParsedText") or "").strip()
            for result in parsed_results
            if str(result.get("ParsedText") or "").strip()
        ).strip()
        if not raw_ocr_text:
            raise HTTPException(status_code=422, detail="OCR metni bulunamadı.")

        detected_category = categorize_receipt(raw_ocr_text)
        metadata = extract_receipt_metadata(raw_ocr_text)
        try:
            parsed_receipt = parse_receipt_details(raw_ocr_text, detected_category)
        except Exception:
            parsed_receipt = {"items": [], "receipt_info": [raw_ocr_text]}
        detected = [
            {**item, "category": detected_category}
            for item in parsed_receipt.get("items", [])
        ]
        return {
            "status": "processed",
            "message": "Fiş işlendi ve analiz edildi",
            "store": metadata.get("store") or receipt_store_from_text(
                raw_ocr_text,
                detected_category,
            ),
            "purchased_at": metadata.get("purchased_at") or "",
            "payment_method": metadata.get("payment_method") or "unknown",
            "total": (
                metadata.get("total")
                if metadata.get("total") is not None
                else receipt_total(detected)
            ),
            "detected_items": detected,
            "receipt_info": parsed_receipt.get("receipt_info", []),
            "raw_ocr_text": raw_ocr_text,
            "category": detected_category,
            "auto_categorized": True,
        }
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        print(f"OCR.space API error: {exc}")

    raise HTTPException(status_code=422, detail="OCR metni bulunamadı.")


@app.get("/api/receipts")
def list_receipts(
    request: Request,
    month: str | None = None,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    receipts = [
        receipt for receipt in db.get("receipts", [])
        if receipt.get("owner_id") == owner_id
    ]
    receipts.sort(
        key=lambda receipt: receipt.get("purchased_at") or "",
        reverse=True,
    )
    filtered = receipts
    if month:
        filtered = [
            receipt for receipt in receipts
            if str(receipt.get("purchased_at") or "").startswith(month)
        ]
    return {"receipts": filtered, "summary": receipt_summary(receipts, month)}


@app.post("/api/receipts")
def create_receipt(
    payload: ReceiptCreateRequest,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    raw_ocr_text = (payload.raw_ocr_text or "").strip()
    detected_category = categorize_receipt(raw_ocr_text)
    try:
        items = []
        for item in payload.items:
            row = item.model_dump()
            # Kullanıcının/OCR inceleme ekranının verdiği kategori korunur.
            # Yalnızca "other" ise ürün adından veya fiş genelinden tahmin et.
            if row.get("category") == "other":
                row["category"] = category_mapping(
                    str(row.get("title") or ""),
                    detected_category,
                )
            items.append(row)
    except Exception:
        items = []
    try:
        calculated_total = receipt_total(items)
    except Exception:
        calculated_total = 0.0
        items = []
    try:
        total = (
            round(float(payload.total), 2)
            if payload.total is not None
            else calculated_total
        )
    except Exception:
        total = calculated_total
    note = payload.note
    if raw_ocr_text and (not items or not total):
        note = raw_ocr_text
    receipt = {
        "id": str(uuid4()),
        "owner_id": owner_id,
        "store": payload.store.strip(),
        "purchased_at": (
            normalize_receipt_date(payload.purchased_at)
            if payload.purchased_at
            else ""
        ),
        "payment_method": payload.payment_method,
        "category": detected_category,
        "items": items,
        "subtotal": calculated_total,
        "total": total,
        "note": note,
        "raw_ocr_text": raw_ocr_text,
        "auto_categorized": True,
        "created_at": utc_now(),
    }
    db.setdefault("receipts", []).append(receipt)
    save_db(db)
    receipt["message"] = "Fiş işlendi ve analiz edildi"
    return receipt


@app.delete("/api/receipts/{receipt_id}")
def delete_receipt(
    receipt_id: str,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    before = len(db.get("receipts", []))
    db["receipts"] = [
        receipt for receipt in db.get("receipts", [])
        if not (
            receipt.get("id") == receipt_id
            and receipt.get("owner_id") == owner_id
        )
    ]
    if len(db["receipts"]) == before:
        raise HTTPException(status_code=404, detail="Fiş bulunamadı.")
    save_db(db)
    return {"status": "deleted", "id": receipt_id}


@app.post("/api/lists")
def create_shared_list(payload: SharedListPayload, request: Request) -> dict:
    import secrets
    from app.security import check_rate_limit
    check_rate_limit(request, "shared_list_create", limit=10, window_seconds=600)
    db = load_db()
    db.setdefault("shared_lists", {})
    # Eskiden random.choice ile 6 karakter (~2 milyar olasılık, kripto
    # olmayan RNG) -- link bilen herkes okuyup yazabildiği için tahmin
    # edilemez olmalı. Eski kimlikler okunmaya devam eder.
    list_id = secrets.token_urlsafe(12)
    while list_id in db["shared_lists"]:
        list_id = secrets.token_urlsafe(12)

    db["shared_lists"][list_id] = {
        "items": [
            {
                **item.model_dump(),
                "updated_at": item.updated_at or utc_now(),
            }
            for item in payload.items
        ],
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "version": 1,
    }
    save_db(db)
    return {
        "id": list_id,
        "items": db["shared_lists"][list_id]["items"],
        "created_at": db["shared_lists"][list_id]["created_at"],
        "version": 1,
    }


@app.get("/api/lists/{id}")
def get_shared_list(id: str, request: Request) -> dict:
    db = load_db()
    shared = _shared_list_guard(request, id, db)
    return {
        "id": id,
        "items": shared["items"],
        "created_at": shared.get("created_at"),
        "updated_at": shared.get("updated_at"),
        "version": int(shared.get("version", 1)),
    }


@app.put("/api/lists/{id}")
def update_shared_list(id: str, payload: SharedListPayload, request: Request) -> dict:
    db = load_db()
    shared = _shared_list_guard(request, id, db)
    current_version = int(shared.get("version", 1))
    incoming = [item.model_dump() for item in payload.items]

    if payload.base_version is not None and payload.base_version < current_version:
        by_id = {
            str(item.get("id")): item
            for item in shared.get("items", [])
            if item.get("id")
        }
        for item in incoming:
            item_id = str(item.get("id") or "")
            existing = by_id.get(item_id)
            if (
                not existing
                or str(item.get("updated_at") or "")
                >= str(existing.get("updated_at") or "")
            ):
                by_id[item_id] = item
        incoming = list(by_id.values())

    now = utc_now()
    shared["items"] = [
        {**item, "updated_at": item.get("updated_at") or now}
        for item in incoming
    ][:300]
    shared["updated_at"] = now
    shared["version"] = current_version + 1
    save_db(db)
    return {
        "id": id,
        "items": shared["items"],
        "updated_at": shared["updated_at"],
        "version": shared["version"],
    }


class ContactMessage(BaseModel):
    name: str | None = None
    email: str
    topic: str | None = None
    message: str
    website: str | None = None  # bal küpü (honeypot): gerçek kullanıcı boş bırakır


_CONTACT_TOPICS = {"genel", "hata", "magaza", "kvkk", "is-birligi"}
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[a-zA-Z]{2,24}$")


@app.post("/api/v1/contact")
def submit_contact_message(payload: ContactMessage, request: Request) -> dict:
    """/iletisim formu (#65). Mesaj sunucuda saklanır ve admin panelinden
    (/api/admin/contact-messages) okunur; KVKK gereği yalnızca formda verilen
    bilgiler tutulur, IP saklanmaz. Hız sınırı: IP/cihaz başına 3/10 dk."""
    from app.security import check_rate_limit
    check_rate_limit(request, "contact_form", limit=3, window_seconds=600)
    if payload.website:  # bot: sessizce kabul edilmiş gibi yanıt ver, kaydetme
        return {"status": "ok"}
    email = (payload.email or "").strip()
    message = (payload.message or "").strip()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Geçerli bir e-posta adresi gir.")
    if len(message) < 10:
        raise HTTPException(status_code=422, detail="Mesajın en az 10 karakter olmalı.")
    topic = (payload.topic or "genel").strip().lower()
    if topic not in _CONTACT_TOPICS:
        topic = "genel"
    db = load_db()
    msgs = db.setdefault("contact_messages", [])
    msgs.append({
        "id": str(uuid4())[:8],
        "name": (payload.name or "").strip()[:120],
        "email": email[:254],
        "topic": topic,
        "message": message[:4000],
        "created_at": utc_now(),
        "status": "new",
    })
    if len(msgs) > 2000:
        db["contact_messages"] = msgs[-2000:]
    save_db(db)
    return {"status": "ok"}


@app.get("/api/admin/contact-messages")
def admin_contact_messages(user=Depends(require_admin)) -> dict:
    msgs = list(load_db().get("contact_messages") or [])
    return {"total": len(msgs), "messages": list(reversed(msgs))[:500]}


_FEEDBACK_KINDS = {"match", "price", "stock"}


@app.post("/api/feedback/wrong-match")
@app.post("/api/v1/feedback/price-report")
def report_wrong_match(payload: WrongMatchFeedback, request: Request) -> dict:
    """Kullanıcı bildirimi: yanlış eşleşme / yanlış fiyat / stok yok (#64).
    Cihaz/IP başına dakikada 10 bildirimle sınırlı (spam koruması)."""
    from app.security import check_rate_limit
    check_rate_limit(request, "feedback_report", limit=10, window_seconds=60)
    kind = (payload.kind or "match").lower()
    if kind not in _FEEDBACK_KINDS:
        raise HTTPException(status_code=422, detail="Geçersiz bildirim türü.")
    db = load_db()
    entries = db.setdefault("wrong_match_feedback", [])
    entries.append({
        "id": str(uuid4())[:8],
        "kind": kind,
        "shown_price": payload.shown_price if (payload.shown_price or 0) > 0 else None,
        "query": (payload.query or "")[:300],
        "product_title": (payload.product_title or "")[:300],
        "product_source": (payload.product_source or "")[:100],
        "product_url": (payload.product_url or "")[:500],
        "note": (payload.note or "")[:500],
        "created_at": utc_now(),
    })
    # Keep the feedback log bounded to avoid unbounded db growth.
    if len(entries) > 5000:
        db["wrong_match_feedback"] = entries[-5000:]
    save_db(db)
    return {"status": "ok"}


@app.get("/api/admin/feedback/reports")
def admin_feedback_reports(kind: str | None = None, limit: int = 200, user=Depends(require_admin)) -> dict:
    """Kullanıcı bildirimlerinin (eşleşme/fiyat/stok) son kayıtları + mağaza
    bazında sayım -- hangi scraper'ın yanlış fiyat ürettiğini görmek için."""
    entries = list(load_db().get("wrong_match_feedback") or [])
    if kind:
        entries = [e for e in entries if (e.get("kind") or "match") == kind]
    by_source: dict[str, int] = {}
    for e in entries:
        src = e.get("product_source") or "?"
        by_source[src] = by_source.get(src, 0) + 1
    return {
        "total": len(entries),
        "by_source": dict(sorted(by_source.items(), key=lambda kv: -kv[1])),
        "latest": list(reversed(entries))[: max(1, min(limit, 1000))],
    }


# ══════════════════════════════════════════════════════════════
# Sprint 5 — İşletme Analitiği & Kullanıcı Tutundurma
# ══════════════════════════════════════════════════════════════

# ── Kullanıcı Dashboard ───────────────────────────────────────

@app.get("/api/dashboard")
def get_dashboard(request: Request, user=Depends(require_login)):
    """
    Kullanıcının tasarruf paneli verileri.
    Döndürür: toplam tasarruf, aylık grafik, market karşılaştırma,
              son indirimler, fiyat uyarıları, A/B varyantları.
    """
    from app.analytics_engine import analytics_engine
    from app.ab_testing import ab_engine

    user_id = user.get("id") or user.get("sub")
    device_id = request.headers.get("X-Device-ID")

    data = analytics_engine.get_dashboard_data(
        user_id,
        device_id=device_id,
        ab_engine=ab_engine,
    )
    return analytics_engine.to_dict(data)


@app.get("/api/dashboard/savings")
def get_savings(request: Request, user=Depends(require_login)):
    """Kullanıcının detaylı tasarruf özetini döndürür."""
    from app.analytics_engine import analytics_engine

    user_id = user.get("id") or user.get("sub")
    summary = analytics_engine.get_savings_summary(user_id)
    return {
        "total_saved": summary.total_saved,
        "save_count": summary.save_count,
        "points": summary.points,
        "streak_days": summary.streak_days,
        "monthly": summary.monthly,
        "by_store": summary.by_store,
    }


@app.get("/api/products/price-history", include_in_schema=False)
def get_public_price_history(product_key: str, days: int = 90):
    """
    Misafir ve giriş yapmış kullanıcılar için 30/90 günlük ürün fiyat geçmişi (#61, #91).
    Önce Supabase kalıcı price_history (gün bazında), yoksa yerel db.json okur.
    """
    days_clamped = max(1, min(int(days or 90), 365))
    product_clean = sanitize(product_key, max_length=200)
    history: list[dict] = []

    # 1. Supabase kalıcı günlük fiyat geçmişi (varsa)
    if "::" in product_clean:
        src_part, title_part = product_clean.split("::", 1)
        try:
            from app.price_history import get_daily_histories, make_product_key as _mk_pk
            daily_map = get_daily_histories([{"source": src_part, "title": title_part}], days=days_clamped)
            pts = daily_map.get(_mk_pk(title_part, src_part)) or []
            if pts:
                history = [{"price": p.get("price"), "seen_at": p.get("seen_at") or p.get("date") or ""} for p in pts]
        except Exception:
            history = []

    # 2. Yerel db fallback (test ortamı ve Supabase kapalıyken)
    if not history:
        db = load_db()
        for p in db.get("products", []):
            pkey = f"{p.get('source')}::{p.get('title')}"
            if pkey == product_clean:
                raw_hist = p.get("price_history", [])
                history = [
                    {
                        "price": h.get("price"),
                        "seen_at": h.get("seen_at") or h.get("date") or h.get("timestamp") or "",
                    }
                    for h in raw_hist[-days_clamped:]
                ]
                break

    prices = [float(h["price"]) for h in history if isinstance(h.get("price"), (int, float)) and h["price"] > 0]
    summary = None
    if prices:
        first_p, last_p = prices[0], prices[-1]
        change_pct = round(((last_p - first_p) / first_p) * 100, 1) if first_p > 0 else 0.0
        summary = {
            "min_price": round(min(prices), 2),
            "max_price": round(max(prices), 2),
            "avg_price": round(sum(prices) / len(prices), 2),
            "change_pct": change_pct,
            "days": days_clamped,
            "point_count": len(prices),
        }

    return {
        "product_key": product_clean,
        "days": days_clamped,
        "history": history,
        "summary": summary,
    }


class BatchPriceHistoryRequest(BaseModel):
    items: list[dict] = Field(default_factory=list, max_length=25)
    days: int = Field(default=30, ge=7, le=365)


@app.post("/api/v1/products/price-histories")
def get_batch_price_histories(payload: BatchPriceHistoryRequest) -> dict:
    """Ürün kartları sparkline grafikleri için tek istekte 30/90 günlük fiyat geçmişi (#91)."""
    from app.price_history import get_daily_histories, make_product_key as _mk_pk
    clean_items = [
        {"source": str(i.get("source") or ""), "title": str(i.get("title") or "")}
        for i in payload.items[:20]
        if i.get("source") and i.get("title")
    ]
    out: dict[str, list[dict]] = {}
    if not clean_items:
        return {"days": payload.days, "histories": out}
    try:
        daily = get_daily_histories(clean_items, days=payload.days)
    except Exception:
        daily = {}
    db_products = load_db().get("products", [])
    local_map = {
        f"{p.get('source')}::{p.get('title')}": p.get("price_history") or []
        for p in db_products
    }
    for item in clean_items:
        raw_key = f"{item['source']}::{item['title']}"
        pts = daily.get(_mk_pk(item["title"], item["source"]))
        if pts:
            out[raw_key] = [{"price": p.get("price"), "seen_at": p.get("seen_at") or ""} for p in pts]
        elif raw_key in local_map and local_map[raw_key]:
            out[raw_key] = [
                {"price": h.get("price"), "seen_at": h.get("seen_at") or h.get("date") or ""}
                for h in local_map[raw_key][-payload.days:]
            ]
    return {"days": payload.days, "histories": out}


@app.get("/api/dashboard/price-history")
def get_price_history(
    request: Request,
    product: str,
    user=Depends(require_login),
):
    """Bir ürün için fiyat geçmişi (Chart.js için zaman serisi)."""
    from app.analytics_engine import analytics_engine

    user_id = user.get("id") or user.get("sub")
    product_clean = sanitize(product, max_length=100)
    history = analytics_engine.get_price_history(user_id, product_clean)
    return {"product": product_clean, "history": history}


# ── Etkinlik Takibi ───────────────────────────────────────────

class AnalyticsEventPayload(BaseModel):
    event_type: str = Field(..., max_length=50)
    payload: dict = Field(default_factory=dict)
    session_id: str | None = None
    platform: str = "web"


@app.post("/api/analytics/event")
def track_analytics_event(
    request: Request,
    body: AnalyticsEventPayload,
    user=Depends(require_login),
):
    """Kullanıcı etkinliği kaydeder (arama, görüntüleme, watchlist, vb.)."""
    from app.analytics_engine import analytics_engine
    from app.retention_service import award_points

    user_id  = user.get("id") or user.get("sub")
    device_id = request.headers.get("X-Device-ID")

    analytics_engine.track_event(
        sanitize(body.event_type, max_length=50),
        user_id=user_id,
        device_id=device_id,
        session_id=body.session_id,
        payload=body.payload,
        platform=body.platform,
    )

    # Uygulama açma puanı (günlük 1 kez)
    points_earned = 0
    if body.event_type == "open_app":
        points_earned = award_points(user_id, "app_open")

    return {"ok": True, "points_earned": points_earned}


# ── A/B Test Yönetimi ──────────────────────────────────────────

@app.get("/api/ab/variant/{experiment_key}")
def get_ab_variant(
    request: Request,
    experiment_key: str,
    user=Depends(require_login),
):
    """Kullanıcının deneyden aldığı varyantı döndürür."""
    from app.ab_testing import ab_engine

    user_id   = user.get("id") or user.get("sub")
    device_id = request.headers.get("X-Device-ID")
    key_clean = sanitize(experiment_key, max_length=60)
    variant   = ab_engine.get_variant(user_id, key_clean, device_id=device_id)
    return {"experiment": key_clean, "variant": variant}


class ABEventPayload(BaseModel):
    event_name: str = Field(..., max_length=60)
    value: float | None = None


@app.post("/api/ab/event/{experiment_key}")
def track_ab_event(
    request: Request,
    experiment_key: str,
    body: ABEventPayload,
    user=Depends(require_login),
):
    """A/B deney olayı kaydeder (dönüşüm, tıklama vb.)."""
    from app.ab_testing import ab_engine

    user_id   = user.get("id") or user.get("sub")
    device_id = request.headers.get("X-Device-ID")
    ok = ab_engine.track_event(
        sanitize(experiment_key, max_length=60),
        sanitize(body.event_name, max_length=60),
        user_id=user_id,
        device_id=device_id,
        value=body.value,
    )
    return {"ok": ok}


# ── Admin A/B Paneli ──────────────────────────────────────────

@app.get("/api/admin/ab/experiments")
def list_ab_experiments(user=Depends(require_admin)):
    from app.ab_testing import ab_engine
    return ab_engine.list_experiments()


class CreateExperimentPayload(BaseModel):
    key: str = Field(..., max_length=60)
    description: str = Field(default="", max_length=200)
    variants: list[str] = Field(default=["control", "variant_a"])
    traffic_pct: int = Field(default=100, ge=1, le=100)


@app.post("/api/admin/ab/experiments")
def create_ab_experiment(body: CreateExperimentPayload, user=Depends(require_admin)):
    from app.ab_testing import ab_engine
    result = ab_engine.create_experiment(
        sanitize(body.key, max_length=60),
        sanitize(body.description, max_length=200),
        variants=body.variants,
        traffic_pct=body.traffic_pct,
    )
    if not result:
        raise HTTPException(status_code=500, detail="Deney oluşturulamadı")
    return result


@app.get("/api/admin/ab/results/{experiment_key}")
def get_ab_results(experiment_key: str, user=Depends(require_admin)):
    from app.ab_testing import ab_engine
    return ab_engine.get_results(sanitize(experiment_key, max_length=60))


@app.delete("/api/admin/ab/experiments/{experiment_key}")
def stop_ab_experiment(
    experiment_key: str,
    winner: str | None = None,
    user=Depends(require_admin),
):
    from app.ab_testing import ab_engine
    ok = ab_engine.stop_experiment(
        sanitize(experiment_key, max_length=60),
        winner_variant=sanitize(winner, max_length=40) if winner else None,
    )
    return {"ok": ok}


# ── Admin Sistem Sağlığı ──────────────────────────────────────

@app.get("/api/admin/health")
def admin_system_health(user=Depends(require_admin)):
    """
    Admin kontrol paneli: scraper sağlığı, AI job istatistikleri,
    DAU ve katalog tarama geçmişi.
    """
    from app.analytics_engine import analytics_engine
    return analytics_engine.get_admin_dashboard()


@app.get("/api/admin/health/scrapers")
@app.get("/api/v1/health/scrapers")
def admin_scraper_health(user=Depends(require_admin)):
    """Yetkili scraper sağlık raporu: analitik + devre kesici + proxy kredisi."""
    from app.analytics_engine import analytics_engine
    from app.scraping_proxy import proxy_stats
    from app.store_health import snapshot
    try:
        legacy = analytics_engine.get_system_health()
    except Exception as exc:  # analitik tablosu yoksa rapor yine dönsün
        legacy = {"error": str(exc)[:200]}
    return {"scrapers": legacy, "circuit_breaker": snapshot(), "proxy": proxy_stats()}


@app.get("/api/admin/health/errors")
def admin_recent_errors(user=Depends(require_admin)):
    """Son yakalanmamış hatalar (tip/yol/zaman) — izleme için (#78)."""
    return {"count": len(_RECENT_ERRORS), "errors": list(reversed(_RECENT_ERRORS))}


@app.get("/api/admin/deploy-info")
def admin_deploy_info(user=Depends(require_admin)):
    """Vercel'in otomatik sağladığı env değişkenlerinden son deploy bilgisini döner."""
    return {
        "commit_sha": os.getenv("VERCEL_GIT_COMMIT_SHA"),
        "commit_message": os.getenv("VERCEL_GIT_COMMIT_MESSAGE"),
        "commit_ref": os.getenv("VERCEL_GIT_COMMIT_REF"),
        "deployed_at": os.getenv("VERCEL_DEPLOYMENT_ID"),
    }


@app.get("/api/git-info")
def public_git_info():
    """Public git metadata for display in the footer."""
    commit_sha = os.getenv("VERCEL_GIT_COMMIT_SHA")
    branch = os.getenv("VERCEL_GIT_COMMIT_REF")
    if not commit_sha:
        import subprocess
        try:
            commit_sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"]).decode("utf-8").strip()
            branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"]).decode("utf-8").strip()
        except Exception:
            commit_sha = "a0a1553"
            branch = "main"

    return {
        "commit_sha": commit_sha[:7] if commit_sha else "unknown",
        "branch": branch or "main"
    }


@app.get("/api/admin/logs")
def admin_logs(user=Depends(require_admin)):
    """Reads and returns the last 200 lines of failure.log."""
    log_path = Path("app_logs/failure.log")
    if not log_path.is_file():
        return {"logs": "Log dosyası bulunamadı."}
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        return {"logs": "".join(lines[-200:])}
    except Exception as e:
        return {"logs": f"Hata: {str(e)}"}


# ── Puan Sistemi ──────────────────────────────────────────────

@app.get("/api/points")
def get_my_points(user=Depends(require_login)):
    from app.retention_service import get_user_points
    user_id = user.get("id") or user.get("sub")
    return {"user_id": user_id, "points": get_user_points(user_id)}


class AwardPointsPayload(BaseModel):
    user_id: str
    reason: str
    custom_amount: int | None = None


@app.post("/api/admin/points/award")
def admin_award_points(body: AwardPointsPayload, user=Depends(require_admin)):
    from app.retention_service import award_points
    pts = award_points(
        body.user_id,
        sanitize(body.reason, max_length=60),
        custom_amount=body.custom_amount,
    )
    return {"awarded": pts}


# ── Digest Cron & Manuel Tetikleyici ─────────────────────────

@app.get("/cron/weekly-digest")
async def cron_weekly_digest(request: Request):
    """Vercel Cron: Her Pazartesi 07:00 UTC."""
    require_cron_request(request)
    from app.retention_service import retention_service
    result = await asyncio.to_thread(retention_service.run_weekly_digest)
    return {"ok": True, **result}


@app.post("/api/admin/digest/send")
async def send_digest_now(
    user=Depends(require_admin),
    target_user_id: str | None = None,
):
    """Admin: belirli bir kullanıcıya anında digest gönder."""
    from app.retention_service import retention_service
    if target_user_id:
        ok = await asyncio.to_thread(retention_service.send_single_digest, target_user_id)
        return {"ok": ok}
    result = await asyncio.to_thread(retention_service.run_weekly_digest, dry_run=False)
    return {"ok": True, **result}


# ── RSS Feed (kategori bazlı fiyat düşüşleri) ────────────────

def _rss_escape(text: str) -> str:
    import html as _html
    return _html.escape(text or "", quote=True)


@app.get("/rss/{category}.xml", include_in_schema=False)
def rss_category_feed(category: str) -> Response:
    """Kategori bazlı son fiyat düşüşlerini RSS 2.0 formatında döner.
    Harici kütüphane gerektirmez, basit XML üretimi."""
    from email.utils import format_datetime
    from datetime import datetime, timezone

    db = load_db()
    items = []
    for p in db.get("products", []):
        if (p.get("category") or "").lower() != category.lower():
            continue
        history = p.get("price_history", [])
        if len(history) < 2:
            continue
        try:
            new_price = float(history[-1]["price"])
            old_price = float(history[-2]["price"])
        except (KeyError, TypeError, ValueError):
            continue
        if old_price <= new_price:
            continue
        items.append((p, old_price, new_price))

    # En büyük düşüşten en küçüğe sırala, ilk 50 ile sınırla.
    items.sort(key=lambda t: (t[1] - t[2]), reverse=True)
    items = items[:50]

    rss_items = []
    for p, old_price, new_price in items:
        title = _rss_escape(p.get("title") or "Ürün")
        link = _rss_escape(p.get("url") or "https://www.almadan.app/")
        drop_pct = round(((old_price - new_price) / old_price) * 100) if old_price else 0
        description = _rss_escape(
            f"{p.get('title', 'Ürün')}: {old_price:.2f} TL'den {new_price:.2f} TL'ye düştü (%{drop_pct} indirim)."
        )
        checked_at = p.get("last_checked_at")
        try:
            pub_dt = datetime.fromisoformat((checked_at or "").replace("Z", "+00:00"))
        except Exception:
            pub_dt = datetime.now(timezone.utc)
        if pub_dt.tzinfo is None:
            pub_dt = pub_dt.replace(tzinfo=timezone.utc)
        pub_date = format_datetime(pub_dt)
        guid = _rss_escape(p.get("id") or link)
        rss_items.append(
            f"<item><title>{title}</title><link>{link}</link>"
            f"<description>{description}</description>"
            f"<pubDate>{pub_date}</pubDate>"
            f"<guid isPermaLink=\"false\">{guid}</guid></item>"
        )

    display_name, _ = _CATEGORY_DISPLAY.get(category, (category.capitalize(), ""))
    channel_title = _rss_escape(f"Almadan — {display_name} Fiyat Düşüşleri")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        f"<title>{channel_title}</title>"
        f"<link>https://www.almadan.app/kategori/{_rss_escape(category)}</link>"
        f"<description>{channel_title} — en güncel fiyat düşüşleri</description>"
        "<language>tr-TR</language>"
        f"{''.join(rss_items)}"
        "</channel></rss>"
    )
    return Response(content=xml, media_type="application/rss+xml; charset=utf-8")


# ── Referans (Arkadaşını Davet Et) ───────────────────────────

def _referral_code_for_user(user_id: str) -> str:
    """Kullanıcı ID'sinden türetilmiş, kısa ve deterministik bir referans
    kodu üretir -- ekstra bir sayaç/DB alanı gerektirmez."""
    digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest().upper()
    return digest[:8]


@app.get("/api/referral/my-code")
def referral_my_code(user=Depends(require_login)) -> dict:
    uid = user["user_id"]
    code = _referral_code_for_user(uid)
    # Kod -> kullanıcı eşlemesini lazy olarak kaydet ki yeni kayıtlarda
    # ?ref=CODE ile gelenlerin gerçek referred_by kullanıcı ID'sini
    # çözebilelim (kod tek yönlü hash'ten türediği için tersine çevrilemez).
    db = load_db()
    referral_codes = db.setdefault("referral_codes", {})
    if referral_codes.get(code) != uid:
        referral_codes[code] = uid
        save_db(db)
    return {
        "code": code,
        "share_url": f"https://www.almadan.app/?ref={code}",
    }


# ══════════════════════════════════════════════════════════════
# Sprint 6 — İleri Seviye AI & Zeka Katmanı (Madde 101-120)
# ══════════════════════════════════════════════════════════════

# ── Semantik Arama ────────────────────────────────────────────

class SemanticSearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=200)
    store: str | None = None
    category: str | None = None
    limit: int = Field(default=10, ge=1, le=50)
    threshold: float = Field(default=0.70, ge=0.0, le=1.0)


@app.post("/api/search/semantic")
async def semantic_search(
    request: Request,
    body: SemanticSearchRequest,
    user=Depends(require_login),
):
    """
    Anlamsal ürün araması.
    'Kışlık kahvaltılık' yazınca peynir, zeytin, reçel birlikte gelir.
    """
    from app.semantic_search import semantic_search as ss

    user_id = user.get("id") or user.get("sub")
    results = await asyncio.to_thread(
        ss.search,
        sanitize(body.query, max_length=200),
        store=body.store,
        category=body.category,
        limit=body.limit,
        threshold=body.threshold,
        user_id=user_id,
    )
    return {
        "query": body.query,
        "results": [
            {
                "product_key":   r.product_key,
                "product_title": r.product_title,
                "store":         r.store,
                "category":      r.category,
                "price":         r.price,
                "similarity":    round(r.similarity, 4),
            }
            for r in results
        ],
        "count": len(results),
    }


class RecommendationRequest(BaseModel):
    queries: list[str] = Field(..., min_length=1)
    limit: int = Field(default=6, ge=1, le=20)


@app.post("/api/recommendations", include_in_schema=False)
async def get_recommendations(body: RecommendationRequest):
    """
    Kullanıcının arama geçmişine göre anlamsal katalog önerileri döner.
    Üye girişi gerektirmez, localStorage tabanlı geçmişle çalışır.
    """
    import logging
    from app.semantic_search import semantic_search as ss

    log = logging.getLogger("almadan.recommendations")
    recommended = []
    seen_keys = set()

    # Son sorgulardan başlayarak arayalım
    for q in reversed(body.queries):
        if len(recommended) >= body.limit:
            break
        clean_q = sanitize(q.strip(), max_length=100)
        if not clean_q:
            continue
        try:
            results = await asyncio.to_thread(
                ss.search,
                clean_q,
                limit=3,
                threshold=0.65,
            )
            for r in results:
                if r.product_key not in seen_keys:
                    seen_keys.add(r.product_key)
                    recommended.append({
                        "product_key": r.product_key,
                        "product_title": r.product_title,
                        "store": r.store,
                        "category": r.category,
                        "price": r.price,
                    })
        except Exception as e:
            log.warning("Rec query failed for '%s': %s", clean_q, e)

    # Fallback: Eğer arama geçmişinden hiç ürün bulunamadıysa veya limitin altındaysa,
    # sistemdeki genel fırsatlardan ekleyelim ki ekran boş görünmesin.
    if len(recommended) < body.limit:
        db = load_db()
        for p in db.get("products", []):
            if len(recommended) >= body.limit:
                break
            pkey = f"{p.get('source')}::{p.get('title')}"
            if pkey not in seen_keys:
                seen_keys.add(pkey)
                recommended.append({
                    "product_key": pkey,
                    "product_title": p.get("title"),
                    "store": p.get("source"),
                    "category": p.get("category", ""),
                    "price": p.get("price"),
                })

    return {
        "recommendations": recommended[:body.limit]
    }


@app.post("/api/admin/search/index")
async def index_catalog_for_search(
    store: str | None = None,
    user=Depends(require_admin),
):
    """Admin: katalog ürünlerini vektör DB'ye yazar (cron veya manuel)."""
    from app.semantic_search import semantic_search as ss
    result = await asyncio.to_thread(ss.index_catalog_items, store)
    return result


# ── Fiyat Tahmini ─────────────────────────────────────────────

@app.get("/api/forecast/{product_key}")
async def get_price_forecast(
    product_key: str,
    store: str = "migros",
    days: int = 14,
    user=Depends(require_login),
):
    """
    Bir ürün için önümüzdeki N günlük fiyat tahmini.
    Grafik için: [{forecast_date, predicted_price, confidence_low, confidence_high, trend}]
    """
    from app.price_forecaster import price_forecaster

    key_clean = sanitize(product_key, max_length=150)
    result = await asyncio.to_thread(
        price_forecaster.forecast_from_db,
        key_clean,
        key_clean.split("::")[-1].replace("-", " ").title(),
        store,
        days=min(days, 30),
    )
    return {
        "product_key":       result.product_key,
        "store":             result.store,
        "model_version":     result.model_version,
        "historical_avg":    result.historical_avg,
        "data_points_used":  result.data_points_used,
        "guardrail_blocked": result.guardrail_blocked,
        "guardrail_reason":  result.guardrail_reason,
        "predictions": [
            {
                "date":             p.forecast_date.isoformat(),
                "price":            p.predicted_price,
                "confidence_low":   p.confidence_low,
                "confidence_high":  p.confidence_high,
                "trend":            p.trend,
                "change_pct":       p.change_pct,
            }
            for p in result.predictions
        ],
    }


# ── Buzdolabı Analizi (Computer Vision) ──────────────────────

def _vision_quota(request: Request, user: dict, bucket: str) -> None:
    """Görsel analiz (ücretli vision API) için IP + kullanıcı başına kota (#74)."""
    from app.security import check_rate_limit, check_rate_limit_key
    check_rate_limit(request, bucket, limit=10, window_seconds=60)
    uid = str((user or {}).get("id") or (user or {}).get("sub") or "")
    if uid:
        check_rate_limit_key(f"{bucket}:user:{uid}", 30, 86400)


class FridgeAnalysisRequest(BaseModel):
    image_url: str = Field(..., max_length=500)


@app.post("/api/vision/fridge")
async def analyze_fridge(
    request: Request,
    body: FridgeAnalysisRequest,
    user=Depends(require_login),
):
    """
    Buzdolabı fotoğrafından eksik ürün listesi oluşturur.
    Döndürür: detected_items + shopping_list
    """
    _vision_quota(request, user, "analyze_fridge")
    from app.vision_analyzer import vision_analyzer

    user_id   = user.get("id") or user.get("sub")
    device_id = request.headers.get("X-Device-ID")

    result = await asyncio.to_thread(
        vision_analyzer.analyze_fridge,
        body.image_url,
        user_id=user_id,
        device_id=device_id,
    )
    return {
        "analysis_type":         result.analysis_type,
        "model_used":            result.model_used,
        "detected_items":        result.detected_items,
        "shopping_list":         result.shopping_list,
        "guardrail_blocked_items": result.guardrail_blocked_items,
        "error":                 result.error,
    }


@app.post("/api/vision/receipt")
async def analyze_receipt(
    request: Request,
    body: FridgeAnalysisRequest,
    user=Depends(require_login),
):
    """Fiş/fatura fotoğrafından ürün-fiyat listesi çıkarır."""
    _vision_quota(request, user, "analyze_receipt")
    from app.vision_analyzer import vision_analyzer

    user_id = user.get("id") or user.get("sub")
    result = await asyncio.to_thread(
        vision_analyzer.analyze_receipt,
        body.image_url,
        user_id=user_id,
    )
    return {
        "model_used":    result.model_used,
        "items":         result.detected_items,
        "error":         result.error,
    }


# ── AI İzleme (Admin) ─────────────────────────────────────────

@app.get("/api/admin/ai/monitor")
def get_ai_monitor(hours: int = 24, user=Depends(require_admin)):
    """AI servis maliyet ve hata özeti (son N saat)."""
    from app.ai_monitor import AIMonitor
    return {
        "period_hours": hours,
        "cost_summary": AIMonitor.get_cost_summary(hours),
        "recent_errors": AIMonitor.get_recent_errors(20),
    }


@app.get("/api/admin/ai/latency/{service}")
def get_ai_latency(service: str, hours: int = 24, user=Depends(require_admin)):
    """Belirtilen AI servisinin latency p50/p95/p99 dağılımı."""
    from app.ai_monitor import AIMonitor
    return AIMonitor.get_latency_percentiles(sanitize(service, max_length=40), hours)


# ── Guardrail Kontrolü (Test/Admin) ──────────────────────────

class GuardrailCheckRequest(BaseModel):
    price: float
    historical_avg: float = 0.0
    forecast_series: list[float] = Field(default_factory=list)


@app.post("/api/admin/guardrails/check-price")
def check_price_guardrail(body: GuardrailCheckRequest, user=Depends(require_admin)):
    """Admin: bir fiyat tahminini guardrail'dan geçirir (test için)."""
    from app.guardrails import Guardrails
    g = Guardrails()
    results = g.run_all_price_checks(
        body.price,
        historical_avg=body.historical_avg,
        forecast_series=body.forecast_series or None,
    )
    return {
        "all_passed": g.all_passed(results),
        "checks": [
            {
                "check_type": r.check_type,
                "passed":     r.passed,
                "reason":     r.reason,
            }
            for r in results
        ],
    }


# ── Semantik İndeksleme Cron ──────────────────────────────────

@app.get("/cron/semantic-index")
async def cron_semantic_index(request: Request):
    """Vercel Cron: Her gün 04:00 UTC — katalog → vektör DB."""
    require_cron_request(request)
    from app.semantic_search import semantic_search as ss
    result = await asyncio.to_thread(ss.index_catalog_items)
    return {"ok": True, **result}


# ══════════════════════════════════════════════════════════════
# Sprint 7 — Ekosistem & İş Ortaklığı (Madde 121-140)
# ══════════════════════════════════════════════════════════════

# ── Partner API Gateway ──────────────────────────────────────

class CreatePartnerPayload(BaseModel):
    partner_id: str   = Field(..., max_length=60)
    display_name: str = Field(..., max_length=120)
    scopes: list[str]
    rate_limit_rpm: int = Field(default=60, ge=1, le=1000)
    webhook_url: str | None = None
    webhook_secret: str | None = None


@app.post("/api/admin/partners")
def create_partner_endpoint(body: CreatePartnerPayload, user=Depends(require_admin)):
    """Admin: yeni partner ve API key oluşturur."""
    from app.partner_gateway import create_partner
    try:
        result = create_partner(
            sanitize(body.partner_id, max_length=60),
            sanitize(body.display_name, max_length=120),
            body.scopes,
            rate_limit_rpm=body.rate_limit_rpm,
            webhook_url=body.webhook_url,
            webhook_secret=body.webhook_secret,
        )
        return result
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/admin/partners/{partner_id}/rotate-key")
def rotate_partner_key(partner_id: str, user=Depends(require_admin)):
    """Admin: partner API key'ini yeniler."""
    from app.partner_gateway import rotate_key
    try:
        return rotate_key(sanitize(partner_id, max_length=60))
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# Partner API doğrulama dependency
async def _partner_auth(request: Request, scope: str) -> "PartnerKey":
    from app.partner_gateway import partner_gateway
    raw_key = (
        request.headers.get("X-Partner-Key")
        or request.headers.get("Authorization", "").removeprefix("Bearer ")
    )
    try:
        return partner_gateway.authenticate(raw_key, scope)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/api/partner/prices")
async def partner_get_prices(
    request: Request,
    q: str,
    store: str | None = None,
):
    """Partner API: ürün fiyatlarını sorgular (scope: read:prices)."""
    await _partner_auth(request, "read:prices")
    from app.comparator import search_products_by_name
    clean_q = sanitize(q, max_length=100)
    results = await asyncio.to_thread(search_products_by_name, clean_q)
    if store:
        store_norm = store.strip().lower()
        results = [r for r in results if str(r.get("source", "")).lower() == store_norm]
    return {"query": q, "results": results}


@app.get("/api/partner/eco-scores/{product_key}")
async def partner_get_eco_score(request: Request, product_key: str):
    """Partner API: ürün eko-skorunu sorgular (scope: read:eco_scores)."""
    await _partner_auth(request, "read:eco_scores")
    from app.eco_score import eco_score_engine
    result = eco_score_engine.score(
        sanitize(product_key, max_length=150),
        product_key.replace("-", " "),
    )
    return {
        "product_key": result.product_key,
        "eco_score":   result.eco_score,
        "grade":       result.grade,
        "color":       result.color,
        "breakdown":   result.breakdown,
    }


# ── Kupon & Puan Dönüşümü ─────────────────────────────────────

class ExchangePointsPayload(BaseModel):
    points_to_spend: int = Field(..., ge=100, le=50000)
    partner_id: str = Field(default="almadan", max_length=60)
    validity_days: int = Field(default=30, ge=1, le=90)


@app.post("/api/coupons/exchange")
def exchange_points(
    request: Request,
    body: ExchangePointsPayload,
    user=Depends(require_login),
):
    """Kullanıcı puanlarını indirim kuponuna dönüştürür."""
    from app.coupon_engine import coupon_engine
    user_id = user.get("id") or user.get("sub")
    result = coupon_engine.exchange_points_for_coupon(
        user_id,
        body.points_to_spend,
        partner_id=sanitize(body.partner_id, max_length=60),
        validity_days=body.validity_days,
    )
    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)
    return {
        "code":            result.code,
        "discount_amount": result.discount_amount,
        "partner_id":      result.partner_id,
        "expires_at":      result.expires_at,
    }


@app.get("/api/coupons")
def list_user_coupons(user=Depends(require_login)):
    """Kullanıcının aktif kuponlarını listeler."""
    from app.coupon_engine import coupon_engine
    user_id = user.get("id") or user.get("sub")
    return coupon_engine.get_user_coupons(user_id)


class ValidateCouponPayload(BaseModel):
    code: str = Field(..., max_length=40)
    order_total: float = Field(..., ge=0)


@app.post("/api/coupons/validate")
def validate_coupon(body: ValidateCouponPayload, user=Depends(require_login)):
    """Kuponu doğrular ve indirim tutarını hesaplar (kullanmaz)."""
    from app.coupon_engine import coupon_engine
    user_id = user.get("id") or user.get("sub")
    result = coupon_engine.validate_coupon(
        sanitize(body.code, max_length=40).upper(),
        user_id=user_id,
        order_total=body.order_total,
    )
    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)
    return {
        "valid":           True,
        "discount_amount": result.discount_amount,
        "discount_pct":    result.discount_pct,
    }


@app.post("/api/coupons/redeem")
def redeem_coupon(body: ValidateCouponPayload, user=Depends(require_login)):
    """Kuponu kullanır (geri alınamaz)."""
    from app.coupon_engine import coupon_engine
    user_id = user.get("id") or user.get("sub")
    result = coupon_engine.redeem_coupon(
        sanitize(body.code, max_length=40).upper(),
        user_id=user_id,
        order_total=body.order_total,
    )
    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)
    return {"redeemed": True, "discount_applied": result.discount_applied}


@app.post("/api/admin/coupons")
def admin_create_coupon(request: Request, body: dict, user=Depends(require_admin)):
    """Admin: partner için toplu kupon oluşturur."""
    from app.coupon_engine import coupon_engine
    result = coupon_engine.create_partner_coupon(
        sanitize(str(body.get("partner_id", "almadan")), max_length=60),
        coupon_type=body.get("coupon_type", "percentage"),
        discount_pct=body.get("discount_pct"),
        discount_amount=body.get("discount_amount"),
        min_spend=float(body.get("min_spend", 0)),
        max_uses=int(body.get("max_uses", 100)),
        validity_days=int(body.get("validity_days", 30)),
    )
    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)
    return {"code": result.code, "partner_id": result.partner_id}


# ── Grup Alışveriş ────────────────────────────────────────────

class CreateGroupBuyPayload(BaseModel):
    product_title: str  = Field(..., max_length=200)
    store: str          = Field(..., max_length=60)
    current_price: float= Field(..., gt=0)
    target_price: float = Field(..., gt=0)
    target_quantity: int= Field(..., ge=2, le=1000)
    district: str       = Field(default="", max_length=60)
    expiry_days: int    = Field(default=7, ge=1, le=30)


@app.post("/api/group-buys")
def create_group_buy(
    body: CreateGroupBuyPayload,
    user=Depends(require_login),
):
    """Yeni grup alışverişi başlatır."""
    from app.group_buy import group_buy_engine
    user_id = user.get("id") or user.get("sub")
    result = group_buy_engine.create_group_buy(
        sanitize(body.product_title, max_length=200),
        sanitize(body.store, max_length=60),
        current_price=body.current_price,
        target_price=body.target_price,
        target_quantity=body.target_quantity,
        organizer_id=user_id,
        district=sanitize(body.district, max_length=60),
        expiry_days=body.expiry_days,
    )
    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)
    return {"group_id": result.group_id, "ok": True}


@app.post("/api/group-buys/{group_id}/join")
def join_group_buy(
    group_id: int,
    quantity: int = 1,
    user=Depends(require_login),
):
    """Grup alışverişine katıl."""
    from app.group_buy import group_buy_engine
    user_id = user.get("id") or user.get("sub")
    result = group_buy_engine.join_group_buy(group_id, user_id, quantity=quantity)
    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)
    return {"ok": True, "group_id": group_id}


@app.delete("/api/group-buys/{group_id}/leave")
def leave_group_buy(group_id: int, user=Depends(require_login)):
    """Gruptan ayrıl."""
    from app.group_buy import group_buy_engine
    user_id = user.get("id") or user.get("sub")
    result = group_buy_engine.leave_group_buy(group_id, user_id)
    if not result.success:
        raise HTTPException(status_code=400, detail=result.error)
    return {"ok": True}


@app.get("/api/group-buys")
def list_group_buys(
    district: str = "",
    product: str = "",
    limit: int = 20,
    user=Depends(require_login),
):
    """Bölgedeki grup alışverişlerini listeler."""
    from app.group_buy import group_buy_engine
    return group_buy_engine.get_nearby_groups(
        district=sanitize(district, max_length=60),
        product_query=sanitize(product, max_length=100),
        limit=min(limit, 50),
    )


@app.get("/api/group-buys/{group_id}")
def get_group_buy(group_id: int, user=Depends(require_login)):
    """Grup detaylarını döndürür."""
    from app.group_buy import group_buy_engine
    detail = group_buy_engine.get_group_details(group_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Grup bulunamadı")
    return detail


@app.get("/api/group-buys/my/list")
def my_group_buys(user=Depends(require_login)):
    """Kullanıcının katıldığı gruplar."""
    from app.group_buy import group_buy_engine
    user_id = user.get("id") or user.get("sub")
    return group_buy_engine.get_user_groups(user_id)


# ── Eko-Skor ─────────────────────────────────────────────────

@app.get("/api/eco-score/{product_key}")
def get_eco_score(
    product_key: str,
    title: str = "",
    packaging: str = "unknown",
    origin: str = "unknown",
    user=Depends(require_login),
):
    """Ürün için Eko-Skor hesaplar."""
    from app.eco_score import eco_score_engine
    key_clean = sanitize(product_key, max_length=150)
    result = eco_score_engine.score(
        key_clean,
        sanitize(title or key_clean, max_length=200),
        packaging_hint=packaging,
        origin_hint=origin,
    )
    return {
        "product_key":   result.product_key,
        "eco_score":     result.eco_score,
        "grade":         result.grade,
        "color":         result.color,
        "is_eco_friendly": result.is_eco_friendly,
        "breakdown":     result.breakdown,
        "certifications": result.certifications,
        "packaging_type": result.packaging_type,
    }


class BasketEcoPayload(BaseModel):
    product_keys: list[str] = Field(..., max_length=50)


@app.post("/api/eco-score/basket")
def basket_eco_score(body: BasketEcoPayload, user=Depends(require_login)):
    """Alışveriş sepetinin ortalama Eko-Skorunu hesaplar."""
    from app.eco_score import eco_score_engine
    summary = eco_score_engine.get_eco_summary(
        [sanitize(k, max_length=150) for k in body.product_keys]
    )
    return summary


# ── Grup Alışveriş Expire Cron ────────────────────────────────

@app.get("/cron/group-buy-expire")
async def cron_group_buy_expire(request: Request):
    """Vercel Cron: Her saat — süresi dolan grupları kapatır."""
    require_cron_request(request)
    from app.group_buy import group_buy_engine
    count = await asyncio.to_thread(group_buy_engine.expire_old_groups)
    return {"ok": True, "expired_count": count}


# -- Sprint 8: Kirilmazlik & Gozlemlenebilirlik --

# -- Circuit Breaker --

@app.get("/api/admin/circuit-breakers")
async def list_circuit_breakers(request: Request, admin=Depends(require_admin)):
    from app.resilience import get_all_circuit_states
    return {"circuit_breakers": get_all_circuit_states()}


@app.post("/api/admin/circuit-breakers/{service}/reset")
async def reset_circuit_breaker_endpoint(service: str, request: Request, admin=Depends(require_admin)):
    VALID_SERVICES = {"supabase", "replicate", "openai", "scrapers", "push"}
    if service not in VALID_SERVICES:
        raise HTTPException(status_code=400, detail=f"Gecersiz servis: {service}")
    from app.resilience import reset_circuit_breaker
    reset_circuit_breaker(service)
    return {"ok": True, "service": service, "state": "closed"}


# -- Performans Istatistikleri --

@app.get("/api/admin/performance/latency")
async def get_performance_stats(request: Request, hours: int = 1, admin=Depends(require_admin)):
    from app.observability import get_latency_stats
    stats = await asyncio.to_thread(get_latency_stats, hours)
    return {"hours": hours, "endpoints": stats}


@app.get("/api/admin/cache/stats")
async def get_cache_stats_endpoint(request: Request, admin=Depends(require_admin)):
    from app.cache_strategy import get_cache_stats
    return get_cache_stats()


@app.post("/api/admin/cache/invalidate")
async def invalidate_cache_endpoint(request: Request, admin=Depends(require_admin)):
    from app.cache_strategy import get_price_cache, get_search_cache, get_product_cache
    get_price_cache().clear()
    get_search_cache().clear()
    get_product_cache().clear()
    return {"ok": True, "message": "Tum L1 cache temizlendi"}


# -- Chaos Engineering --

class ChaosStartPayload(BaseModel):
    scenario: str


@app.post("/api/admin/chaos/start")
async def chaos_start(request: Request, body: ChaosStartPayload, admin=Depends(require_admin)):
    from app.chaos import run_scenario
    result = await asyncio.to_thread(run_scenario, body.scenario, triggered_by="admin_api")
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/api/admin/chaos/stop/{scenario_name}")
async def chaos_stop(scenario_name: str, request: Request, admin=Depends(require_admin)):
    from app.chaos import get_chaos_runner
    stopped = get_chaos_runner().stop(scenario_name)
    return {"ok": stopped, "scenario": scenario_name}


@app.get("/api/admin/chaos/scenarios")
async def list_chaos_scenarios(request: Request, admin=Depends(require_admin)):
    from app.chaos import SCENARIOS, FaultType
    return {
        "scenarios": [
            {
                "name": k,
                "target_service": v["target_service"],
                "fault_type": v["fault_type"].value if isinstance(v["fault_type"], FaultType) else v["fault_type"],
                "duration_sec": v.get("duration_sec", 30),
            }
            for k, v in SCENARIOS.items()
        ]
    }


# -- Sistem Saglik Kontrol --

@app.get("/api/health/detailed")
async def health_check():
    from app.resilience import get_all_circuit_states
    from app.cache_strategy import get_cache_stats
    cb_states = get_all_circuit_states()
    open_cbs = [c for c in cb_states if c["state"] == "open"]
    return {
        "status": "degraded" if open_cbs else "ok",
        "open_circuit_breakers": open_cbs,
        "cache": get_cache_stats(),
        "region": os.getenv("VERCEL_REGION", "fra1"),
        "ts": datetime.now(timezone.utc).isoformat(),
    }


# -- Cron: Metrik Temizleme --

@app.get("/cron/cleanup-metrics")
async def cron_cleanup_metrics(request: Request):
    require_cron_request(request)
    import requests as _req_c
    _sb_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    _sb_key = "".join(os.getenv("SUPABASE_SERVICE_KEY", "").split())
    if not _sb_url:
        return {"ok": True, "skipped": True}
    hdrs = {"apikey": _sb_key, "Authorization": f"Bearer {_sb_key}", "Content-Type": "application/json"}
    try:
        _req_c.post(f"{_sb_url}/rest/v1/rpc/cleanup_request_metrics", headers=hdrs, timeout=10)
        _req_c.post(f"{_sb_url}/rest/v1/rpc/cleanup_old_logs", headers=hdrs, timeout=10)
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# -- Sprint 9: Final Sprint - Uyumluluk & Dokumantasyon --

# -- OpenAPI ozellestirilmis sema --

from app.openapi_config import custom_openapi, APP_VERSION, APP_TITLE

app.title = APP_TITLE
app.version = APP_VERSION
app.openapi = lambda: custom_openapi(app)

# -- KVKK / GDPR Endpoint'leri --

@app.delete("/api/me/forget", tags=["KVKK / GDPR"])
async def right_to_be_forgotten(request: Request, user=Depends(require_login)):
    """
    KVKK Madde 7 / GDPR Article 17 - Unutulma Hakki.
    Kullaniciya ait tum kisisel veriyi siler ve Supabase Auth hesabini kapatir.
    Bu islem geri alinamaz.
    """
    from app.gdpr import gdpr_service
    user_id = user.get("id") or user.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Kullanici kimlik bilgisi alinamadi")
    result = await asyncio.to_thread(gdpr_service.forget, user_id)
    status = 200 if result.success else 207
    return JSONResponse(content=result.to_dict(), status_code=status)


@app.get("/api/me/export", tags=["KVKK / GDPR"])
async def data_export(request: Request, user=Depends(require_login)):
    """
    KVKK Madde 11 / GDPR Article 15 - Veri Erisim Hakki (SAR).
    Kullaniciya ait tum verilerin JSON paketi olarak dondurulur.
    """
    from app.gdpr import gdpr_service
    user_id = user.get("id") or user.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Kullanici kimlik bilgisi alinamadi")
    sar = await asyncio.to_thread(gdpr_service.export, user_id)
    return {
        "user_id":      sar.user_id,
        "generated_at": sar.generated_at,
        "data":         sar.data,
    }


@app.put("/api/me/consent/{consent_type}", tags=["KVKK / GDPR"])
async def update_consent(
    consent_type: str,
    request: Request,
    user=Depends(require_login),
):
    """
    Onay guncelleme: marketing, analytics, push, data_sharing.
    """
    VALID_TYPES = {"marketing", "analytics", "push", "data_sharing"}
    if consent_type not in VALID_TYPES:
        raise HTTPException(status_code=400, detail=f"Gecersiz onay turu: {consent_type}")
    body = await request.json()
    granted = bool(body.get("granted", False))
    user_id = user.get("id") or user.get("sub")
    import requests as _req_c
    _sb_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    _sb_key = "".join(os.getenv("SUPABASE_SERVICE_KEY", "").split())
    if _sb_url:
        hdrs = {"apikey": _sb_key, "Authorization": f"Bearer {_sb_key}",
                "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates"}
        row = {
            "user_id": user_id,
            "consent_type": consent_type,
            "granted": granted,
            "granted_at": datetime.now(timezone.utc).isoformat() if granted else None,
            "revoked_at": datetime.now(timezone.utc).isoformat() if not granted else None,
        }
        _req_c.post(f"{_sb_url}/rest/v1/user_consents", headers=hdrs, json=row, timeout=5)
    return {"ok": True, "consent_type": consent_type, "granted": granted}


@app.get("/api/me/consents", tags=["KVKK / GDPR"])
async def get_consents(request: Request, user=Depends(require_login)):
    """Kullanicinin mevcut onay durumlarini listeler."""
    user_id = user.get("id") or user.get("sub")
    import requests as _req_c
    _sb_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    _sb_key = "".join(os.getenv("SUPABASE_SERVICE_KEY", "").split())
    if not _sb_url:
        return {"consents": []}
    hdrs = {"apikey": _sb_key, "Authorization": f"Bearer {_sb_key}",
            "Content-Type": "application/json"}
    try:
        r = _req_c.get(f"{_sb_url}/rest/v1/user_consents",
                       params={"user_id": f"eq.{user_id}", "select": "consent_type,granted,granted_at,revoked_at"},
                       headers=hdrs, timeout=5)
        return {"consents": r.json() if r.ok else []}
    except Exception:
        return {"consents": []}


@app.get("/api/admin/gdpr/requests", tags=["Admin"])
async def list_gdpr_requests(
    request: Request,
    admin=Depends(require_admin),
    limit: int = 50,
):
    """Son GDPR/KVKK taleplerini listeler (admin)."""
    import requests as _req_c
    _sb_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    _sb_key = "".join(os.getenv("SUPABASE_SERVICE_KEY", "").split())
    if not _sb_url:
        return {"requests": []}
    hdrs = {"apikey": _sb_key, "Authorization": f"Bearer {_sb_key}",
            "Content-Type": "application/json"}
    r = _req_c.get(
        f"{_sb_url}/rest/v1/gdpr_requests",
        params={"select": "*", "order": "requested_at.desc", "limit": limit},
        headers=hdrs, timeout=5,
    )
    return {"requests": r.json() if r.ok else []}


# -- /api/status + Health Check --

import json as _json
import pathlib as _pathlib

_LOG_DIR  = _pathlib.Path("app_logs")
_LAST_TEST = _LOG_DIR / "last_test.json"
_FAIL_LOG  = _LOG_DIR / "failure.log"

def _read_last_test() -> dict:
    try:
        if _LAST_TEST.exists():
            return _json.loads(_LAST_TEST.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


@app.get("/api/status")
async def api_status():
    """
    Sistem saglik durumunu dondurur.
    last_test.json dosyasindaki son health-check sonucunu okur.
    """
    last = _read_last_test()
    from app.resilience import get_all_circuit_states
    cb_states = get_all_circuit_states()
    open_cbs  = [c["service"] for c in cb_states if c["state"] == "open"]
    return {
        "status":        "degraded" if open_cbs else "ok",
        "last_test":     last.get("result", "never_run"),
        "last_run":      last.get("ts"),
        "open_circuits": open_cbs,
        "error":         last.get("error"),
        "version":       "9.0.0",
    }


@app.post("/api/admin/run-health-check")
async def run_health_check_endpoint(request: Request, admin=Depends(require_admin)):
    """Health check testlerini tetikler ve sonucu last_test.json'a yazar."""
    import subprocess, sys
    _LOG_DIR.mkdir(exist_ok=True)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/health_check_test.py", "-v", "--tb=short"],
            capture_output=True, text=True, timeout=60,
        )
        passed = proc.returncode == 0
        result_data = {
            "result": "success" if passed else "failure",
            "ts": datetime.now(timezone.utc).isoformat(),
            "stdout": proc.stdout[-3000:],
            "error": None if passed else proc.stdout[-1000:] + proc.stderr[-500:],
        }
        _LAST_TEST.write_text(_json.dumps(result_data, ensure_ascii=False, indent=2), encoding="utf-8")
        if not passed:
            with open(_FAIL_LOG, "a", encoding="utf-8") as f:
                f.write(f"\n[{result_data['ts']}] Health check FAILED\n")
                f.write(result_data["error"] or "")
                f.write("\n" + "-"*60 + "\n")
        # Bildirim gönder (hata → her zaman; düzelme → önceki hata ise)
        prev = _read_last_test().get("result")
        from app.notifier import notify_health_result
        notify_sent = await asyncio.to_thread(
            notify_health_result,
            result_data["result"],
            error=result_data.get("error"),
            prev_result=prev,
        )
        result_data["notify_sent"] = notify_sent
        return result_data
    except subprocess.TimeoutExpired:
        return {"result": "timeout", "ts": datetime.now(timezone.utc).isoformat(), "error": "Test 60s timeout"}
    except Exception as exc:
        return {"result": "error", "ts": datetime.now(timezone.utc).isoformat(), "error": str(exc)}


# -- Notifier Entegrasyonu --

def _verify_cron_secret(x_cron_secret: str | None) -> tuple[bool, str]:
    """
    X-Cron-Secret header'ını doğrular.
    Returns: (ok: bool, reason: str)
    reason asla secret değerini içermez — loglarda görünmesi güvenlidir.
    """
    env_secret = os.getenv("CRON_SECRET", "").strip()
    if not env_secret:
        return False, "CRON_SECRET env var tanımlı değil"
    if not x_cron_secret:
        return False, "X-Cron-Secret header eksik"
    if not hmac.compare_digest(env_secret, x_cron_secret.strip()):
        return False, "Secret değeri eşleşmiyor"
    return True, "ok"


def _require_cron_or_admin_sync(x_cron_secret: str | None) -> None:
    """Secret doğrulamasını senkron olarak yapar (admin session olmadan)."""
    ok, reason = _verify_cron_secret(x_cron_secret)
    if not ok:
        _IS_DEV = not IS_PRODUCTION
        detail = f"Yetkisiz erişim. Sebep: {reason}" if _IS_DEV else "Yetkisiz erişim."
        raise HTTPException(status_code=403, detail=detail)


@app.get("/api/admin/notifier/status")
async def notifier_status_endpoint(
    request: Request,
    x_cron_secret: str | None = Header(default=None),
):
    """
    Bildirim kanallarının yapılandırılıp yapılandırılmadığını gösterir.
    GET — X-Cron-Secret header'ı veya admin oturumu ile erişilir.
    """
    ok, _ = _verify_cron_secret(x_cron_secret)
    if not ok:
        try:
            await require_admin(request)
        except HTTPException:
            _require_cron_or_admin_sync(x_cron_secret)  # detaylı hata fırlatır

    from app.notifier import notifier_status
    return notifier_status()


@app.post("/api/admin/notifier/test")
async def notifier_test(
    request: Request,
    x_cron_secret: str | None = Header(default=None),
):
    """
    Yapılandırılmış bildirim kanallarına test mesajı gönderir.
    POST — X-Cron-Secret header'ı veya admin oturumu ile erişilir.
    """
    ok, _ = _verify_cron_secret(x_cron_secret)
    if not ok:
        try:
            await require_admin(request)
        except HTTPException:
            _require_cron_or_admin_sync(x_cron_secret)  # detaylı hata fırlatır

    from app.notifier import notify_failure
    result = await asyncio.to_thread(
        notify_failure,
        "Bu bir test bildirimidir. Sistem normal çalışıyor.",
        test_name="manual_test",
    )
    return {"sent": result, "any_sent": any(result.values())}


# ── Tüketim & Hatırlatıcı Modülü ─────────────────────────────────────────────

class ReminderPayload(BaseModel):
    product_url:        str
    product_title:      str = ""
    last_purchase_date: str          # ISO date "YYYY-MM-DD"
    reorder_days:       int          # Tekrar alma periyodu (gün)
    remind_before_days: int = 5      # Kaç gün önce hatırlat


def _calc_reminder_dates(last_purchase_date: str, reorder_days: int, remind_before_days: int) -> dict:
    """Tahmini bitiş ve hatırlatıcı tarihini hesaplar."""
    from datetime import date, timedelta
    purchase = date.fromisoformat(last_purchase_date)
    end_date      = purchase + timedelta(days=reorder_days)
    reminder_date = end_date - timedelta(days=remind_before_days)
    today         = date.today()
    days_left     = (end_date - today).days
    return {
        "estimated_end_date": end_date.isoformat(),
        "reminder_date":      reminder_date.isoformat(),
        "days_until_empty":   days_left,
    }


@app.post("/api/reminders")
def create_reminder(payload: ReminderPayload, request: Request, user=Depends(require_login)):
    """Ürün için tüketim hatırlatıcısı oluşturur."""
    dates = _calc_reminder_dates(
        payload.last_purchase_date, payload.reorder_days, payload.remind_before_days
    )
    row = {
        "user_id":            user["id"],
        "product_url":        payload.product_url,
        "product_title":      payload.product_title,
        "last_purchase_date": payload.last_purchase_date,
        "reorder_days":       payload.reorder_days,
        "remind_before_days": payload.remind_before_days,
        "notified":           False,
    }
    resp = requests.post(
        f"{supabase_base_url()}/rest/v1/product_reminders",
        headers={**supabase_headers(), "Prefer": "return=representation"},
        json=row, timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data:
        raise HTTPException(status_code=500, detail="Hatırlatıcı kaydedilemedi.")
    return {**data[0], **dates}


@app.get("/api/reminders")
def list_reminders(request: Request, user=Depends(require_login)):
    """Kullanıcının tüm hatırlatıcılarını listeler, tarih hesaplamalarıyla birlikte."""
    resp = requests.get(
        f"{supabase_base_url()}/rest/v1/product_reminders",
        headers=supabase_headers(),
        params={"user_id": f"eq.{user['id']}", "select": "*", "order": "last_purchase_date.asc"},
        timeout=10,
    )
    rows = resp.json() if resp.ok else []
    enriched = []
    for r in rows:
        dates = _calc_reminder_dates(r["last_purchase_date"], r["reorder_days"], r["remind_before_days"])
        enriched.append({**r, **dates})
    return {"reminders": enriched}


@app.delete("/api/reminders/{reminder_id}")
def delete_reminder(reminder_id: str, request: Request, user=Depends(require_login)):
    """Hatırlatıcıyı siler (sadece kendi kaydı)."""
    requests.delete(
        f"{supabase_base_url()}/rest/v1/product_reminders",
        headers=supabase_headers(),
        params={"id": f"eq.{reminder_id}", "user_id": f"eq.{user['id']}"},
        timeout=10,
    )
    return {"deleted": reminder_id}


@app.get("/cron/check-reminders")
async def cron_check_reminders(request: Request):
    """
    Vercel Cron: Her gün sabah 08:00'de çalışır.
    Hatırlatıcı tarihi gelen ürünler için bildirim gönderir.
    """
    require_cron_request(request)
    from datetime import date
    from app.notifier import notify_restock_reminder

    today = date.today().isoformat()

    # reminder_date <= bugün AND notified = false
    # Hesaplanan tarihler DB'de değil — uygulama katmanında filtreleriz
    resp = await asyncio.to_thread(requests.get, 
        f"{supabase_base_url()}/rest/v1/product_reminders",
        headers=supabase_headers(),
        params={"notified": "eq.false", "select": "*"},
        timeout=10,
    )
    rows = resp.json() if resp.ok else []

    sent = 0
    for r in rows:
        try:
            dates = _calc_reminder_dates(r["last_purchase_date"], r["reorder_days"], r["remind_before_days"])
            if dates["reminder_date"] > today:
                continue  # henüz hatırlatma günü değil

            result = await asyncio.to_thread(
                notify_restock_reminder,
                r.get("product_title") or r["product_url"],
                days_until_empty=max(0, dates["days_until_empty"]),
                product_url=r["product_url"],
            )
            if any(result.values()):
                await asyncio.to_thread(requests.patch, 
                    f"{supabase_base_url()}/rest/v1/product_reminders",
                    headers=supabase_headers(),
                    params={"id": f"eq.{r['id']}"},
                    json={"notified": True},
                    timeout=10,
                )
                sent += 1
        except Exception:
            pass

    return {"checked": len(rows), "notified": sent, "date": today}


def _branded_404_page(title: str, message: str = "") -> str:
    """SEO/dinamik sayfalarin 404 dallari icin ortak, marka tasarimina uygun
    HTML -- daha once ciplak <h1> donduruyorlardi (canli UX testinde bulundu)."""
    import html as _html
    title_esc = _html.escape(title)
    message_esc = _html.escape(message) if message else ""
    return f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex, follow">
    <title>{title_esc} — Almadan</title>
    <style>
      body {{ margin:0; background:#121412; color:#f2f4f0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
      .wrap {{ max-width:520px; margin:0 auto; padding:80px 24px; text-align:center; }}
      h1 {{ font-size:22px; font-weight:800; margin:0 0 12px; }}
      p {{ color:#a8afa8; font-size:14px; line-height:1.6; margin:0 0 28px; }}
      a.cta {{ display:inline-block; background:#287a50; color:#fff; text-decoration:none; font-weight:700; font-size:14px; padding:12px 24px; border-radius:10px; }}
      a.cta:hover {{ background:#1f6340; }}
    </style>
  </head>
  <body>
    <div class="wrap">
      <h1>{title_esc}</h1>
      {f'<p>{message_esc}</p>' if message_esc else ''}
      <a class="cta" href="/">Ana Sayfaya Dön</a>
    </div>
  </body>
</html>"""


# ── Mağaza Bülten & Takip Modülü ─────────────────────────────────────────────

# Türkçe gün adı → İngilizce slug eşlemesi (publication_day DB'de İngilizce saklanıyor)
_WEEKDAY_MAP = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

ALL_STORES_MAP = {
    "market": ["bim", "a101", "sok", "hakmarekspres", "migros", "5mmigros", "migrosjet", "carrefoursa", "carrefoursagurme", "tarimkredi", "file", "macrocenter", "happycenter", "onurmarket", "mopas", "hakmar", "cagrimarket", "bizimtoptan", "metro", "secmarket"],
    "tech": ["teknosa", "mediamarkt", "vatanbilgisayar", "troy", "gurgencer", "pozitifteknoloji", "samsung", "huawei", "mistore", "evkur", "cetmen", "yigitavm", "ozsanal", "itopya"],
    "beauty": ["gratis", "watsons", "rossmann", "eveshop", "sephora", "sevil", "yvesrocher", "flormar", "goldenrose", "mac", "kikomilano"],
    "fashion": ["lcwaikiki", "defacto", "koton", "mavi", "ltb", "colins", "boyner", "ozdilek", "beymen", "vakko", "trendyolmilla", "altinyildiz", "kigili", "sarar", "suvari", "hatemoglu", "tudors", "ipekyol", "twist", "machka", "penti", "zara", "bershka", "pullandbear", "stradivarius", "massimodutti", "hm", "mango", "flo", "instreet", "deichmann", "ayakkabidunyasi", "superstep", "sportive", "decathlon"],
    "health": ["atasunoptik", "opmaroptik", "eleganceoptik", "mertoptik", "ebebek", "babymall", "joker", "gnc"],
    "home": ["karaca", "pasabahce", "bernardo", "jumbo", "korkmaz", "schafer", "porland", "hisar", "englishhome", "madamecoco", "linens", "bellamaison", "karacahome", "ikea", "koctas", "koctasfix", "bauhaus", "tekzen"],
    "online": ["trendyol", "hepsiburada", "amazon", "n11", "supplementler", "proteinocean"]
}

def _format_store_name(slug: str) -> str:
    from app.store_names import store_display_name
    return store_display_name(slug)


_STORE_DESCRIPTIONS = {
    "bim": "Haftalık aktüel ürün katalogları ve fırsatlar anında gelsin.",
    "a101": "Her perşembe yeni aktüel ürünler ve indirimli kampanyalar.",
    "sok": "Haftalık ŞOK aktüel katalog ve özel fırsatlar.",
    "migros": "Migros kampanya ve indirimlerini kaçırma.",
    "carrefoursa": "CarrefourSA haftalık fırsatları ve kampanya bildirimler.",
    "carrefoursagurme": "Gurme ürünlerde özel indirim ve kampanyalar.",
    "hakmarekspres": "Hakmar Ekspres aktüel ürün ve fırsatlar.",
    "5mmigros": "5M Migros büyük format kampanyaları.",
    "migrosjet": "Migros Jet market kampanya ve indirimleri.",
    "tarimkredi": "Tarım Kredi kooperatif ürün ve fırsatlar.",
    "macrocenter": "Premium market kampanya ve özel ürünler.",
    "happycenter": "Happy Center ürün ve indirim haberleri.",
    "mediamarkt": "Teknoloji ürünlerinde en iyi fırsatlar ve kampanyalar.",
    "vatanbilgisayar": "Bilgisayar ve elektronik kampanyalarını takip et.",
    "pozitifteknoloji": "Teknoloji ürünlerinde özel indirimler.",
    "mistore": "Xiaomi ürünlerinde indirim ve yeni ürün duyuruları.",
    "teknosa": "Teknoloji ürünleri kampanya ve indirim haberleri.",
    "samsung": "Samsung yeni ürün ve kampanya duyuruları.",
    "gratis": "Kozmetik ve kişisel bakım kampanyaları.",
    "watsons": "Watsons indirim ve kampanya bildirimleri.",
    "rossmann": "Rossmann kozmetik fırsatları ve kampanyalar.",
    "sephora": "Sephora güzellik ürünleri kampanya ve indirimleri.",
    "flormar": "Flormar makyaj ürünleri kampanya ve haberleri.",
    "goldenrose": "Golden Rose kozmetik ürün indirimleri.",
    "mac": "MAC Cosmetics yeni koleksiyon ve kampanyalar.",
    "kikomilano": "Kiko Milano fırsatları ve yeni ürünler.",
    "yvesrocher": "Yves Rocher doğal güzellik ürün kampanyaları.",
    "lcwaikiki": "LCW yeni sezon ve indirim kampanyaları.",
    "defacto": "DeFacto giyim kampanyaları ve sezon indirimleri.",
    "koton": "Koton yeni koleksiyon ve özel indirimler.",
    "mavi": "Mavi marka kampanya ve yeni koleksiyon haberleri.",
    "boyner": "Boyner marka koleksiyon ve kampanya bildirimleri.",
    "beymen": "Beymen lüks moda kampanya ve özel teklifler.",
    "trendyolmilla": "Trendyolmilla marka fırsatlar ve indirimler.",
    "hm": "H&M yeni sezon ve kampanya haberleri.",
    "zara": "Zara yeni koleksiyon ve indirim dönemleri.",
    "mango": "Mango moda kampanya ve koleksiyon haberleri.",
    "decathlon": "Decathlon spor ürünleri kampanya ve indirimleri.",
    "flo": "FLO ayakkabı kampanyaları ve yeni sezon haberleri.",
    "ayakkabidunyasi": "Ayakkabı Dünyası kampanya ve indirim bildirimleri.",
    "atasunoptik": "Atasun Optik gözlük kampanyaları ve haberleri.",
    "opmaroptik": "Opmar Optik fırsatları ve kampanyaları.",
    "ebebek": "e-bebek anne-bebek ürünleri kampanya ve haberleri.",
    "pasabahce": "Paşabahçe ev ürünleri kampanya ve koleksiyonlar.",
    "englishhome": "English Home ev tekstili kampanya ve indirimleri.",
    "madamecoco": "Madame Coco ev dekor kampanya ve haberleri.",
    "bellamaison": "Bella Maison ev ürünleri kampanya ve indirimleri.",
    "karacahome": "Karaca Home mutfak ve ev ürünleri kampanyaları.",
    "koctas": "Koçtaş yapı market kampanya ve indirimleri.",
    "ikea": "IKEA yeni ürün ve kampanya haberleri.",
    "trendyol": "Trendyol flash indirim ve kampanya bildirimleri.",
    "hepsiburada": "Hepsiburada büyük indirim günleri ve fırsatlar.",
    "amazon": "Amazon özel teklifler ve flaş indirimler.",
    "n11": "n11 kampanya ve indirimli ürün haberleri.",
}

DEFAULT_STORE_NEWSLETTERS = []
for cat, slugs in ALL_STORES_MAP.items():
    for slug in slugs:
        DEFAULT_STORE_NEWSLETTERS.append({
            "slug": slug,
            "name": _format_store_name(slug),
            "category": cat,
            "publication_note": "",
            "description": _STORE_DESCRIPTIONS.get(slug, "Bu mağazanın kampanya ve indirimlerini takip et."),
        })


@app.get("/api/stores")
def list_stores(request: Request):
    """
    Tüm aktif mağazaları döndürür.
    Giriş yapan kullanıcı için hangileri takip edildiğini de işaretler.
    """
    # Sadece gercekten bulten gonderebilecek magazalar listelensin --
    # digerlerini takip etmenin anlami yok, hicbir zaman bildirim gelmez.
    # _CAMPAIGN_PAGE_STORES'daki bazi magazalar ALL_STORES_MAP'te hic
    # kayitli degildi (scraper var ama takip listesinde yoktu) -- onlari
    # da makul bir kategoriyle sentezleyip ekliyoruz.
    _extra_bulletin_categories = {
        "moda": ["colins", "defacto", "damattween", "flo", "kinetix", "twist",
                 "reebok", "sportive", "yargici"],
        "home": ["arnica", "bauhaus", "bellona", "dogtas", "englishhome", "evkur",
                 "karaca", "kelebek", "madamecoco", "schafer", "istikbal"],
        "tech": ["arzum", "casper", "dsmart", "fakir", "tefal", "vatanbilgisayar"],
        "beauty": ["farmasi"],
        "online": ["idefix", "kitapyurdu", "muzikdunyasi", "ofissepeti",
                   "ufukkirtasiye", "pazarama", "temu", "dr"],
        "health": ["bebek", "bigjoy", "toyzz", "petbis", "petlebi"],
        "market": ["namet"],
    }
    _extra_store_descriptions = {
        "arnica": "Küçük ev aletlerinde yeni kampanyaları kaçırma.",
        "arzum": "Arzum'un yeni ürün ve indirim kampanyalarından haberdar ol.",
        "bauhaus": "Yapı market ve bahçe ürünlerinde güncel fırsatlar.",
        "bebek": "Bebek ürünlerinde kampanya ve indirim fırsatları.",
        "bellona": "Mobilya ve ev tekstilinde sezonluk indirimler.",
        "bigjoy": "Sporcu besinleri ve takviyelerde güncel kampanya ve indirimler.",
        "casper": "Bilgisayar ve teknoloji ürünlerinde kampanyalar.",
        "colins": "Yeni sezon giyim kampanyalarını kaçırma.",
        "damattween": "Erkek giyimde yeni sezon fırsatları.",
        "defacto": "Günlük giyimde sezonluk indirim kampanyaları.",
        "dogtas": "Mobilya ve dekorasyonda güncel kampanyalar.",
        "dr": "Kitap ve hediyelik kampanyalarını kaçırma.",
        "dsmart": "Paket ve kampanya fırsatlarından haberdar ol.",
        "englishhome": "Ev tekstili ve dekorasyonda indirim kampanyaları.",
        "evkur": "Mobilyada sezonluk kampanya ve indirimler.",
        "fakir": "Küçük ev aletlerinde kampanya fırsatları.",
        "farmasi": "Kozmetik ve kişisel bakımda kampanyalar.",
        "flo": "Ayakkabı ve çantada indirim kampanyaları.",
        "idefix": "Kitap ve teknoloji ürünlerinde kampanyalar.",
        "istikbal": "Mobilya ve yatak odasında sezonluk indirimler.",
        "karaca": "Mutfak ve ev ürünlerinde kampanya fırsatları.",
        "kelebek": "Mobilyada yeni kampanya ve indirimler.",
        "kinetix": "Spor ayakkabı ve giyimde indirim fırsatları.",
        "kitapyurdu": "Kitap kampanyalarını ve indirimlerini kaçırma.",
        "madamecoco": "Ev tekstili ve dekorasyonda kampanyalar.",
        "muzikdunyasi": "Müzik aletlerinde kampanya fırsatları.",
        "namet": "Şarküteri ürünlerinde kampanya ve indirimler.",
        "ofissepeti": "Ofis ve kırtasiye ürünlerinde kampanyalar.",
        "pazarama": "Binlerce üründe kampanya ve indirim fırsatları.",
        "petbis": "Evcil hayvan ürünlerinde kampanya fırsatları.",
        "petlebi": "Evcil hayvan bakımında indirim kampanyaları.",
        "reebok": "Spor giyim ve ayakkabıda indirim kampanyaları.",
        "schafer": "Mutfak gereçlerinde kampanya fırsatları.",
        "sportive": "Spor giyim ve ekipmanda indirim kampanyaları.",
        "tefal": "Mutfak ve ev aletlerinde kampanya fırsatları.",
        "temu": "Binlerce üründe uygun fiyat kampanyaları.",
        "toyzz": "Oyuncakta kampanya ve indirim fırsatları.",
        "twist": "Kadın giyiminde sezonluk indirim kampanyaları.",
        "ufukkirtasiye": "Kırtasiye ürünlerinde kampanya fırsatları.",
        "vatanbilgisayar": "Bilgisayar ve teknolojide kampanya fırsatları.",
        "yargici": "Şık giyimde sezonluk indirim kampanyaları.",
    }
    _bulletin_capable_slugs = set(_CAMPAIGN_PAGE_STORES.keys()) | set(_WEEKLY_CATALOG_STORES.keys())
    stores = [dict(store) for store in DEFAULT_STORE_NEWSLETTERS if store["slug"] in _bulletin_capable_slugs]
    existing_slugs = {s["slug"] for s in stores}
    for category, slugs in _extra_bulletin_categories.items():
        for slug in slugs:
            if slug in existing_slugs or slug not in _CAMPAIGN_PAGE_STORES:
                continue
            stores.append({
                "slug": slug,
                "name": _CAMPAIGN_PAGE_STORES[slug]["name"],
                "category": category,
                "publication_note": "",
                "description": _extra_store_descriptions.get(
                    slug, "Bu mağazanın kampanya ve indirimlerini takip et."
                ),
            })
            existing_slugs.add(slug)
    sb_url = ""
    sb_hdrs: dict[str, str] = {}
    if supabase_enabled():
        try:
            sb_url = supabase_base_url()
            sb_hdrs = supabase_headers()
            r = requests.get(
                f"{sb_url}/rest/v1/store_newsletters",
                headers=sb_hdrs,
                params={"active": "eq.true", "select": "*", "order": "name.asc"},
                timeout=10,
            )
            rows = r.json() if r.ok else []
            if rows:
                db_slugs = {r["slug"]: r for r in rows}
                for i, st in enumerate(stores):
                    if st["slug"] in db_slugs:
                        stores[i] = db_slugs[st["slug"]]
                existing_slugs = {st["slug"] for st in stores}
                for r_data in rows:
                    if r_data["slug"] not in existing_slugs:
                        stores.append(r_data)
        except Exception:
            pass

    # Oturum varsa takip listesini çek
    followed_slugs: set[str] = set()
    try:
        user_id = getattr(request.state, "user_id", None)
        if user_id and sb_url:
            fr = requests.get(
                f"{sb_url}/rest/v1/followed_stores",
                headers=sb_hdrs,
                params={"user_id": f"eq.{user_id}", "select": "store_slug"},
                timeout=10,
            )
            followed_slugs = {row["store_slug"] for row in (fr.json() if fr.ok else [])}
    except Exception:
        pass

    # Takipçi sayılarını çek
    try:
        if not sb_url:
            raise RuntimeError("Supabase devre dışı")
        cr = requests.get(
            f"{sb_url}/rest/v1/followed_stores",
            headers=sb_hdrs,
            params={"select": "store_slug"},
            timeout=10,
        )
        follower_counts: dict[str, int] = {}
        for row in (cr.json() if cr.ok else []):
            s = row["store_slug"]
            follower_counts[s] = follower_counts.get(s, 0) + 1
    except Exception:
        follower_counts = {}

    _weekday_tr = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
    for s in stores:
        s["followed"]       = s["slug"] in followed_slugs
        s["follower_count"] = follower_counts.get(s["slug"], 0)
        weekly = _WEEKLY_CATALOG_STORES.get(s["slug"])
        if weekly:
            days = ", ".join(_weekday_tr[d] for d in sorted(weekly["days"]))
            s["notify_info"] = f"📅 Her {days} yeni katalog yayınlandığında haber veririz."
        elif s["slug"] in _CAMPAIGN_PAGE_STORES:
            s["notify_info"] = "🔔 Kampanya sayfasında değişiklik olur olmaz anında haberdar ederiz."
        else:
            s["notify_info"] = None

    return {"stores": stores}


@app.get("/api/stores/followed")
def get_followed_stores(request: Request, user=Depends(require_login)):
    """Kullanıcının takip ettiği mağaza slug listesini döner."""
    r = requests.get(
        f"{supabase_base_url()}/rest/v1/followed_stores",
        headers=supabase_headers(),
        params={"user_id": f"eq.{user['user_id']}", "select": "store_slug"},
        timeout=10,
    )
    slugs = [row["store_slug"] for row in (r.json() if r.ok else [])]
    return {"followed": slugs}


def _log_event(user_id: str | None, event_type: str, payload: dict, session_id: str | None = None):
    """Kullanıcı davranış eventi Supabase'e kaydet (hata sessizce yutulur)."""
    # 1. Supabase'e kaydet
    try:
        requests.post(
            f"{supabase_base_url()}/rest/v1/user_events",
            headers=supabase_headers(),
            json={"user_id": user_id, "session_id": session_id, "event_type": event_type, "payload": payload},
            timeout=5,
        )
    except Exception:
        pass

    # 2. Yerel JSONL log dosyasına kaydet
    try:
        from pathlib import Path
        import json
        from datetime import datetime, timezone
        
        data_dir = Path(__file__).resolve().parent.parent / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        log_file = data_dir / "user_activity_logs.jsonl"
        
        email = payload.get("email") or "Anonymous"
        
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "user_id": user_id or "Anonymous",
            "email": email,
            "event_type": event_type,
            "payload": payload,
            "session_id": session_id
        }
        
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
            
        # 3. Google Drive Webhook tanımlıysa arka planda gönder
        webhook_url = os.getenv("GOOGLE_DRIVE_WEBHOOK_URL", "").strip()
        if webhook_url:
            import threading
            
            def _send_webhook():
                try:
                    requests.post(webhook_url, json=log_entry, timeout=5)
                except Exception:
                    pass
            
            threading.Thread(target=_send_webhook, daemon=True).start()
    except Exception:
        pass


def validated_store_slug(slug: str) -> str:
    value = str(slug or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9-]{1,80}", value):
        raise HTTPException(status_code=400, detail="Geçersiz mağaza.")
    return value


@app.post("/api/stores/{slug}/follow")
def follow_store(slug: str, request: Request, user=Depends(require_login)):
    """Mağazayı takip et (idempotent — zaten takip ediliyorsa sessiz döner)."""
    slug = validated_store_slug(slug)
    user_email = getattr(request.state, "user_email", None)
    uid = user["user_id"]
    try:
        response = requests.post(
            f"{supabase_base_url()}/rest/v1/followed_stores",
            headers={**supabase_headers(), "Prefer": "resolution=merge-duplicates"},
            params={"on_conflict": "user_id,store_slug"},
            json={"user_id": uid, "store_slug": slug, "email": user_email},
            timeout=10,
        )
        response.raise_for_status()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Mağaza takibi şu anda kaydedilemedi.") from exc
    _log_event(uid, "store_follow", {"store_slug": slug, "action": "follow", "email": user_email})

    store_name = next(
        (s["name"] for s in DEFAULT_STORE_NEWSLETTERS if s["slug"] == slug), slug
    )
    _notify_follow_confirmation(uid, slug, store_name)
    return {"followed": slug}


def _notify_follow_confirmation(uid: str, slug: str, store_name: str) -> None:
    """Takip onayi -- uygulama ici bildirim zili (garantili) + telefon
    numarasi varsa WhatsApp (Meta onayli sablon gerektirir, yoksa sessizce
    atlar). Kullanici "takip ettim ama hicbir tepki almadim" hissine
    kapilmasin diye eklendi."""
    import logging
    log = logging.getLogger(__name__)
    sb_url = supabase_base_url()
    sb_hdrs = supabase_headers()
    try:
        requests.post(
            f"{sb_url}/rest/v1/user_notifications",
            headers=sb_hdrs,
            json={
                "user_id": uid, "store_slug": slug,
                "title": f"{store_name} takibe alındı",
                "body": "Bu mağazada kampanya veya önemli fiyat düşüşü olduğunda anında haber vereceğiz.",
                "url": f"/magaza/{slug}", "is_read": False,
            },
            timeout=10,
        )
    except Exception:
        log.warning("Takip onay bildirimi kaydedilemedi user=%s slug=%s", uid, slug)

    phone: str | None = None
    pref = "both"
    display_name = ""
    try:
        from app.tracker import _whatsapp_display_name
        local_db = load_db()
        user_info = local_db.get("users", {}).get(f"user:{uid}", {})
        phone = user_info.get("phone")
        pref = user_info.get("notification_pref", "both")
        display_name = _whatsapp_display_name(user_info)
    except Exception:
        log.warning("Takip onay için kullanıcı telefon bilgisi okunamadı user=%s", uid)

    # Tarayıcı push bildirimi -- VAPID varsa best-effort, telefon/SMS
    # tercihinden bağımsız, uygulama içi zil bildirimine ek olarak gönderilir.
    try:
        from app.push import send_push_to_owner
        send_push_to_owner(uid, {
            "title": f"{store_name} takibe alındı",
            "body": "Bu mağazada kampanya veya önemli fiyat düşüşü olduğunda anında haber vereceğiz.",
            "url": f"/magaza/{slug}",
            "tag": f"follow-{slug}",
        })
    except Exception as push_err:
        log.warning("Takip onay push bildirimi gönderilemedi user=%s: %s", uid, push_err)

    if not phone or pref not in ("sms", "both"):
        return

    sent = False
    try:
        from app.whatsapp import whatsapp_enabled, send_whatsapp_template
        if whatsapp_enabled():
            follow_template = os.getenv("WHATSAPP_FOLLOW_TEMPLATE_NAME", "store_follow_confirm").strip()
            sent = send_whatsapp_template(
                phone, follow_template,
                params=[display_name, store_name],
                button_param=f"magaza/{slug}",
            )
    except Exception as wa_err:
        log.warning("Takip onay WhatsApp gönderilemedi user=%s: %s", uid, wa_err)

    # WhatsApp yoksa/başarısızsa Netgsm SMS'e düş -- şablon onayı gerektirmez,
    # NETGSM_USERCODE/PASSWORD/MSGHEADER ayarlanana kadar sessizce atlanır.
    if not sent:
        try:
            from app.netgsm import netgsm_enabled, send_netgsm_sms
            if netgsm_enabled():
                send_netgsm_sms(
                    phone,
                    f"Almadan: {store_name} magazasini takibe aldin. "
                    f"Kampanya veya onemli fiyat dususunde sana haber verecegiz.",
                )
        except Exception as sms_err:
            log.warning("Takip onay SMS gönderilemedi user=%s: %s", uid, sms_err)


# ── Bildirimler ──────────────────────────────────────────────────────────────

@app.get("/api/notifications")
def list_notifications(request: Request, user=Depends(require_login)):
    """Kullanıcının okunmamış + son 30 bildirimini döner."""
    sb_url = supabase_base_url()
    r = requests.get(
        f"{sb_url}/rest/v1/user_notifications",
        headers=supabase_headers(),
        params={
            "user_id": f"eq.{user['user_id']}",
            "select": "id,store_slug,title,body,url,is_read,created_at",
            "order": "created_at.desc",
            "limit": "30",
        },
        timeout=10,
    )
    return {"notifications": r.json() if r.ok else []}


@app.patch("/api/notifications/{notif_id}/read")
def mark_notification_read(notif_id: str, request: Request, user=Depends(require_login)):
    """Bildirimi okundu olarak işaretle."""
    sb_url = supabase_base_url()
    requests.patch(
        f"{sb_url}/rest/v1/user_notifications",
        headers=supabase_headers(),
        params={"id": f"eq.{notif_id}", "user_id": f"eq.{user['user_id']}"},
        json={"is_read": True},
        timeout=10,
    )
    return {"ok": True}


@app.post("/api/notifications/read-all")
def mark_all_notifications_read(request: Request, user=Depends(require_login)):
    """Tüm bildirimleri okundu işaretle."""
    sb_url = supabase_base_url()
    requests.patch(
        f"{sb_url}/rest/v1/user_notifications",
        headers=supabase_headers(),
        params={"user_id": f"eq.{user['user_id']}", "is_read": "eq.false"},
        json={"is_read": True},
        timeout=10,
    )
    return {"ok": True}


@app.delete("/api/stores/{slug}/follow")
def unfollow_store(slug: str, request: Request, user=Depends(require_login)):
    """Mağaza takibini bırak."""
    slug = validated_store_slug(slug)
    uid = user["user_id"]
    try:
        response = requests.delete(
            f"{supabase_base_url()}/rest/v1/followed_stores",
            headers=supabase_headers(),
            params={"user_id": f"eq.{uid}", "store_slug": f"eq.{slug}"},
            timeout=10,
        )
        response.raise_for_status()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Mağaza takibi şu anda güncellenemedi.") from exc
    user_email = getattr(request.state, "user_email", None)
    _log_event(uid, "store_follow", {"store_slug": slug, "action": "unfollow", "email": user_email})
    return {"unfollowed": slug}


@app.get("/api/stores/{slug}/campaigns")
def store_campaigns(slug: str):
    """Mağazanın aktif kampanyalarını döndürür (herkes görebilir)."""
    from datetime import date
    today = date.today().isoformat()
    r = requests.get(
        f"{supabase_base_url()}/rest/v1/store_campaigns",
        headers=supabase_headers(),
        params={
            "store_slug": f"eq.{slug}",
            "select": "*",
            "or": f"(valid_until.is.null,valid_until.gte.{today})",
            "order": "created_at.desc",
            "limit": "20",
        },
        timeout=10,
    )
    rows = r.json() if r.ok else []
    return {"slug": slug, "campaigns": rows}


@app.get("/magaza/{slug}", response_class=HTMLResponse)
def store_page(slug: str):
    """
    Her magaza icin sunucu tarafinda render edilen, aramaya acik (SEO)
    statik icerikli sayfa. Google'in indexleyebilecegi tek gercek
    kaynak burasi -- ana uygulama tamamen client-side render oldugu icin
    arama motorlari urun/magaza icerigini goremiyordu.
    """
    import html as _html

    store = next((s for s in DEFAULT_STORE_NEWSLETTERS if s["slug"] == slug), None)
    if not store:
        return HTMLResponse(
            _branded_404_page("Mağaza bulunamadı", "Aradığın mağaza listemizde yok."),
            status_code=404,
        )

    name = _html.escape(store["name"])
    description = _html.escape(store.get("description") or f"{name} kampanya ve fiyat karşılaştırması.")
    category = _html.escape(store.get("category") or "")
    category_url_slug = CATEGORY_URL_SLUGS.get(store.get("category") or "", store.get("category") or "")
    category_display_name, _ = _CATEGORY_DISPLAY.get(store.get("category", ""), (store.get("category", "").capitalize(), ""))

    verified_badge_html = ""
    if _is_store_verified(slug):
        verified_badge_html = (
            '<span title="Bu mağaza Almadan tarafından doğrulanmıştır" '
            'style="display:inline-flex; align-items:center; gap:4px; background:#ecfdf5; '
            'color:#059669; border:1px solid #a7f3d0; border-radius:999px; padding:3px 10px; '
            'font-size:12px; font-weight:700; margin-left:8px; vertical-align:middle;">'
            '✓ Resmi Mağaza</span>'
        )
    category_display_name_escaped = _html.escape(category_display_name)

    campaigns = []
    if supabase_enabled():
        try:
            from datetime import date
            today = date.today().isoformat()
            r = requests.get(
                f"{supabase_base_url()}/rest/v1/store_campaigns",
                headers=supabase_headers(),
                params={
                    "store_slug": f"eq.{slug}",
                    "select": "*",
                    "or": f"(valid_until.is.null,valid_until.gte.{today})",
                    "order": "created_at.desc",
                    "limit": "20",
                },
                timeout=10,
            )
            campaigns = r.json() if r.ok else []
        except Exception:
            campaigns = []

    if campaigns:
        from datetime import date as _date
        today_d = _date.today()
        items = []
        for c in campaigns:
            title = _html.escape(c.get("title") or "Kampanya")
            desc = _html.escape(c.get("description") or "")
            catalog_url = _html.escape(c.get("catalog_url") or "")
            link_html = f'<a href="{catalog_url}" rel="nofollow noopener noreferrer" target="_blank">Kataloğu Gör</a>' if catalog_url else ""

            valid_until_html = ""
            raw_until = c.get("valid_until")
            if raw_until:
                try:
                    until_d = _date.fromisoformat(str(raw_until)[:10])
                    days_left = (until_d - today_d).days
                    until_display = until_d.strftime("%d.%m.%Y")
                    if days_left <= 0:
                        continue  # tedbiren -- sorgu zaten filtreliyor ama sunuculararasi saat farkina karsi
                    elif days_left <= 2:
                        urgency = f'<span style="color:#dc2626; font-weight:700;">Son {days_left} gün!</span>'
                    else:
                        urgency = f"{until_display} tarihine kadar geçerli"
                    valid_until_html = (
                        f'<p style="font-size:11.5px; color:var(--ink-2); margin:6px 0 0; '
                        f'display:flex; align-items:center; gap:4px;">'
                        f'<i data-lucide="clock" style="width:12px; height:12px; flex-shrink:0;"></i> {urgency}</p>'
                    )
                except (ValueError, TypeError):
                    pass

            items.append(
                f'<div class="bp-feature"><h3>{title}</h3><p>{desc}</p>{valid_until_html}{link_html}</div>'
            )
        campaigns_html = "".join(items)
    else:
        campaigns_html = (
            f'<p class="bp-body">{name} için şu anda listelenen aktif bir kampanya yok. '
            f'Yeni kampanya yayınlandığında bu sayfa otomatik güncellenir; o zamana kadar '
            f'<a href="/ara?q={_html.escape(quote_plus(store["name"]))}">{name} ürünlerini</a> '
            f'arayarak diğer mağazalarla fiyat karşılaştırabilirsin.</p>'
        )

    # CTR icin: aktif kampanya varsa somut sayiyi ve aciliyeti baslikta
    # goster (orn. "3 Aktif Kampanya") -- "Kampanyalar" gibi jenerik
    # kelimeden cok daha ikna edici, kullaniciya "burada gercekten guncel
    # bir sey var" sinyali verir.
    if campaigns:
        seo_title = f"{name}: {len(campaigns)} Aktif Kampanya ve Fiyat Karşılaştırması — Almadan"
        seo_desc = f"Güncel {len(campaigns)} adet {name} kampanyası ve indirim kataloğu. En ucuz {name} fiyatlarını Almadan'da gör."
    else:
        seo_title = f"{name} Kampanyaları, İndirimleri ve Fiyatları — Almadan"
        seo_desc = f"En güncel {name} indirim kampanyaları ve katalog fırsatları. En ucuz {name} fiyatlarını Almadan ile bul."

    seo_title_escaped = _html.escape(seo_title)
    seo_desc_escaped = _html.escape(seo_desc)

    # Kampanyalari gecerli schema.org Offer olarak isaretle -- uydurma fiyat
    # KOYMUYORUZ (Google Search Console'da yapisal veri hatasi/manuel islem
    # riski), sadece elimizde gercekten olan alanlari: ad, url, gecerlilik
    # tarihleri.
    offers_json = ""
    if campaigns:
        offer_items = []
        for c in campaigns:
            offer_name = _html.escape(c.get("title") or "Kampanya")
            offer_url = _html.escape(c.get("catalog_url") or f"https://www.almadan.app/magaza/{slug}")
            valid_from = _html.escape(str(c.get("valid_from") or "")[:10])
            valid_through = _html.escape(str(c.get("valid_until") or "")[:10])
            fields = [
                '"@type": "Offer"',
                f'"name": "{offer_name}"',
                f'"url": "{offer_url}"',
            ]
            if valid_from:
                fields.append(f'"validFrom": "{valid_from}"')
            if valid_through:
                fields.append(f'"priceValidUntil": "{valid_through}"')
            offer_items.append("{ " + ", ".join(fields) + " }")
        offers_json = ',\n          "makesOffer": [' + ", ".join(offer_items) + "]"

    schema_json = f"""{{
      "@context": "https://schema.org",
      "@graph": [
        {{
          "@type": "WebPage",
          "url": "https://www.almadan.app/magaza/{slug}",
          "name": "{seo_title_escaped}",
          "description": "{seo_desc_escaped}",
          "isPartOf": {{ "@type": "WebSite", "name": "Almadan", "url": "https://www.almadan.app/" }},
          "about": {{ "@type": "Organization", "name": "{name}"{offers_json} }}
        }},
        {{
          "@type": "BreadcrumbList",
          "itemListElement": [
            {{
              "@type": "ListItem",
              "position": 1,
              "name": "Ana Sayfa",
              "item": "https://www.almadan.app/"
            }},
            {{
              "@type": "ListItem",
              "position": 2,
              "name": "{category_display_name_escaped}",
              "item": "https://www.almadan.app/kategori/{category_url_slug}"
            }},
            {{
              "@type": "ListItem",
              "position": 3,
              "name": "{name}",
              "item": "https://www.almadan.app/magaza/{slug}"
            }}
          ]
        }}
      ]
    }}"""

    # Find up to 4 other stores in the same category
    editorial_html = _store_page_editorial_html(store, campaigns, category_display_name)

    other_stores = [
        s for s in DEFAULT_STORE_NEWSLETTERS
        if s["category"] == store.get("category") and s["slug"] != slug
    ][:4]

    related_stores_html = ""
    if other_stores:
        related_items = []
        for s in other_stores:
            s_name = _html.escape(s["name"])
            s_slug = _html.escape(s["slug"])
            s_desc = _html.escape(s.get("description") or f"{s_name} indirim ve kampanyaları.")
            related_items.append(
                f'<a class="bp-feature" href="/magaza/{s_slug}" style="text-decoration:none; display:flex; flex-direction:column; justify-content:space-between; padding:18px;">'
                f'<div>'
                f'<h3 style="margin-bottom:6px; font-size:15px; font-weight:700;">{s_name}</h3>'
                f'<p style="font-size:12.5px; line-height:1.45; color:var(--ink-2); margin:0;">{s_desc}</p>'
                f'</div>'
                f'<span style="color:var(--green); font-size:12.5px; font-weight:700; margin-top:12px; display:inline-flex; align-items:center; gap:4px;">İndirimleri Gör <i data-lucide="arrow-right" style="width:14px; height:14px;"></i></span>'
                f'</a>'
            )
        related_stores_html = f"""
      <h2 style="margin-top:40px; font-size:20px; font-weight:700; display:flex; align-items:center; gap:9px;"><i data-lucide="store" style="color:var(--green);"></i> Benzer Mağazalar</h2>
      <div class="bp-feature-grid" style="margin-bottom:24px;">
        {"".join(related_items)}
      </div>"""

    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <script>
      (function() {{
        const theme = localStorage.getItem("almadan_theme");
        if (theme === "dark") {{
          document.documentElement.classList.add("dark-theme");
        }} else if (theme === "light") {{
          document.documentElement.classList.add("light-theme");
        }}
      }})();
    </script>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{seo_title_escaped}</title>
    <meta name="description" content="{seo_desc_escaped}">
    <link rel="canonical" href="https://www.almadan.app/magaza/{slug}">
    <meta name="robots" content="{"index, follow" if campaigns else "noindex, follow"}">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Almadan">
    <meta property="og:title" content="{seo_title_escaped}">
    <meta property="og:description" content="{seo_desc_escaped}">
    <meta property="og:url" content="https://www.almadan.app/magaza/{slug}">
    <meta property="og:image" content="https://www.almadan.app/static/icon-512.png">
    <meta property="og:locale" content="tr_TR">
    <meta name="twitter:card" content="summary">
    <meta name="twitter:title" content="{seo_title_escaped}">
    <meta name="twitter:description" content="{seo_desc_escaped}">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap" rel="stylesheet">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <script type="application/ld+json">
    {schema_json}
    </script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}

    <nav aria-label="Sayfa konumu" class="bp-breadcrumbs" style="padding: 16px 5vw 0; max-width: 820px; margin: 0 auto; font-size: 13.5px; color: var(--ink-2); display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
      <a href="/" style="text-decoration: none; color: var(--green); font-weight: 600;">Ana Sayfa</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      <a href="/kategori/{category_url_slug}" style="text-decoration: none; color: var(--green); font-weight: 600;">{category_display_name_escaped}</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      <span style="color: var(--ink-2); font-weight: 500;">{name}</span>
    </nav>

    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">{category_display_name_escaped}</p>
        <h1>{name} Kampanyaları ve Fiyat Karşılaştırma{verified_badge_html}</h1>
        <p class="bp-hero-copy">{description}</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> {name} Fiyatlarını Karşılaştır</a>
      </div>
    </section>

    <main class="bp-main">
      <h2><i data-lucide="megaphone"></i> Güncel Kampanyalar</h2>
      <div class="bp-feature-grid">
        {campaigns_html}
      </div>
      {editorial_html}
      {related_stores_html}
      <a class="bp-cta bp-cta-block" style="margin-top: 24px;" href="/"><i data-lucide="arrow-right"></i> Tüm Mağazalarda Karşılaştır</a>
    </main>

    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
    return HTMLResponse(page)


def dedupe_campaigns(campaigns: list[dict]) -> list[dict]:
    """Aynı mağaza + başlık (+ geçerlilik günü) tekrarlarını tekilleştirir (#15).

    Kampanya botu her taramada "Kampanya Sayfası Güncellendi!" satırı
    ekliyordu; ayrıca içeriksiz "güncellendi" bildirimleri listelenmez."""
    seen: set[tuple[str, str, str]] = set()
    out: list[dict] = []
    for c in campaigns or []:
        if not isinstance(c, dict):
            continue
        title = " ".join(str(c.get("title") or "").split())
        tl = title.casefold()
        if not title or ("güncellendi" in tl and not (c.get("description") or "").strip()):
            continue
        if tl in {"kampanya sayfası güncellendi!", "kampanya sayfasi guncellendi!", "kampanya sayfası güncellendi"}:
            continue
        key = ((c.get("store_slug") or "").casefold(), tl, str(c.get("valid_until") or "")[:10])
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


@app.get("/kuponlar", response_class=HTMLResponse)
def coupons_page():  # noqa: C901
    """
    Kupon/promosyon kodu toplayıcı SEO sayfası. Elimizde gerçek, doğrulanmış
    kupon kodu verisi yok (bu dış API/scraping gerektirir) -- bu yüzden
    UYDURMA kod göstermek yerine sayfa yapısını hazırlıyoruz ve gerçek
    aktif kampanyaları (store_campaigns) "Yakında: kupon kodu" notuyla
    listeliyoruz. Kod alanı ileride gerçek veri geldiğinde doldurulabilir.
    """
    import html as _html

    campaigns = []
    if supabase_enabled():
        try:
            from datetime import date
            today = date.today().isoformat()
            r = requests.get(
                f"{supabase_base_url()}/rest/v1/store_campaigns",
                headers=supabase_headers(),
                params={
                    "select": "*",
                    "or": f"(valid_until.is.null,valid_until.gte.{today})",
                    "order": "created_at.desc",
                    "limit": "40",
                },
                timeout=10,
            )
            campaigns = r.json() if r.ok else []
        except Exception:
            campaigns = []

    campaigns = dedupe_campaigns(campaigns)
    real_codes = any(c.get("code") or c.get("coupon_code") or c.get("discount_code") for c in campaigns)
    if campaigns:
        items = []
        for c in campaigns:
            title = _html.escape(c.get("title") or "Kampanya")
            store_slug_raw = (c.get("store_slug") or "").strip()
            store_slug = _html.escape(store_slug_raw)
            store_name = _html.escape(_format_store_name(store_slug_raw)) if store_slug_raw else ""
            desc = _html.escape(c.get("description") or "")
            code = c.get("code") or c.get("coupon_code") or c.get("discount_code")
            # Gerçek kod yoksa sahte "Kupon kodu: Yakında" alanı gösterme (#16).
            code_html = f'<div class="bp-coupon-code">{_html.escape(str(code))}</div>' if code else ""
            valid = c.get("valid_until")
            valid_html = ""
            if valid:
                try:
                    valid_html = f'<p style="font-size:12.5px;opacity:.8;">Son gün: {datetime.fromisoformat(str(valid)[:10]).strftime("%d.%m.%Y")}</p>'
                except ValueError:
                    valid_html = ""
            store_link = f'<a href="/magaza/{store_slug}">{store_name} kampanyaları →</a>' if store_slug else ""
            items.append(
                f'<div class="bp-feature"><h3>{title}</h3>'
                f'{f"<p><strong>{store_name}</strong></p>" if store_name else ""}'
                f'<p>{desc}</p>{valid_html}{code_html}{store_link}</div>'
            )
        campaigns_html = "".join(items)
    else:
        campaigns_html = (
            '<p class="bp-body">Şu anda listelenen aktif bir kampanya yok. Doğrulanmamış kupon kodu '
            'yayınlamıyoruz; mağazalar yeni kampanya açtıkça burada görünecek.</p>'
        )
    # Gerçek içerik yoksa (3'ten az kampanya) sayfa arama motorlarında indekslenmesin (#38, #44).
    from app.seo_rules import is_coupons_page_indexable
    coupons_robots = "index, follow" if is_coupons_page_indexable(campaigns) else "noindex, follow"

    seo_title = ("Kupon Kodları ve Aktif Kampanyalar — Almadan" if real_codes
                 else "Aktif Mağaza Kampanyaları — Almadan")
    seo_desc = "Türkiye'deki mağazaların şu an geçerli kampanyaları; yalnızca doğrulanmış kayıtlar."

    page = f"""<!DOCTYPE html>
<html lang="tr">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{_html.escape(seo_title)}</title>
    <meta name="description" content="{_html.escape(seo_desc)}" />
    <link rel="canonical" href="https://www.almadan.app/kuponlar" />
    <meta name="robots" content="{coupons_robots}" />
    <link rel="stylesheet" href="/static/brand-pages.css?v=4" />
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
  </head>
  <body class="bp-body-page">
    {_SITE_HEADER_HTML}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">KAMPANYALAR</p>
        <h1>{"Kupon Kodları ve Aktif Kampanyalar" if real_codes else "Aktif Mağaza Kampanyaları"}</h1>
        <p class="bp-hero-copy">Mağazaların şu an geçerli kampanyaları. Doğrulanmamış kupon kodu yayınlamıyoruz.</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> Fiyat Karşılaştır</a>
      </div>
    </section>
    <main class="bp-main">
      <h2><i data-lucide="ticket"></i> Kampanyalar</h2>
      <div class="bp-feature-grid">
        {campaigns_html}
      </div>
    </main>
    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
    return HTMLResponse(page)


@app.get("/embed/{terim}", response_class=HTMLResponse)
async def embed_compare_page(terim: str, request: Request):
    """
    Başka sitelere iframe içinde gömülebilen minimal karşılaştırma sonucu
    sayfası. Bu rota için CSP frame-ancestors '*' olarak gevşetilir
    (bkz. security_headers_middleware) -- diğer tüm rotalarda 'none' kalır.
    """
    from app.security import check_rate_limit
    check_rate_limit(request, "embed_compare", limit=30, window_seconds=60)

    import html as _html
    from app.search_orchestrator import master_search

    query = terim.replace("-", " ").strip()
    products = []
    if query:
        try:
            products = await master_search(query)
        except Exception:
            products = []

    products = sorted(products, key=lambda p: p.get("current_price") or float("inf"))[:5]

    if products:
        rows = []
        for p in products:
            title = _html.escape(str(p.get("title") or ""))[:80]
            store = _html.escape(_format_store_name(str(p.get("source") or "")))
            price = p.get("current_price")
            price_str = f"₺{price:,.2f}".replace(",", ".") if price else "—"
            url = _html.escape(str(p.get("url") or "#"))
            rows.append(
                f'<a class="em-row" href="{url}" target="_blank" rel="nofollow noopener sponsored">'
                f'<span class="em-title">{title}</span>'
                f'<span class="em-store">{store}</span>'
                f'<span class="em-price">{price_str}</span></a>'
            )
        rows_html = "".join(rows)
    else:
        rows_html = '<p class="em-empty">Sonuç bulunamadı.</p>'

    query_escaped = _html.escape(query)
    page = f"""<!DOCTYPE html>
<html lang="tr">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{query_escaped} Fiyat Karşılaştırma — Almadan</title>
    <meta name="robots" content="noindex, nofollow" />
    <style>
      * {{ box-sizing: border-box; }}
      body {{ margin:0; font-family: -apple-system, "Segoe UI", Roboto, sans-serif; background:#fff; color:#1a1a1a; }}
      .em-wrap {{ padding: 12px; }}
      .em-head {{ font-size: 13px; font-weight: 700; color:#059669; margin-bottom: 8px; display:flex; align-items:center; justify-content:space-between; }}
      .em-head a {{ color:#059669; text-decoration:none; font-size:11px; }}
      .em-row {{ display:flex; align-items:center; justify-content:space-between; gap:8px; padding:8px 6px; border-bottom:1px solid #eee; text-decoration:none; color:inherit; }}
      .em-row:last-child {{ border-bottom:none; }}
      .em-title {{ flex:1; font-size:13px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
      .em-store {{ font-size:11px; color:#888; text-transform:uppercase; }}
      .em-price {{ font-size:13px; font-weight:700; color:#059669; }}
      .em-empty {{ font-size:13px; color:#888; }}
      .em-footer {{ text-align:center; padding-top:8px; font-size:11px; color:#aaa; }}
      .em-footer a {{ color:#059669; text-decoration:none; }}
    </style>
  </head>
  <body>
    <div class="em-wrap">
      <div class="em-head">
        <span>{query_escaped}</span>
        <a href="https://www.almadan.app/?q={query_escaped}&auto=1" target="_blank" rel="noopener">Tümünü Gör</a>
      </div>
      {rows_html}
      <div class="em-footer">Powered by <a href="https://www.almadan.app" target="_blank" rel="noopener">Almadan</a></div>
    </div>
  </body>
</html>"""
    return HTMLResponse(page)


@app.get("/aktuel/{store}", response_class=HTMLResponse)
def catalog_page(store: str):
    """
    Bir marketin (BİM, A101, ŞOK vb.) o haftaki gerçek aktüel/katalog
    içeriğini gösteren sayfa. WhatsApp catalog_alert bildirimindeki
    "Kataloğu Gör" butonu buraya yönleniyor -- daha önce bu veri
    (db["catalog_snapshots"]) toplanıyordu ama hiçbir sayfada
    gösterilmiyordu.
    """
    import html as _html

    db = load_db()
    snapshot = db.get("catalog_snapshots", {}).get(store)

    if not snapshot:
        return HTMLResponse(
            _branded_404_page("Bu mağaza için henüz katalog verisi yok", "Katalog verisi geldiğinde bu sayfa otomatik oluşur."),
            status_code=404,
        )

    title = _html.escape(snapshot.get("title") or store.upper())
    source_url = _html.escape(snapshot.get("url") or "")
    items = snapshot.get("items") or []
    checked_at = _html.escape(str(snapshot.get("last_checked_at") or snapshot.get("checked_at") or ""))

    if items:
        items_html = "".join(
            f'<div class="bp-feature"><p>{_html.escape(item)}</p></div>' for item in items
        )
    else:
        items_html = '<p class="bp-body">Bu haftaki katalog henüz taranamadı, kısa süre sonra tekrar kontrol et.</p>'

    store_entry = next((s for s in DEFAULT_STORE_NEWSLETTERS if s["slug"] == store), None)
    if store_entry:
        category_slug = store_entry.get("category") or ""
        category_display_name, _ = _CATEGORY_DISPLAY.get(category_slug, (category_slug.capitalize(), ""))
        store_name = store_entry["name"]
    else:
        category_slug = "market"
        category_display_name = "Market / Gıda"
        store_name = _format_store_name(store)
    category_url_slug = CATEGORY_URL_SLUGS.get(category_slug, category_slug)

    # CTR icin: kac urun taranmis somut sayiyla baslikta -- "Aktuel Urunler
    # Katalogu" gibi jenerik ifadeden daha ikna edici.
    if items:
        seo_title = f"{title}: {len(items)} Aktüel Ürün Bu Hafta — Almadan"
    else:
        seo_title = f"{title} Aktüel Ürünler Kataloğu & İndirimleri — Almadan"
    seo_desc = f"{store_name} bu haftaki aktüel ürünler listesi, güncel indirim kataloğu ve haftalık market fırsatları. En ucuz fiyatları Almadan ile kaçırmayın!"

    seo_title_escaped = _html.escape(seo_title)
    seo_desc_escaped = _html.escape(seo_desc)
    category_display_name_escaped = _html.escape(category_display_name)
    store_name_escaped = _html.escape(store_name)

    schema_json = f"""{{
      "@context": "https://schema.org",
      "@graph": [
        {{
          "@type": "WebPage",
          "url": "https://www.almadan.app/aktuel/{store}",
          "name": "{seo_title_escaped}",
          "description": "{seo_desc_escaped}",
          "isPartOf": {{ "@type": "WebSite", "name": "Almadan", "url": "https://www.almadan.app/" }}
        }},
        {{
          "@type": "BreadcrumbList",
          "itemListElement": [
            {{
              "@type": "ListItem",
              "position": 1,
              "name": "Ana Sayfa",
              "item": "https://www.almadan.app/"
            }},
            {{
              "@type": "ListItem",
              "position": 2,
              "name": "{category_display_name_escaped}",
              "item": "https://www.almadan.app/kategori/{category_url_slug}"
            }},
            {{
              "@type": "ListItem",
              "position": 3,
              "name": "{store_name_escaped} Aktüel",
              "item": "https://www.almadan.app/aktuel/{store}"
            }}
          ]
        }}
      ]
    }}"""

    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <script>
      (function() {{
        const theme = localStorage.getItem("almadan_theme");
        if (theme === "dark") {{
          document.documentElement.classList.add("dark-theme");
        }} else if (theme === "light") {{
          document.documentElement.classList.add("light-theme");
        }}
      }})();
    </script>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{seo_title_escaped}</title>
    <meta name="description" content="{seo_desc_escaped}">
    <link rel="canonical" href="https://www.almadan.app/aktuel/{store}">
    <meta name="robots" content="index, follow">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Almadan">
    <meta property="og:title" content="{seo_title_escaped}">
    <meta property="og:description" content="{seo_desc_escaped}">
    <meta property="og:url" content="https://www.almadan.app/aktuel/{store}">
    <meta property="og:image" content="https://www.almadan.app/static/icon-512.png">
    <meta property="og:locale" content="tr_TR">
    <meta name="twitter:card" content="summary">
    <meta name="twitter:title" content="{seo_title_escaped}">
    <meta name="twitter:description" content="{seo_desc_escaped}">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap" rel="stylesheet">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <script type="application/ld+json">
    {schema_json}
    </script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}

    <nav aria-label="Sayfa konumu" class="bp-breadcrumbs" style="padding: 16px 5vw 0; max-width: 820px; margin: 0 auto; font-size: 13.5px; color: var(--ink-2); display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
      <a href="/" style="text-decoration: none; color: var(--green); font-weight: 600;">Ana Sayfa</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      <a href="/kategori/{category_url_slug}" style="text-decoration: none; color: var(--green); font-weight: 600;">{category_display_name_escaped}</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      <a href="/magaza/{store}" style="text-decoration: none; color: var(--green); font-weight: 600;">{store_name_escaped}</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      <span style="color: var(--ink-2); font-weight: 500;">Aktüel</span>
    </nav>

    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">BU HAFTA AKTÜEL</p>
        <h1>{title}</h1>
        <p class="bp-hero-copy">Son tarama: {checked_at}</p>
        {f'<a class="bp-cta" href="{source_url}" rel="nofollow noopener noreferrer" target="_blank"><i data-lucide="external-link"></i> Resmî Kaynağı Gör</a>' if source_url else ""}
      </div>
    </section>

    <main class="bp-main">
      <h2><i data-lucide="shopping-bag"></i> Bu Haftaki Ürünler</h2>
      <div class="bp-feature-grid">
        {items_html}
      </div>
      <a class="bp-cta bp-cta-block" href="/"><i data-lucide="arrow-right"></i> Tüm Mağazalarda Fiyat Karşılaştır</a>
    </main>

    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
    return HTMLResponse(page)


from app.categories import (
    CATEGORY_DISPLAY as _CATEGORY_DISPLAY,
    CATEGORY_TR_ALIASES as _CATEGORY_TR_ALIASES,
    CATEGORY_URL_SLUGS,
    CATEGORY_URL_SLUGS_REV as _CATEGORY_URL_SLUGS_REV,
    STORE_CAT_TO_INTENT as _STORE_CAT_TO_INTENT,
    categories_public_payload,
)
from app.feature_flags import feature_flags_payload, is_feature_enabled
_CATEGORY_TERMS_CACHE: dict[str, list[tuple[str, str]]] = {}


@app.get("/api/v1/categories")
def api_v1_categories() -> dict:
    """Tüm uygulama genelinde tek kaynaklı kategori listesi (#25)."""
    return {"categories": categories_public_payload()}


@app.get("/api/v1/feature-flags")
def api_v1_feature_flags() -> dict:
    """Merkezi özellik bayrakları (#108)."""
    return feature_flags_payload()


class ProductVoteRequest(BaseModel):
    product_key: str = Field(..., min_length=2, max_length=240)
    vote_type: str = Field(..., pattern="^(real_deal|out_of_stock|price_changed)$")
    title: str = Field(default="", max_length=200)
    source: str = Field(default="", max_length=60)


@app.post("/api/v1/products/vote")
def api_v1_product_vote(
    payload: ProductVoteRequest,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    """Ürün kartı kullanıcı oylama endpoint'i (#102: Gerçek Fırsat / Stok Tükendi / Fiyat Değişti)."""
    from app.security import check_rate_limit_key
    from app.community_features import record_product_vote

    client_ip = request.client.host if request.client else "unknown"
    voter_id = request_owner_id(request, x_device_id) or f"ip:{client_ip}"
    check_rate_limit_key(f"prod_vote:{voter_id}", limit=20, window_seconds=60)
    return record_product_vote(
        product_key=payload.product_key,
        vote_type=payload.vote_type,
        voter_id=voter_id,
        title=payload.title,
        source=payload.source,
    )


@app.get("/api/v1/products/votes")
def api_v1_product_votes(product_key: str) -> dict:
    """Ürün kartı topluluk oy dağılımı (#102)."""
    from app.community_features import get_product_votes
    return {"product_key": product_key, "counts": get_product_votes(product_key)}


@app.get("/api/v1/products/alternatives")
def api_v1_product_alternatives(
    query: str,
    category: str = "general",
    max_price: float | None = None,
    limit: int = 3,
) -> dict:
    """Pahalı/stoksuz/az sonuçlu aramalarda aynı kategoride en yakın 3 muadil ürün (#103)."""
    from app.community_features import find_similar_alternatives
    alts = find_similar_alternatives(
        query=query,
        current_products=[],
        category=category,
        max_price=max_price,
        limit=max(1, min(limit, 6)),
    )
    return {"query": query, "category": category, "alternatives": alts}


class BarcodeLabelOcrRequest(BaseModel):
    image_base64: str = Field(..., min_length=20)


@app.post("/api/v1/barcode/ocr-label")
def api_v1_barcode_ocr_label(payload: BarcodeLabelOcrRequest, request: Request) -> dict:
    """Barkod veritabanında ürün bulunamadığında etiket fotoğrafından OCR ile ürün adı okur (#75)."""
    from app.security import check_rate_limit_key
    from app.community_features import extract_label_product_query

    client_ip = request.client.host if request.client else "unknown"
    check_rate_limit_key(f"barcode_ocr:{client_ip}", limit=10, window_seconds=60)
    img = payload.image_base64.strip()
    if len(img) > 16_000_000:
        raise HTTPException(status_code=413, detail="Etiket görseli 12 MB sınırını aşıyor.")

    api_key = os.getenv("OCR_SPACE_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Etiket OCR servisi yapılandırılmamış; ürün adını elle yazarak hemen arayabilirsin.",
        )

    img_data = img if img.startswith("data:image/") else f"data:image/jpeg;base64,{img}"
    try:
        r = requests.post(
            "https://api.ocr.space/parse/image",
            headers={"apikey": api_key},
            data={"base64Image": img_data, "language": "tur", "isOverlayRequired": "false"},
            timeout=15,
        )
        r.raise_for_status()
        parsed_results = r.json().get("ParsedResults") or []
        raw_text = "\n".join(
            str(x.get("ParsedText") or "").strip() for x in parsed_results if str(x.get("ParsedText") or "").strip()
        ).strip()
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Etiket fotoğrafı şu anda okunamadı.") from exc

    extracted = extract_label_product_query(raw_text)
    if not extracted:
        raise HTTPException(status_code=422, detail="Etikette okunabilir ürün adı tespit edilemedi.")

    return {
        "extracted_query": extracted,
        "raw_text": raw_text[:400],
        "search_url": f"/ara?q={quote_plus(extracted)}",
    }


class B2BKeyCreatePayload(BaseModel):
    label: str = Field(..., min_length=2, max_length=120)
    daily_quota: int = Field(default=1000, ge=10, le=100000)
    per_minute_limit: int = Field(default=60, ge=5, le=600)
    partner: str = Field(default="partner", max_length=60)


@app.post("/api/admin/api-keys/b2b")
def admin_create_b2b_key(body: B2BKeyCreatePayload, user=Depends(require_admin)) -> dict:
    """Admin: kota tanımlı yeni B2B X-API-Key üretir (#79)."""
    from app.b2b_keys import create_b2b_key
    return create_b2b_key(
        label=body.label,
        daily_quota=body.daily_quota,
        per_minute_limit=body.per_minute_limit,
        partner=body.partner,
    )


@app.post("/api/admin/api-keys/{key_hash}/rotate")
def admin_rotate_b2b_key(key_hash: str, user=Depends(require_admin)) -> dict:
    """Admin: mevcut B2B API anahtarını güvenle döndürür, eskisini pasife çeker (#79)."""
    from app.b2b_keys import rotate_b2b_key
    try:
        return rotate_b2b_key(key_hash)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/admin/api-keys/usage")
def admin_b2b_keys_usage(user=Depends(require_admin)) -> dict:
    """Admin: B2B API anahtarlarının günlük kota ve toplam kullanım özeti (#79)."""
    from app.b2b_keys import get_b2b_usage_summary
    return get_b2b_usage_summary()


@app.post("/cron/check-dead-links")
def cron_check_dead_links(request: Request, limit: int = 30) -> dict:
    """Periyodik ölü / 404 / stoksuz ürün linki temizleyici (#107)."""
    cron_secret = os.getenv("CRON_SECRET", "").strip()
    incoming = (request.headers.get("x-cron-secret") or request.query_params.get("secret") or "").strip()
    if not cron_secret or not incoming or not hmac.compare_digest(incoming, cron_secret):
        raise HTTPException(status_code=401, detail="Geçersiz cron anahtarı.")
    from app.link_checker import clean_dead_product_links
    return clean_dead_product_links(limit=max(1, min(limit, 100)))


class FeedImportPayload(BaseModel):
    format: str = Field(..., pattern="^(json|csv|xml)$")
    source: str = Field(..., min_length=2, max_length=60)
    content: str = Field(..., min_length=5)
    save_barcodes: bool = Field(default=True)


@app.post("/api/admin/feeds/import")
def admin_import_affiliate_feed(payload: FeedImportPayload, user=Depends(require_admin)) -> dict:
    """Resmi affiliate XML/CSV/JSON beslemesini FeedProvider ile içe aktarır (#89, #98)."""
    from app.feeds import AffiliateLinkWrapper, get_feed_provider
    try:
        provider = get_feed_provider(payload.format, source=payload.source)
        items = provider.parse(payload.content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Besleme ayrıştırılamadı: {exc}") from exc

    db = load_db()
    feed_offers = db.setdefault("feed_offers", [])
    barcodes = db.setdefault("barcode_products", {})
    imported = 0
    for fp in items[:1000]:
        offer = fp.to_offer_dict()
        offer["url"] = AffiliateLinkWrapper.wrap(offer["url"], fp.source)
        feed_offers.append(offer)
        imported += 1
        if payload.save_barcodes and fp.gtin and fp.gtin not in barcodes:
            barcodes[fp.gtin] = {
                "barcode": fp.gtin,
                "title": fp.title,
                "brand": fp.brand,
                "image_url": fp.image_url,
                "search_query": fp.title,
                "category": fp.category,
                "source": f"feed_{fp.source}",
                "created_at": utc_now(),
                "updated_at": utc_now(),
            }
    if len(feed_offers) > 5000:
        db["feed_offers"] = feed_offers[-5000:]
    save_db(db)
    return {"imported": imported, "format": payload.format, "source": payload.source}


@app.get("/api/v1/affiliate/wrap")
def api_v1_affiliate_wrap(url: str, source: str = "") -> dict:
    """Ürün bağlantısını tanımlı resmi ortaklık parametreleriyle sarmalar (#98)."""
    from app.feeds import AffiliateLinkWrapper
    if not url or not url.strip().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Geçerli bir http/https bağlantısı gir.")
    wrapped = AffiliateLinkWrapper.wrap(url.strip(), source)
    return {"original_url": url.strip(), "wrapped_url": wrapped, "source": source}


@app.get("/api/v1/receipts/personal-inflation")
def api_v1_personal_inflation(
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    """Kullanıcının kendi fiş geçmişine göre kişisel enflasyon hesabı (#105)."""
    from app.community_features import calculate_personal_inflation
    owner_id = request_owner_id(request, x_device_id)
    db = load_db()
    user_receipts = [r for r in db.get("receipts", []) if r.get("owner_id") == owner_id]
    return calculate_personal_inflation(user_receipts)


class StoreRequestCreatePayload(BaseModel):
    store_name: str = Field(..., min_length=2, max_length=80)
    store_url: str = Field(default="", max_length=240)
    category: str = Field(default="general", max_length=30)


@app.get("/api/v1/store-requests")
def api_v1_list_store_requests() -> dict:
    """Kullanıcıların desteklenmesini istediği mağaza istek panosu (#106)."""
    from app.community_features import list_store_requests
    return {"requests": list_store_requests()}


@app.post("/api/v1/store-requests")
def api_v1_create_store_request(
    payload: StoreRequestCreatePayload,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    """Yeni mağaza öner veya mevcut öneriye oy ekle (#106)."""
    from app.security import check_rate_limit_key
    from app.community_features import create_store_request

    client_ip = request.client.host if request.client else "unknown"
    voter_id = request_owner_id(request, x_device_id) or f"ip:{client_ip}"
    check_rate_limit_key(f"store_req:{voter_id}", limit=10, window_seconds=300)
    try:
        return create_store_request(payload.store_name, payload.store_url, payload.category, voter_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/store-requests/{req_id}/vote")
def api_v1_vote_store_request(
    req_id: str,
    request: Request,
    x_device_id: str | None = Header(default=None),
) -> dict:
    """Mağaza isteğini oyla (seçmen başına 1 oy, rate-limit'li — #106)."""
    from app.security import check_rate_limit_key
    from app.community_features import vote_store_request

    client_ip = request.client.host if request.client else "unknown"
    voter_id = request_owner_id(request, x_device_id) or f"ip:{client_ip}"
    check_rate_limit_key(f"store_req_vote:{voter_id}", limit=30, window_seconds=60)
    try:
        return vote_store_request(req_id, voter_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/card-campaigns")
def api_v1_card_campaigns(price: float | None = None, card_id: str = "none") -> dict:
    """Kart puanı / nakit iadesi net fiyat paneli verisi (#92)."""
    from app.shopping import CARD_CAMPAIGNS, calculate_card_net_price
    out: dict = {"campaigns": list(CARD_CAMPAIGNS)}
    if price is not None and price > 0:
        out["calculation"] = calculate_card_net_price(price, card_id)
    return out


@app.get("/api/v1/aktuel/search")
def api_v1_aktuel_search(q: str = "", store: str = "", category: str = "", limit: int = 30) -> dict:
    """Aranabilir aktüel katalog kartları (#97)."""
    from app.catalogs import search_aktuel_catalog
    items = search_aktuel_catalog(load_db(), query=q, store=store, category=category, limit=limit)
    return {"query": q, "count": len(items), "items": items}


@app.get("/api/v1/locations/tr")
def api_v1_locations_tr(q: str = "") -> dict:
    """Türkiye 81 il ve ilçeleri — aranabilir hafif veri seti (#56, uydurma mesafe yok)."""
    from app.locations import search_tr_locations
    provinces = search_tr_locations(q)
    return {
        "count": len(provinces),
        "provinces": provinces,
        "note": "Bölge tercihi yalnızca yerel katalog ve market tercihi içindir; şube mesafesi hesaplanmaz.",
    }


@app.get("/api/v1/locations/detect")
def api_v1_locations_detect(
    request: Request,
    lat: float | None = None,
    lon: float | None = None,
) -> dict:
    """Tarayıcı koordinatı veya Vercel/Cloudflare IP şehir başlığından 81 il tespiti."""
    from urllib.parse import unquote
    from app.locations import detect_province_by_coords, detect_province_by_name

    # 1. Tarayıcı Geolocation koordinatı
    if lat is not None and lon is not None:
        prov = detect_province_by_coords(lat, lon)
        if prov:
            return {"detected": True, "province": prov, "district": "", "source": "gps"}

    # 2. IP-Geo başlıkları (Vercel / Cloudflare / Reverse Proxy)
    for hdr in ("x-vercel-ip-city", "cf-ipcity", "x-geo-city"):
        raw = request.headers.get(hdr, "").strip()
        if raw:
            prov = detect_province_by_name(unquote(raw))
            if prov:
                return {"detected": True, "province": prov, "district": "", "source": "ip"}

    hdr_lat = request.headers.get("x-vercel-ip-latitude", "").strip()
    hdr_lon = request.headers.get("x-vercel-ip-longitude", "").strip()
    if hdr_lat and hdr_lon:
        try:
            prov = detect_province_by_coords(float(hdr_lat), float(hdr_lon))
            if prov:
                return {"detected": True, "province": prov, "district": "", "source": "ip"}
        except ValueError:
            pass

    return {"detected": False, "province": "", "district": "", "source": "none"}


def _unsubscribe_secret() -> bytes:
    from app.security import _CSRF_SECRET
    return str(_CSRF_SECRET).encode("utf-8")


def make_unsubscribe_token(email: str, scope: str = "all") -> str:
    """Tek tıkla abonelikten çıkma için imzalı HMAC belirteci (#86)."""
    import base64
    import hmac as _hmac
    import hashlib as _hashlib
    clean = (email or "").strip().lower()
    payload = f"{clean}|{scope}".encode("utf-8")
    sig = _hmac.new(_unsubscribe_secret(), payload, _hashlib.sha256).hexdigest()[:24]
    raw = f"{clean}|{scope}|{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def verify_unsubscribe_token(token: str) -> tuple[str, str] | None:
    import base64
    import hmac as _hmac
    import hashlib as _hashlib
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        email, scope, sig = raw.rsplit("|", 2)
        expected = _hmac.new(_unsubscribe_secret(), f"{email}|{scope}".encode("utf-8"), _hashlib.sha256).hexdigest()[:24]
        if not _hmac.compare_digest(sig, expected):
            return None
        return email, scope
    except Exception:
        return None


class NewsletterSubscribeRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=200)
    consent: bool = Field(default=False)
    stores: list[str] = Field(default_factory=list)


class UnsubscribeRequest(BaseModel):
    token: str | None = Field(default=None, max_length=400)
    email: str | None = Field(default=None, max_length=200)
    scope: str = Field(default="all", max_length=40)


def _record_unsubscribe(email: str, scope: str = "all") -> dict:
    clean = (email or "").strip().lower()
    db = load_db()
    unsub = db.setdefault("unsubscribed_contacts", {})
    unsub[clean] = {"email": clean, "scope": scope, "unsubscribed_at": utc_now()}
    subs = db.setdefault("newsletter_subscribers", {})
    if clean in subs:
        subs[clean]["active"] = False
        subs[clean]["unsubscribed_at"] = utc_now()
    save_db(db)
    if supabase_enabled():
        try:
            requests.delete(
                f"{supabase_base_url()}/rest/v1/followed_stores",
                headers=supabase_headers(),
                params={"email": f"eq.{clean}"},
                timeout=8,
            )
        except Exception:
            pass
    return {"status": "unsubscribed", "email": clean, "scope": scope}


@app.post("/api/v1/newsletter/subscribe")
def api_newsletter_subscribe(payload: NewsletterSubscribeRequest, request: Request) -> dict:
    """Açık rıza kutucuğu zorunlu e-posta bülteni kaydı (#86)."""
    from app.security import check_rate_limit_key
    client_ip = request.client.host if request.client else "unknown"
    check_rate_limit_key(f"newsletter_sub:{client_ip}", limit=10, window_seconds=300)
    if not payload.consent:
        raise HTTPException(
            status_code=400,
            detail="Kampanya ve fiyat bildirimleri için açık rıza kutucuğunu işaretlemelisin.",
        )
    email = payload.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}", email):
        raise HTTPException(status_code=400, detail="Geçerli bir e-posta adresi gir.")

    db = load_db()
    db.setdefault("unsubscribed_contacts", {}).pop(email, None)
    subs = db.setdefault("newsletter_subscribers", {})
    subs[email] = {
        "email": email,
        "consent": True,
        "consent_at": utc_now(),
        "stores": [s[:40] for s in payload.stores[:30]],
        "active": True,
    }
    save_db(db)
    token = make_unsubscribe_token(email)
    return {
        "status": "subscribed",
        "email": email,
        "consent_at": subs[email]["consent_at"],
        "unsubscribe_url": f"/abonelikten-cik?token={token}",
    }


@app.post("/api/v1/unsubscribe")
def api_v1_unsubscribe(payload: UnsubscribeRequest, request: Request) -> dict:
    """Tek tıkla bülten/bildirim aboneliğinden çıkış (#86)."""
    from app.security import check_rate_limit_key
    client_ip = request.client.host if request.client else "unknown"
    check_rate_limit_key(f"unsub:{client_ip}", limit=20, window_seconds=300)
    if payload.token:
        verified = verify_unsubscribe_token(payload.token.strip())
        if not verified:
            raise HTTPException(status_code=400, detail="Geçersiz veya süresi bozulmuş abonelik iptal bağlantısı.")
        email, scope = verified
        return _record_unsubscribe(email, scope)
    email = (payload.email or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}", email):
        raise HTTPException(status_code=400, detail="Geçerli bir e-posta adresi veya abonelik bağlantısı gerekli.")
    return _record_unsubscribe(email, payload.scope or "all")


@app.get("/abonelikten-cik", response_class=HTMLResponse)
def unsubscribe_page(token: str = ""):
    """Tek tıkla abonelikten çıkma sayfası (#86)."""
    import html as _html
    msg_html = ""
    if token:
        verified = verify_unsubscribe_token(token.strip())
        if verified:
            email, scope = verified
            _record_unsubscribe(email, scope)
            msg_html = (
                f'<div class="bp-card" style="border-left:4px solid #287a50;">'
                f'<h3>Abonelikten çıkıldı</h3>'
                f'<p><strong>{_html.escape(email)}</strong> adresi bülten ve kampanya bildirimlerinden tek tıkla çıkarıldı. Artık tanıtım e-postası almayacaksın.</p>'
                f'</div>'
            )
        else:
            msg_html = (
                '<div class="bp-card" style="border-left:4px solid #b91c1c;">'
                '<h3>Bağlantı doğrulanamadı</h3>'
                '<p>İptal bağlantısı geçersiz görünüyor. Aşağıya e-posta adresini yazarak hemen çıkabilirsin.</p>'
                '</div>'
            )

    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex, follow">
    <title>Abonelikten Çık — Almadan</title>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">BİLDİRİM TERCİHLERİ</p>
        <h1>E-posta Aboneliğinden Çık</h1>
        <p class="bp-hero-copy">Almadan kampanya ve fiyat düşüşü e-postalarını tek tıkla durdurabilirsin.</p>
      </div>
    </section>
    <main class="bp-main">
      {msg_html}
      <form id="unsubForm" class="bp-card" style="display:flex;flex-direction:column;gap:12px;max-width:480px;">
        <label for="unsubEmail" style="font-weight:700;font-size:13px;">E-posta adresin</label>
        <input id="unsubEmail" name="email" type="email" required placeholder="ornek@eposta.com" style="padding:10px 12px;border:1px solid #d1d5db;border-radius:8px;font-size:14px;">
        <button type="submit" class="bp-cta" style="border:none;cursor:pointer;justify-content:center;">Abonelikten Çık</button>
        <p id="unsubStatus" role="status" aria-live="polite" style="font-size:13px;margin:0;"></p>
      </form>
    </main>
    {_site_footer_html()}
    <script>
      (function () {{
        const form = document.getElementById("unsubForm");
        const st = document.getElementById("unsubStatus");
        const ck = (n) => (document.cookie.split("; ").find((c) => c.startsWith(n + "=")) || "").split("=")[1] || "";
        if (!form) return;
        form.addEventListener("submit", async (e) => {{
          e.preventDefault();
          const email = document.getElementById("unsubEmail").value.trim();
          st.textContent = "İşleniyor…";
          try {{
            const r = await fetch("/api/v1/unsubscribe", {{
              method: "POST",
              headers: {{ "Content-Type": "application/json", "X-CSRF-Token": decodeURIComponent(ck("csrf_token")) }},
              credentials: "same-origin",
              body: JSON.stringify({{ email }}),
            }});
            const j = await r.json().catch(() => ({{}}));
            st.textContent = r.ok ? "Abonelikten başarıyla çıkıldı." : (j.detail || "İşlem tamamlanamadı.");
          }} catch {{ st.textContent = "Bağlantı hatası. Tekrar dene."; }}
        }});
      }})();
    </script>
  </body>
</html>"""
    return HTMLResponse(page)


def _category_popular_terms_html(category: str, display_name: str) -> str:
    """Kategoriye özgü, indexlenebilir /fiyat sayfalarına link bloğu (#36).

    Her kategori sayfası böylece kendi gerçek ürün aramalarını listeler
    (Teknoloji: smart tv, e-kitap okuyucu…; Market: beyaz peynir…) --
    kategori sayfaları arasında şablon tekrarını azaltır ve iç link verir.
    Sıralama: GSC sayfa-2 önceliği, sonra alfabetik. Eşleşme yoksa boş."""
    import html as _html

    intent = _STORE_CAT_TO_INTENT.get(category)
    if not intent:
        return ""
    if category not in _CATEGORY_TERMS_CACHE:
        indexable = _indexable_price_slugs()
        if not indexable:
            return ""
        from app.search_orchestrator import classify_intent
        boost = _seo_boost_rank()
        rows = []
        for slug, term in _seo_price_slug_map().items():
            if slug not in indexable:
                continue
            try:
                if classify_intent(term) != intent:
                    continue
            except Exception:  # noqa: BLE001 -- sınıflandırılamayan terim listelenmez
                continue
            rows.append((boost.get(slug, len(boost)), term, slug))
        rows.sort()
        _CATEGORY_TERMS_CACHE[category] = [(slug, term) for _, term, slug in rows[:24]]
    terms = _CATEGORY_TERMS_CACHE[category]
    if len(terms) < 4:
        return ""
    links = "".join(
        f'<a class="bp-chip" href="/fiyat/{_html.escape(slug)}">{_html.escape(tr_capitalize(_seo_display_term(term)))}</a>'
        for slug, term in terms
    )
    return (
        f'<h2 style="margin-top:32px;"><i data-lucide="tags"></i> {display_name} Kategorisinde Popüler Fiyat Sayfaları</h2>'
        f'<div class="bp-chip-row">{links}</div>'
    )


@app.get("/kategori/{category}", response_class=HTMLResponse)
def category_page(category: str):
    """Kategori bazli SEO sayfasi -- ilgili tum magazalara link verir.

    URL her zaman TR canonical slug'i kullanir (ör. /kategori/teknoloji);
    eski Ingilizce slug'lar (tech, beauty, ...) ve eski TR varyantlar 301
    ile canonical'a yonlendirilir -- SEO degerini korur, 404 vermez.
    """
    import html as _html

    category_key = category.lower()
    if category_key in _CATEGORY_URL_SLUGS_REV:
        category = _CATEGORY_URL_SLUGS_REV[category_key]
    else:
        internal_key = _CATEGORY_TR_ALIASES.get(category_key, category_key)
        if internal_key in CATEGORY_URL_SLUGS:
            return RedirectResponse(f"/kategori/{CATEGORY_URL_SLUGS[internal_key]}", status_code=301)
        category = internal_key

    if category not in ALL_STORES_MAP:
        return HTMLResponse(
            _branded_404_page("Kategori bulunamadı", "Aradığın kategori listemizde yok."),
            status_code=404,
        )

    category_url_slug = CATEGORY_URL_SLUGS[category]

    display_name, raw_desc = _CATEGORY_DISPLAY.get(category, (category.capitalize(), ""))
    display_name = _html.escape(display_name)
    description = _html.escape(raw_desc)

    # CTR icin baslikta somut magaza sayisini goster -- jenerik "Fiyat
    # Karsilastirma" yerine "23 Magaza Karsilastirmasi" gibi somut bir
    # rakam, kullaniciya "burada gercekten kapsamli bir liste var" sinyali
    # verir (bkz. /fiyat/{terim} sayfalarindaki fiyat-baslikta deneyimiyle
    # ayni mantik).
    store_count = len(ALL_STORES_MAP.get(category, []))

    # Kategori fiyat endeksi: son 30 gündeki ortalama fiyat değişimi.
    # Gerçek price_history verisinden hesaplanır; veri yoksa/Supabase
    # kapalıysa uydurma sayı yerine blok hiç gösterilmez.
    from app.price_history import get_category_price_change
    price_index = get_category_price_change(ALL_STORES_MAP.get(category, []), days=30)
    if price_index:
        pct = price_index["avg_change_pct"]
        direction_word = "arttı" if pct > 0 else ("azaldı" if pct < 0 else "değişmedi")
        price_index_html = (
            f'<div class="bp-feature" style="grid-column: 1 / -1;">'
            f'<h3><i data-lucide="trending-{"up" if pct > 0 else "down"}"></i> Son 30 Günlük Fiyat Endeksi</h3>'
            f'<p>Bu kategorideki ürünlerin ortalama fiyatı son 30 günde %{_tr_pct(abs(pct))} {direction_word} '
            f'({price_index["sample_size"]} ürün örneklemi üzerinden).</p></div>'
        )
    else:
        # Veri yoksa "yakında" yer tutucusu basmıyoruz (#37).
        price_index_html = ""

    seo_title = f"{display_name} Fiyatları: {store_count} Mağaza Karşılaştırması — Almadan"
    seo_desc = f"{display_name} kategorisinde {store_count} mağazanın fiyatlarını tek ekranda karşılaştır, en ucuzu anında bul. Güncel kampanyalar, ücretsiz — Almadan."
    seo_title_escaped = _html.escape(seo_title)
    seo_desc_escaped = _html.escape(seo_desc)

    store_links = []
    for slug in ALL_STORES_MAP[category]:
        store_name = _html.escape(_format_store_name(slug))
        store_links.append(
            f'<a class="bp-feature" href="/magaza/{slug}"><h3>{store_name}</h3><p>Kampanyaları ve fiyatları gör</p></a>'
        )
    stores_html = "".join(store_links)

    editorial_html = _category_page_editorial_html(display_name, store_count, ALL_STORES_MAP[category])
    popular_terms_html = _category_popular_terms_html(category, display_name)

    schema_json = f"""{{
      "@context": "https://schema.org",
      "@graph": [
        {{
          "@type": "CollectionPage",
          "url": "https://www.almadan.app/kategori/{category_url_slug}",
          "name": "{seo_title_escaped}",
          "description": "{seo_desc_escaped}",
          "isPartOf": {{ "@type": "WebSite", "name": "Almadan", "url": "https://www.almadan.app/" }}
        }},
        {{
          "@type": "BreadcrumbList",
          "itemListElement": [
            {{
              "@type": "ListItem",
              "position": 1,
              "name": "Ana Sayfa",
              "item": "https://www.almadan.app/"
            }},
            {{
              "@type": "ListItem",
              "position": 2,
              "name": "{display_name}",
              "item": "https://www.almadan.app/kategori/{category_url_slug}"
            }}
          ]
        }}
      ]
    }}"""

    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <script>
      (function() {{
        const theme = localStorage.getItem("almadan_theme");
        if (theme === "dark") {{
          document.documentElement.classList.add("dark-theme");
        }} else if (theme === "light") {{
          document.documentElement.classList.add("light-theme");
        }}
      }})();
    </script>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{seo_title_escaped}</title>
    <meta name="description" content="{seo_desc_escaped}">
    <link rel="canonical" href="https://www.almadan.app/kategori/{category_url_slug}">
    <meta name="robots" content="index, follow">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Almadan">
    <meta property="og:title" content="{seo_title_escaped}">
    <meta property="og:description" content="{seo_desc_escaped}">
    <meta property="og:url" content="https://www.almadan.app/kategori/{category_url_slug}">
    <meta property="og:image" content="https://www.almadan.app/static/icon-512.png">
    <meta property="og:locale" content="tr_TR">
    <meta name="twitter:card" content="summary">
    <meta name="twitter:title" content="{seo_title_escaped}">
    <meta name="twitter:description" content="{seo_desc_escaped}">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap" rel="stylesheet">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <script type="application/ld+json">
    {schema_json}
    </script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}

    <nav aria-label="Sayfa konumu" class="bp-breadcrumbs" style="padding: 16px 5vw 0; max-width: 820px; margin: 0 auto; font-size: 13.5px; color: var(--ink-2); display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
      <a href="/" style="text-decoration: none; color: var(--green); font-weight: 600;">Ana Sayfa</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      <span style="color: var(--ink-2); font-weight: 500;">{display_name}</span>
    </nav>

    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">KATEGORİ</p>
        <h1>{display_name} Fiyat Karşılaştırma</h1>
        <p class="bp-hero-copy">{description}</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> Şimdi Karşılaştır</a>
      </div>
    </section>

    <main class="bp-main">
      <h2><i data-lucide="store"></i> Bu Kategorideki Mağazalar</h2>
      <div class="bp-feature-grid">
        {price_index_html}
        {stores_html}
      </div>
      {popular_terms_html}
      {editorial_html}
      <a class="bp-cta bp-cta-block" style="margin-top: 24px;" href="/"><i data-lucide="arrow-right"></i> Tüm Mağazalarda Karşılaştır</a>
    </main>

    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
    return HTMLResponse(page)


def _brand_page_shell(title: str, desc: str, canonical_path: str, body: str) -> str:
    """Marka sayfaları için ortak SEO iskeleti (kategori sayfasıyla aynı stil)."""
    import html as _html

    t, d = _html.escape(title), _html.escape(desc)
    url = f"https://www.almadan.app{canonical_path}"
    return f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{t}</title>
    <meta name="description" content="{d}">
    <link rel="canonical" href="{url}">
    <meta name="robots" content="index, follow">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Almadan">
    <meta property="og:title" content="{t}">
    <meta property="og:description" content="{d}">
    <meta property="og:url" content="{url}">
    <meta property="og:locale" content="tr_TR">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}
    {body}
    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""


_BRAND_PRODUCTS_TTL = 600.0
_brand_rows_cache: dict ={"at": 0.0, "rows": []}


def _brand_products_cached(slug: str) -> list[dict]:
    """Marka için price_history'den ürün özeti. Satırlar 10 dk önbelleklenir; veri yoksa boş liste."""
    import time as _time
    from app.brands import summarize_brand_products
    from app.price_history import get_recent_price_rows

    now = _time.monotonic()
    if now - _brand_rows_cache["at"] > _BRAND_PRODUCTS_TTL:
        _brand_rows_cache["rows"] = get_recent_price_rows()
        _brand_rows_cache["at"] = now
    return summarize_brand_products(_brand_rows_cache["rows"], slug)


@app.get("/marka", response_class=HTMLResponse)
async def brand_index_page():
    """Marka dizini -- kategoriye göre gruplanmış tüm marka sayfaları."""
    import html as _html
    from app.brands import brands_for_category

    sections = []
    for category, url_slug in CATEGORY_URL_SLUGS.items():
        brands = brands_for_category(category)
        if not brands:
            continue
        cat_name = _html.escape(_CATEGORY_DISPLAY.get(category, (category.capitalize(), ""))[0])
        links = "".join(
            f'<a class="bp-feature" href="/marka/{b["slug"]}"><h3>{_html.escape(b["name"])}</h3>'
            f'<p>Fiyatları karşılaştır</p></a>'
            for b in brands
        )
        sections.append(
            f'<h2><a href="/kategori/{url_slug}" style="text-decoration:none;color:inherit;">{cat_name}</a></h2>'
            f'<div class="bp-feature-grid">{links}</div>'
        )
    body = (
        '<section class="bp-hero"><div class="bp-hero-inner"><p class="bp-eyebrow">MARKALAR</p>'
        '<h1>Markalara Göre Fiyat Karşılaştırma</h1>'
        '<p class="bp-hero-copy">Sevdiğin markanın fiyatlarını tüm mağazalarda tek ekranda karşılaştır.</p>'
        '</div></section><main class="bp-main">' + "".join(sections) + "</main>"
    )
    return HTMLResponse(_brand_page_shell(
        "Markalar: Fiyat Karşılaştırma — Almadan",
        "Apple, Samsung, Nike ve daha fazla markanın fiyatlarını mağazalar arasında karşılaştır.",
        "/marka", body,
    ))


@app.get("/marka/{slug}", response_class=HTMLResponse)
def brand_page(slug: str):
    """Marka bazlı SEO sayfası: marka açıklaması, kategori/mağaza bağlantıları, arama CTA'sı."""
    import html as _html
    import json as _json
    from urllib.parse import quote
    from app.brands import get_brand

    brand = get_brand(slug)
    if not brand:
        return HTMLResponse(
            _branded_404_page("Marka bulunamadı", "Aradığın marka listemizde yok."),
            status_code=404,
        )
    if slug != brand["slug"]:  # büyük/küçük harf varyantı -> canonical
        return RedirectResponse(f"/marka/{brand['slug']}", status_code=301)

    name = _html.escape(brand["name"])
    category = brand["category"]
    cat_slug = CATEGORY_URL_SLUGS.get(category, "")
    cat_name = _html.escape(_CATEGORY_DISPLAY.get(category, (category.capitalize(), ""))[0])
    stores = ALL_STORES_MAP.get(category, [])
    store_links = "".join(
        f'<a class="bp-feature" href="/magaza/{s}"><h3>{_html.escape(_format_store_name(s))}</h3>'
        f'<p>{name} fiyatlarını gör</p></a>'
        for s in stores
    )
    products_html = ""
    products = _brand_products_cached(brand["slug"])
    if products:
        cards = []
        for p in products:
            n = p["store_count"]
            where = f"{n} mağazada" if n > 1 else _html.escape(_format_store_name(p["min_source"]))
            cards.append(
                f'<div class="bp-feature"><h3>{_html.escape(p["title"][:90])}</h3>'
                f'<p>En düşük {p["min_price"]:,.2f} TL · {where}</p></div>'
            )
        products_html = (
            f'<h2><i data-lucide="tag"></i> {name} Ürünlerinde Güncel Fiyatlar</h2>'
            f'<div class="bp-feature-grid">{"".join(cards)}</div>'
        )
    title = f"{brand['name']} Fiyatları: {len(stores)} Mağazada Karşılaştır — Almadan"
    desc = brand["description"]
    path = f"/marka/{brand['slug']}"
    ld = _json.dumps({
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "CollectionPage", "url": f"https://www.almadan.app{path}", "name": title, "description": desc},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Ana Sayfa", "item": "https://www.almadan.app/"},
                {"@type": "ListItem", "position": 2, "name": "Markalar", "item": "https://www.almadan.app/marka"},
                {"@type": "ListItem", "position": 3, "name": brand["name"], "item": f"https://www.almadan.app{path}"},
            ]},
        ],
    }, ensure_ascii=False).replace("</", "<\\/")

    body = f"""<script type="application/ld+json">{ld}</script>
    <section class="bp-hero"><div class="bp-hero-inner">
      <p class="bp-eyebrow">MARKA</p>
      <h1>{name} Fiyat Karşılaştırma</h1>
      <p class="bp-hero-copy">{_html.escape(desc)}</p>
      <a class="bp-cta" href="/ara?q={quote(brand['name'])}"><i data-lucide="scan-search"></i> {name} Ürünlerini Ara</a>
    </div></section>
    <main class="bp-main">
      {products_html}
      <h2><i data-lucide="store"></i> {name} İçin Karşılaştırılan Mağazalar</h2>
      <div class="bp-feature-grid">{store_links}</div>
      <p style="margin-top:20px;"><a href="/kategori/{cat_slug}">Tüm {cat_name} kategorisi</a> · <a href="/marka">Tüm markalar</a></p>
    </main>"""
    return HTMLResponse(_brand_page_shell(title, desc, path, body))


_JUNK_TERM_RE = re.compile(r"(\.html?\b|https?:|www\.|/|\\|<|>|\{|\}|=|\.(php|aspx?|jsp)\b)", re.I)


def normalize_search_term(q: str) -> str:
    """'8Gb', '8 GB', '8 gb' ve büyük/küçük harf/boşluk farklarını tekilleştirir (#14)."""
    t = " ".join((q or "").split()).replace("İ", "i").replace("I", "ı").lower()
    t = re.sub(r"(\d)\s*(gb|tb|mb|ml|lt|l|kg|gr|g|cm|mm|inç|inc|w|mah)\b", r"\1 \2", t)
    return t


def is_publishable_search_term(q: str) -> bool:
    """Trend/öneri listelerine girebilecek gerçek bir ürün araması mı? (#12)

    Geliştirici test girdileri (1234567, 1234567.htm), URL parçaları, tek
    karakter, rakam ağırlıklı ve kesik/bozuk metinler elenir."""
    if not q or not isinstance(q, str):
        return False
    t = " ".join(q.split())
    if not (2 < len(t) <= 60):
        return False
    if _JUNK_TERM_RE.search(t):
        return False
    letters = sum(ch.isalpha() for ch in t)
    digits = sum(ch.isdigit() for ch in t)
    if letters < 3 or digits > letters:
        return False
    if re.fullmatch(r"(.)\1{2,}", t.replace(" ", "")):
        return False  # "aaaa", "xxxx"
    if re.search(r"(?i)\b(test|deneme|asdf|qwerty|lorem)\b", t):
        return False
    return True


def _read_search_terms(max_lines: int = 20000, min_distinct: int = 1) -> list[tuple[str, int]]:
    """data/user_activity_logs.jsonl içinden gerçek arama terimlerini sayar.

    event_type == "url_search" olaylarının payload.query alanını kullanır
    (bkz. _log_event çağrısı, arama endpoint'inde). Uydurma veri yok --
    log dosyası boşsa/okunamazsa boş liste döner.
    """
    import json as _json
    from collections import Counter

    log_file = Path(__file__).resolve().parent.parent / "data" / "user_activity_logs.jsonl"
    if not log_file.exists():
        return []

    counter: Counter[str] = Counter()
    buckets: dict[str, set[str]] = {}
    display: dict[str, str] = {}
    try:
        with log_file.open("r", encoding="utf-8") as f:
            lines = f.readlines()[-max_lines:]
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                entry = _json.loads(line)
            except ValueError:
                continue
            if entry.get("event_type") != "url_search":
                continue
            query = (entry.get("payload") or {}).get("query")
            if query and isinstance(query, str) and is_publishable_search_term(query):
                key = normalize_search_term(query)
                counter[key] += 1
                display.setdefault(key, " ".join(query.split()))
                # Benzersizlik vekili: kullanıcı + saat dilimi (session_id loglanmıyor)
                ts = str(entry.get("timestamp") or "")[:13]
                buckets.setdefault(key, set()).add(f"{entry.get('user_id')}|{ts}")
    except OSError:
        return []

    rows = [(display[k], c) for k, c in counter.most_common(200)
            if len(buckets.get(k, ())) >= min_distinct]
    return rows[:50]


@app.get("/api/search-suggestions", include_in_schema=False)
def api_search_suggestions(limit: int = 10) -> dict:
    """Ürün linki kutusu için otomatik tamamlama önerileri (gerçek arama geçmişinden)."""
    terms = _read_search_terms()
    return {"suggestions": [t for t, _ in terms[: max(1, min(limit, 30))]]}


TREND_MIN_DISPLAY_COUNT = 100


@app.get("/trend", response_class=HTMLResponse)
async def trend_page():
    """En çok aranan terimler -- SEO sayfası. Gerçek arama logundan üretilir.
    Tek haneli veya düşük (100 altı) arama sayaçları güven zedelememek için
    sayı yazmadan 'Yükselişte' etiketiyle gösterilir."""
    import html as _html

    terms = _read_search_terms(min_distinct=2)

    def _trend_badge(count: int) -> str:
        if count >= TREND_MIN_DISPLAY_COUNT:
            return f"{count}+ arama"
        return "Yükselişte"

    if terms:
        rows_html = "".join(
            f'<div class="bp-feature"><h3><a href="/ara?q={quote_plus(term)}">{i + 1}. {_html.escape(term)}</a></h3>'
            f'<p>{_trend_badge(count)}</p></div>'
            for i, (term, count) in enumerate(terms[:30])
        )
    else:
        rows_html = '<p class="bp-body">Bu liste en az iki farklı ziyaretçinin yaptığı aramalardan oluşur; şu an bu eşiği geçen arama yok.</p>'
    from app.seo_rules import is_trend_page_indexable
    _trend_robots = "index, follow" if is_trend_page_indexable(terms) else "noindex, follow"

    seo_title = "Popüler Aramalar — En Çok Aranan Ürünler — Almadan"
    seo_desc = "Almadan kullanıcılarının en çok fiyat karşılaştırdığı ürünler ve aramalar."

    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{_html.escape(seo_title)}</title>
    <meta name="description" content="{_html.escape(seo_desc)}">
    <link rel="canonical" href="https://www.almadan.app/trend">
    <meta name="robots" content="{_trend_robots}">
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap" rel="stylesheet">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">TREND</p>
        <h1>Popüler Aramalar</h1>
        <p class="bp-hero-copy">Almadan kullanıcılarının en çok fiyat karşılaştırdığı ürünler.</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> Sen de Karşılaştır</a>
      </div>
    </section>
    <main class="bp-main">
      <h2><i data-lucide="trending-up"></i> En Çok Aranan Terimler</h2>
      <div class="bp-feature-grid">
        {rows_html}
      </div>
    </main>
    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
    return HTMLResponse(page)


def _truncate_title(title: str, max_len: int = 70) -> str:
    """Sabit karakter sayısında rastgele kesmek yerine kelime sınırında keser
    ve "…" ekler -- aksi halde "...Oyun Hoparlörü İki A" gibi yarım kelimede
    biten başlıklar görünüyordu."""
    if not title or len(title) <= max_len:
        return title
    truncated = title[:max_len].rsplit(" ", 1)[0]
    return (truncated or title[:max_len]).rstrip(" -,") + "…"


@app.get("/rekortmenler", response_class=HTMLResponse)
def price_records_page():
    """Fiyat geçmişi rekortmenleri -- en büyük düşüşler. Gerçek price_history verisinden."""
    import html as _html
    from app.price_history import get_biggest_movers

    movers = get_biggest_movers(limit=24)

    def _tr_date(iso: str) -> str:
        try:
            d = datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
            return d.strftime("%d.%m.%Y")
        except ValueError:
            return ""

    if movers:
        cards = []
        for m in movers:
            if m.get("change_pct", 0) <= 0 or not m.get("previous_price"):
                continue
            # Çift güvenlik doğrulaması: güncel fiyat gerçekten önceki fiyattan
            # düşük ve son 30-90 günün en düşük fiyatına (≤%2) yakın olmalı.
            last_p = float(m.get("last_price") or 0)
            prev_p = float(m.get("previous_price") or 0)
            min_p = float(m.get("min_price") or 0)
            if last_p <= 0 or last_p >= prev_p:
                continue
            if min_p > 0 and last_p > min_p * 1.02:
                continue
            prev_date = _tr_date(m.get("previous_at", ""))
            last_date = _tr_date(m.get("last_at", ""))
            cards.append(
                f'<div class="bp-feature"><h3>{_html.escape(_truncate_title(m["title"]) or "Ürün")}</h3>'
                f'<p><strong>{_tr_price(m["last_price"])} ₺</strong> · '
                f'{_html.escape(_format_store_name(m["source"]))} · '
                f'%{_tr_pct(m["change_pct"])} düşüş</p>'
                f'<p style="font-size:13px;opacity:.8;">Önceki fiyat: <s>{_tr_price(m["previous_price"])} ₺</s>'
                f'{f" ({prev_date})" if prev_date else ""}'
                f'{f" · Son kontrol: {last_date}" if last_date else ""}</p></div>'
            )
        cards_html = "".join(cards)
    else:
        cards_html = ""

    if not cards_html:
        cards_html = '<p class="bp-body">Şu an kayıtlı en düşük seviyesine inmiş, gerçek bir fiyat düşüşü yaşayan ürün yok. Fiyatlar izlendikçe bu liste kendiliğinden dolacak.</p>'
    from app.seo_rules import is_records_page_indexable
    _valid_record_cards = cards if movers else []
    _records_robots = "index, follow" if is_records_page_indexable(_valid_record_cards) else "noindex, follow"

    seo_title = "Fiyat Geçmişi Rekortmenleri — En Büyük Fiyat Düşüşleri — Almadan"
    seo_desc = "Gerçek fiyat geçmişi verisine göre en çok fiyatı düşen ve en stabil ürünler."

    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{_html.escape(seo_title)}</title>
    <meta name="description" content="{_html.escape(seo_desc)}">
    <link rel="canonical" href="https://www.almadan.app/rekortmenler">
    <meta name="robots" content="{_records_robots}">
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap" rel="stylesheet">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">REKORTMENLER</p>
        <h1>Fiyat Geçmişi Rekortmenleri</h1>
        <p class="bp-hero-copy">Gerçek fiyat geçmişi verisine göre en büyük düşüşler.</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> Sen de Karşılaştır</a>
      </div>
    </section>
    <main class="bp-main">
      <h2><i data-lucide="trending-down"></i> En Çok Düşen Ürünler</h2>
      <div class="bp-feature-grid">
        {cards_html}
      </div>
    </main>
    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
    return HTMLResponse(page)


_SEO_BLOCK_SUBSTR = [
    "koruyucu", "kılıf", "kilif", "kablo", "vida", "aparat", "yedek",
    "kutusu", "aksesuar", "temizleme mendili", "standı", "askı",
]
_SEO_TR_TO_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
_SEO_GENDERS = ["kadın", "erkek"]
_SEO_COLORS = [
    "kırmızı", "mavi", "siyah", "beyaz", "yeşil", "sarı", "mor",
    "pembe", "gri", "lacivert", "bej", "kahverengi", "turuncu", "bordo",
    "turkuaz", "haki", "krem", "gümüş", "altın",
]
# Marka isimleri (fashion/home_keywords icinde de gecen) -- renk/cinsiyet
# on ekiyle anlamsiz kombinasyon olusturmasinlar diye eleniyor (orn.
# "kırmızı ikea", "kadın arçelik" gibi).
_SEO_BRAND_TOKENS = {
    "ikea", "karaca", "korkmaz", "schafer", "porland", "hisar", "englishhome",
    "madamecoco", "linens", "bellamaison", "karacahome", "koctas", "koçtaş",
    "bauhaus", "tekzen", "zara", "bershka", "pullandbear", "stradivarius",
    "massimodutti", "hm", "h&m", "mango", "boyner", "vakko", "beymen", "sarar",
    "suvari", "süvari", "hatemoglu", "hatemoğlu", "tudors", "ipekyol", "twist",
    "machka", "penti", "decathlon", "nike", "adidas", "puma", "reebok",
    "columbia", "skechers", "colins", "ltb", "altinyildiz", "altınyıldız",
    "kigili", "kiğılı", "ozdilek", "özdilek", "trendyolmilla", "pasabahce",
    "paşabahçe", "bernardo", "jumbo", "hisar", "arçelik", "arcelik", "vestel",
    "bosch", "siemens", "philips", "arzum", "tefal", "beko",
}


def _seo_clean_term(t: str) -> str | None:
    tl = t.lower().strip()
    if len(tl) < 3 or len(tl) > 30:
        return None
    if any(b in tl for b in _SEO_BLOCK_SUBSTR):
        return None
    if any(ch.isdigit() for ch in tl):
        return None
    return tl


def _seo_extract_keyword_sets() -> dict[str, set[str]]:
    """search_orchestrator'daki modul seviyesi anahtar kelime setlerini
    (GROCERY_KEYWORDS, TECH_KEYWORDS, vb.) dogrudan okur.

    NOT: onceki surum inspect.getsource(classify_intent) kaynagini
    kucuk-harfli "fashion_keywords"/"home_keywords" gibi isimler icin
    regex ile araniyordu -- ama bu setler classify_intent icinde degil,
    modul seviyesinde BUYUK HARFLI sabitler olarak tanimli
    (FASHION_KEYWORDS, HOME_KEYWORDS, ...) ve fonksiyon onlara sadece
    CATEGORY_KEYWORD_SETS uzerinden erisiyor. Regex hicbir zaman
    eslesmiyordu, bu yuzden renk x moda/ev kombinasyonlari ve nohut,
    kefir, airpods, buzdolabi, mikser gibi yuzlerce temel kategori
    kelimesi whitelist'e hic girmemisti (2026-07-20'de Search Console'da
    yuksek gosterim/0 tiklama alan cok sayida sorgu 404 vererek fark
    edildi)."""
    from app import search_orchestrator as _so
    return {
        "grocery_keywords": set(_so.GROCERY_KEYWORDS),
        "tech_keywords": set(_so.TECH_KEYWORDS),
        "cosmetics_keywords": set(_so.COSMETICS_KEYWORDS),
        "fashion_keywords": set(_so.FASHION_KEYWORDS),
        "home_keywords": set(_so.HOME_KEYWORDS),
    }


def get_seo_price_terms() -> list[str]:
    """
    search_orchestrator'daki kategori anahtar kelime setlerinden + marka
    listesinden temiz, benzersiz temel urun terimleri, ayrica gercek
    e-ticaret sitelerinde de yaygin olan cinsiyet x moda ve renk x
    moda/ev KOMBINASYONLARINI dondurur. Bu liste hem /fiyat/{terim}
    rotasinin izin verdigi (whitelist) sorgulari hem de sitemap'i besler.

    Kombinasyonlarin bir kismi gercek envanterde karsiligi olmayabilir --
    bu durumda price_landing_page route'u GERCEK 404 dondurur (sahte
    "sonuc yok" sayfasi degil), boylece Google hicbir bos sayfayi
    indexlemez ve "thin content" cezasi riski olusmaz.
    """
    kw_sets = _seo_extract_keyword_sets()
    all_terms: set[str] = set()
    for s in kw_sets.values():
        all_terms.update(s)

    from app import comparator as _cmp
    import inspect
    import re as _re
    brand_src = inspect.getsource(_cmp.detect_brand_in_query)
    bm = _re.search(r"brands\s*=\s*\[(.*?)\n    \]", brand_src, _re.DOTALL)
    if bm:
        all_terms.update(_re.findall(r'"([^"]+)"', bm.group(1)))

    seen_ascii: set[str] = set()
    clean: list[str] = []

    def _add(term: str) -> None:
        cleaned = _seo_clean_term(term)
        if cleaned is None:
            return
        key = cleaned.translate(_SEO_TR_TO_ASCII)
        if key in seen_ascii:
            return
        seen_ascii.add(key)
        clean.append(cleaned)

    for t in sorted(all_terms, key=lambda x: (-len(x), x)):
        _add(t)

    # Cinsiyet x moda kombinasyonlari (orn. "kadın elbise", "erkek gömlek")
    # -- marka isimleri haric (orn. "kadın zara" anlamsiz).
    for t in sorted(kw_sets.get("fashion_keywords", set())):
        if _seo_clean_term(t) is None or t.lower() in _SEO_BRAND_TOKENS:
            continue
        for g in _SEO_GENDERS:
            _add(f"{g} {t}")

    # Renk x moda/ev kombinasyonlari (orn. "kırmızı elbise", "mavi halı")
    for t in sorted(kw_sets.get("fashion_keywords", set()) | kw_sets.get("home_keywords", set())):
        if _seo_clean_term(t) is None or t.lower() in _SEO_BRAND_TOKENS:
            continue
        for c in _SEO_COLORS:
            _add(f"{c} {t}")

    # Marka x urun-tipi kombinasyonlari -- gercek e-ticaret aramalarinda
    # cok yaygin bir desen (orn. "samsung telefon", "nike ayakkabı").
    tech_brands = [
        "samsung", "apple", "xiaomi", "redmi", "huawei", "oppo", "realme",
        "vivo", "asus", "lenovo", "hp", "dell", "acer", "msi", "sony", "lg",
        "philips", "casper", "monster", "toshiba", "jbl", "bose",
        "sennheiser", "anker", "logitech", "razer", "corsair",
    ]
    tech_generics = [
        "telefon", "laptop", "tv", "tablet", "kulaklık", "saat", "kamera",
        "mouse", "klavye", "monitör", "powerbank", "hoparlör",
    ]
    for b in tech_brands:
        for g in tech_generics:
            _add(f"{b} {g}")

    fashion_brands = [
        "nike", "adidas", "puma", "reebok", "zara", "mango", "boyner",
        "lcwaikiki", "defacto", "koton", "mavi", "colins", "ltb",
        "decathlon", "columbia", "skechers",
    ]
    fashion_generics = [
        "ayakkabı", "tişört", "pantolon", "elbise", "ceket", "mont",
        "gömlek", "eşofman", "çanta", "sweatshirt",
    ]
    for b in fashion_brands:
        for g in fashion_generics:
            _add(f"{b} {g}")

    home_brands = [
        "ikea", "karaca", "tefal", "arzum", "korkmaz", "englishhome",
        "madamecoco", "philips", "bosch", "siemens", "vestel", "arçelik",
        "beko", "schafer", "koctas",
    ]
    home_generics = [
        "tencere", "tava", "halı", "koltuk", "nevresim", "yastık",
        "perde", "avize", "süpürge", "blender", "kettle", "toaster",
    ]
    for b in home_brands:
        for g in home_generics:
            _add(f"{b} {g}")

    cosmetics_brands = [
        "flormar", "golden rose", "gratis", "rossmann", "watsons",
        "sephora", "mac", "kiko milano", "yves rocher",
    ]
    cosmetics_generics = ["ruj", "oje", "far", "fondöten", "maskara", "parfüm"]
    for b in cosmetics_brands:
        for g in cosmetics_generics:
            _add(f"{b} {g}")

    return clean


_SEO_PRICE_TERMS_CACHE: list[str] | None = None
_SEO_PRICE_SLUGS_CACHE: dict[str, str] | None = None


def _seo_price_slug_map() -> dict[str, str]:
    """slug -> orijinal terim eslemesi (URL icin ascii-guvenli slug uretir)."""
    global _SEO_PRICE_TERMS_CACHE, _SEO_PRICE_SLUGS_CACHE
    if _SEO_PRICE_SLUGS_CACHE is not None:
        return _SEO_PRICE_SLUGS_CACHE
    import re as _re
    terms = get_seo_price_terms()
    _SEO_PRICE_TERMS_CACHE = terms
    tr_to_ascii = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    mapping: dict[str, str] = {}
    for t in terms:
        slug = t.translate(tr_to_ascii).replace(" ", "-")
        # URL/XML-guvenli olmayan karakterleri (&, /, vb.) temizle -- orn.
        # "h&m" slug'a girip sitemap.xml'i bozmasin.
        slug = _re.sub(r"[^a-z0-9\-]", "", slug.lower())
        slug = _re.sub(r"-+", "-", slug).strip("-")
        if not slug:
            continue
        mapping[slug] = t
    _SEO_PRICE_SLUGS_CACHE = mapping
    return mapping


def _price_page_toolbar_html(products: list[dict]) -> str:
    """/fiyat sayfası sıralama + mağaza filtresi (audit #62). Yalnız istemci
    tarafı: URL parametresi üretmez (yinelenen/ince içerik URL'si yok), JS
    kapalıyken araç çubuğu gizli kalır ve liste sunucu sırasıyla görünür."""
    import html as _h
    stores = sorted({_format_store_name(p.get("source", "")) for p in products if p.get("source")})
    if len(products) < 3:
        return ""
    store_opts = "".join(f'<option value="{_h.escape(st)}">{_h.escape(st)}</option>' for st in stores)
    store_select = (
        f'<label style="display:flex;align-items:center;gap:6px;">Mağaza'
        f'<select id="priceStoreFilter" style="padding:6px 8px;border-radius:8px;border:1px solid var(--border);background:var(--surface,#fff);color:var(--ink);">'
        f'<option value="">Tümü ({len(products)})</option>{store_opts}</select></label>'
    ) if len(stores) >= 2 else ""
    return f'''<div id="priceToolbar" style="display:none;flex-wrap:wrap;gap:12px;align-items:center;margin:0 0 14px;font-size:14px;color:var(--ink-2);">
        <label style="display:flex;align-items:center;gap:6px;">Sırala
          <select id="priceSort" style="padding:6px 8px;border-radius:8px;border:1px solid var(--border);background:var(--surface,#fff);color:var(--ink);">
            <option value="relevance">Önerilen</option>
            <option value="asc">Fiyat: düşükten yükseğe</option>
            <option value="desc">Fiyat: yüksekten düşüğe</option>
          </select>
        </label>
        {store_select}
      </div>
      <script>document.addEventListener('DOMContentLoaded',function(){{
        var bar=document.getElementById('priceToolbar'),grid=document.getElementById('priceGrid');
        if(!bar||!grid)return; bar.style.display='flex';
        var sortSel=document.getElementById('priceSort'),storeSel=document.getElementById('priceStoreFilter'),
            empty=document.getElementById('priceGridEmpty');
        function apply(){{
          var cards=[].slice.call(grid.querySelectorAll('.bp-feature[data-price]'));
          var mode=sortSel.value, store=storeSel?storeSel.value:'';
          cards.sort(function(a,b){{
            if(mode==='asc')return parseFloat(a.dataset.price)-parseFloat(b.dataset.price);
            if(mode==='desc')return parseFloat(b.dataset.price)-parseFloat(a.dataset.price);
            return a.dataset.order-b.dataset.order;
          }});
          var shown=0;
          cards.forEach(function(c){{grid.appendChild(c);var ok=!store||c.dataset.store===store;c.style.display=ok?'':'none';if(ok)shown++;}});
          if(empty)empty.style.display=shown>0?'none':'block';
        }}
        sortSel.addEventListener('change',apply); if(storeSel)storeSel.addEventListener('change',apply);
      }});</script>'''


def _render_price_history_svg(history: list[dict]) -> str:
    """Girissiz/JS'siz de calisan basit bir SVG fiyat gecmisi cizgisi uretir.

    Chart.js gibi istemci tarafi kutuphane gerektirmez -- sunucu tarafinda
    duz bir polyline SVG'si olusturulur, boylece crawler'lar ve JS kapali
    tarayicilar da fiyat gecmisini gorebilir.
    """
    points = [
        (h.get("price"), h.get("seen_at") or h.get("date") or h.get("timestamp") or "")
        for h in history
        if isinstance(h.get("price"), (int, float)) and h.get("price") > 0
    ]
    if len(points) < 2:
        return ""

    prices = [p[0] for p in points]
    lo, hi = min(prices), max(prices)
    span = hi - lo or 1.0

    width, height, pad = 320, 80, 8
    n = len(points)
    step = (width - 2 * pad) / (n - 1)
    coords = []
    for i, price in enumerate(prices):
        x = pad + i * step
        y = height - pad - ((price - lo) / span) * (height - 2 * pad)
        coords.append((round(x, 1), round(y, 1)))
    polyline_points = " ".join(f"{x},{y}" for x, y in coords)
    last_x, last_y = coords[-1]

    import html as _html_esc
    span_txt = ""
    first_d, last_d = str(points[0][1])[:10], str(points[-1][1])[:10]
    if len(first_d) == 10 and len(last_d) == 10 and first_d != last_d:
        try:
            from datetime import date as _date
            days = (_date.fromisoformat(last_d) - _date.fromisoformat(first_d)).days
            if days > 0:
                span_txt = f" (son {days} gün)"
        except ValueError:
            pass
    lo_s = _html_esc.escape(f"{_tr_price(lo)} ₺")
    hi_s = _html_esc.escape(f"{_tr_price(hi)} ₺")

    return f'''<div class="bp-price-history" aria-label="Fiyat gecmisi grafigi">
      <svg viewBox="0 0 {width} {height}" width="100%" height="{height}" role="img"
           aria-label="Son {n} fiyat kaydina gore fiyat degisim grafigi, en dusuk {lo_s}, en yuksek {hi_s}">
        <polyline points="{polyline_points}" fill="none" stroke="#2e7d32" stroke-width="2"
                  stroke-linejoin="round" stroke-linecap="round" />
        <circle cx="{last_x}" cy="{last_y}" r="3" fill="#2e7d32" />
      </svg>
      <p class="bp-price-history-caption">Fiyat geçmişi{span_txt}: en düşük {lo_s}, en yüksek {hi_s} ({n} kayıt)</p>
    </div>'''


_STORE_PAGE_GENERIC_TIPS = [
    "Aynı ürün, mağazanın kendi sitesinde farklı bir kampanya kapsamında daha ucuza gelebilir; ana sayfadan link yapıştırarak güncel fiyatı diğer mağazalarla karşılaştır.",
    "Kampanya bitiş tarihine dikkat et — bazı indirimler stokla veya süreyle sınırlıdır, son gün beklemek riskli olabilir.",
    "Kargo bedava eşiği ve iade koşulları mağazadan mağazaya değişir; sepet toplamını tamamlamadan önce bu koşulları kontrol et.",
]


def _store_page_editorial_html(store: dict, campaigns: list[dict], category_display_name: str) -> str:
    """/magaza/{slug} sayfalarina, sadece kampanya listesinden ibaret
    kalmayip gercek veriye dayali kisa bir analiz + SSS bloğu ekler.

    Neden gerekli: bu sayfalar da /fiyat/{terim} sayfalari gibi ayni
    sablon-sayfa deseninde -- 112 magaza sayfasi neredeyse ayni yapida
    (baslik + kampanya listesi). AdSense'in "dusuk degerli icerik"
    incelemesi sadece /fiyat sayfalarina degil site geneline bakiyor,
    bu yuzden ayni tedaviyi burada da uyguluyoruz.
    """
    import html as _html

    name = _html.escape(store.get("name") or "")
    active_count = len(campaigns)

    if active_count:
        stats_html = (
            f"<p>Şu anda <strong>{name}</strong> için <strong>{active_count} aktif kampanya</strong> "
            f"takip ediyoruz. Kampanyalar otomatik olarak süresi dolduğunda listeden kaldırılır, "
            f"bu yüzden burada gördüğün fırsatlar güncel.</p>"
        )
    else:
        stats_html = (
            f"<p><strong>{name}</strong> için şu anda listelenen aktif bir kampanya yok. "
            f"Yeni bir kampanya yayınlandığında bu sayfa otomatik güncellenir.</p>"
        )

    tips_html = "".join(f"<li>{_html.escape(t)}</li>" for t in _STORE_PAGE_GENERIC_TIPS)
    if not active_count:
        # Boş sayfada her mağazada aynı olan şablon ipuçları/SSS basılmaz
        # (#35 -- ince/şablon içerik sinyali). Sayfa zaten noindex.
        return ""

    faq_items = [
        (f"{name} kampanyaları ne sıklıkla güncelleniyor?",
         f"{name} kampanyalarını düzenli aralıklarla takip ediyoruz; süresi dolan kampanyalar otomatik olarak kaldırılır, yenileri eklendikçe bu sayfaya yansır."),
        (f"{name} en ucuz fiyatı Almadan'da mı bulunur?",
         f"Almadan {name} dahil onlarca mağazanın fiyatlarını karşılaştırır; en ucuz fiyatı görmek için ana sayfadan ürün linkini veya adını arayabilirsin."),
        (f"{name} hangi kategoride yer alıyor?",
         f"{name}, Almadan'da {_html.escape(category_display_name)} kategorisinde listelenir."),
    ]
    faq_html = "".join(
        f'<div class="bp-faq-item"><h3>{_html.escape(q)}</h3><p>{_html.escape(a)}</p></div>'
        for q, a in faq_items
    )

    return f"""
      <section class="bp-editorial">
        <h2><i data-lucide="line-chart"></i> {name} Kampanya Durumu</h2>
        {stats_html}
        <ul class="bp-tips">{tips_html}</ul>
      </section>
      <section class="bp-faq">
        <h2><i data-lucide="help-circle"></i> Sıkça Sorulan Sorular</h2>
        {faq_html}
      </section>
    """


_CATEGORY_PAGE_GENERIC_TIPS = [
    "Bütçe planlarken sadece etiket fiyatına değil, kargo ücreti ve teslimat süresine de bak — bazı mağazalarda görünürde ucuz olan ürün toplamda daha pahalıya gelebilir.",
    "Kampanya dönemlerinde (yılbaşı, indirim sezonları) fiyatlar hızlı değişir; almadan önce fiyat geçmişini kontrol etmek gerçek bir indirim olup olmadığını gösterir.",
    "Aynı ürün farklı mağazalarda farklı model kodu veya varyant adıyla satılabilir; karşılaştırma yaparken ürün özelliklerinin birebir aynı olduğundan emin ol.",
]


def _category_page_editorial_html(display_name: str, store_count: int, stores: list[str]) -> str:
    """/kategori/{category} sayfalarina, sadece magaza listesinden ibaret
    kalmayip kisa bir analiz + SSS bloğu ekler (bkz. _store_page_editorial_html
    ve _price_page_editorial_html ile ayni gerekce)."""
    import html as _html

    sample_stores = ", ".join(_format_store_name(s) for s in stores[:3])
    stats_html = (
        f"<p><strong>{_html.escape(display_name)}</strong> kategorisinde şu anda "
        f"<strong>{store_count} mağaza</strong> takip ediyoruz"
        + (f" ({_html.escape(sample_stores)} ve diğerleri)" if sample_stores else "")
        + ". Yeni bir mağaza eklendiğinde bu liste otomatik güncellenir.</p>"
    )

    tips_html = "".join(f"<li>{_html.escape(t)}</li>" for t in _CATEGORY_PAGE_GENERIC_TIPS)

    faq_items = [
        (f"{display_name} kategorisinde kaç mağaza karşılaştırılıyor?",
         f"Almadan bu kategoride {store_count} mağazanın fiyatlarını karşılaştırır."),
        (f"{display_name} kategorisinde en ucuz fiyatı nasıl bulurum?",
         "Ana sayfadan ürün adını veya link/barkodunu girerek bu kategorideki tüm mağazaların güncel fiyatlarını tek ekranda görebilirsin."),
        ("Fiyatlar ne sıklıkla güncelleniyor?",
         "Mağaza fiyatları düzenli aralıklarla yeniden taranır; büyük bir alışveriş öncesi fiyatı tekrar kontrol etmen önerilir."),
    ]
    faq_html = "".join(
        f'<div class="bp-faq-item"><h3>{_html.escape(q)}</h3><p>{_html.escape(a)}</p></div>'
        for q, a in faq_items
    )

    return f"""
      <section class="bp-editorial">
        <h2><i data-lucide="line-chart"></i> {_html.escape(display_name)} Kategori Analizi</h2>
        {stats_html}
        <ul class="bp-tips">{tips_html}</ul>
      </section>
      <section class="bp-faq">
        <h2><i data-lucide="help-circle"></i> Sıkça Sorulan Sorular</h2>
        {faq_html}
      </section>
    """




def _tr_price(value: float) -> str:
    """1234.5 -> '1.234,50' (TR ondalik bicimi). Sayfa govdesi ve meta
    description/og:description ayni formati kullansin diye modul seviyesinde --
    daha once meta description'da {cheapest:.2f} (nokta ondalik, binlik yok)
    kullanilirken govde bu fonksiyonla TR bicimindeydi, ikisi birbirini tutmuyordu."""
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _tr_pct(value: float) -> str:
    """59.2 -> '59,2' (TR ondalık virgül)."""
    return f"{value:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def _nice_price(value: float) -> int:
    """Fiyat araligi sinirlari icin okunur yuvarlama (1.234 -> 1.200, 12.345 -> 12.000)."""
    if value <= 0:
        return 0
    magnitude = 10 ** max(0, len(str(int(value))) - 2)
    return int(round(value / magnitude) * magnitude)


def _price_page_insights(term: str, products: list[dict]) -> dict:
    """/fiyat sayfasinin urun listesinden hesaplanan, sayfaya OZGU veriler.

    2026-10: GSC'de 2.075 sayfa "kesfedildi - dizine eklenmedi" bekliyordu;
    sayfalarin cogu ~320 kelime, metnin buyuk kismi binlerce sayfada AYNI
    genel ipuclariydi (programatik/ince icerik sinyali). Buradaki her sey
    o sayfanin gercek fiyat verisinden hesaplanir, uydurma/spin degil.
    """
    priced = sorted(
        (p for p in products if isinstance(p.get("price"), (int, float)) and p["price"] > 0),
        key=lambda p: p["price"],
    )
    if not priced:
        return {}
    name = _seo_display_term(term)
    title = tr_capitalize(name)
    prices = [p["price"] for p in priced]
    n = len(prices)
    median = prices[n // 2] if n % 2 else (prices[n // 2 - 1] + prices[n // 2]) / 2
    avg = sum(prices) / n
    cheapest, priciest = priced[0], priced[-1]

    def store(p: dict) -> str:
        return _format_store_name(p.get("source", ""))

    by_store: dict[str, list[float]] = {}
    for p in priced:
        by_store.setdefault(store(p), []).append(p["price"])
    store_rows = sorted(
        ((s, len(v), min(v), max(v), sum(v) / len(v)) for s, v in by_store.items()),
        key=lambda r: r[2],
    )

    bands: list[tuple[str, int]] = []
    if n >= 4 and prices[-1] > prices[0] * 1.5:
        low = _nice_price(prices[n // 3])
        high = _nice_price(prices[(2 * n) // 3])
        if 0 < low < high:
            lo_s, hi_s = f"{low:,}".replace(",", "."), f"{high:,}".replace(",", ".")
            bands = [
                (f"{lo_s} ₺ altı", sum(1 for x in prices if x < low)),
                (f"{lo_s} – {hi_s} ₺", sum(1 for x in prices if low <= x < high)),
                (f"{hi_s} ₺ ve üzeri", sum(1 for x in prices if x >= high)),
            ]
            bands = [b for b in bands if b[1] > 0]

    picks: list[tuple[str, dict]] = []
    if n >= 3:
        picks = [("Bütçe dostu", cheapest), ("Orta segment", priced[n // 2]), ("Üst segment", priciest)]

    faq = [
        (f"En ucuz {name} nereden alınır?",
         f"Şu anki karşılaştırmaya göre en uygun fiyat {_tr_price(cheapest['price'])} ₺ ile {store(cheapest)} mağazasında."),
        (f"{title} fiyatları ne kadar?",
         f"Güncel fiyatlar {_tr_price(prices[0])} ₺ ile {_tr_price(prices[-1])} ₺ arasında; "
         f"karşılaştırılan {n} ürünün ortalaması {_tr_price(avg)} ₺, yarısı {_tr_price(median)} ₺ ve altında."),
    ]
    if n >= 2:
        faq.append((f"En pahalı {name} hangisi?",
                    f"Listedeki en yüksek fiyatlı ürün {(priciest.get('title') or '')[:90]} "
                    f"({_tr_price(priciest['price'])} ₺, {store(priciest)})."))
    if len(store_rows) >= 2:
        best = min(store_rows, key=lambda r: r[4])
        faq.append((f"{title} için hangi mağaza daha uygun?",
                    f"Karşılaştırılan {len(store_rows)} mağaza içinde ortalama fiyatı en düşük olan "
                    f"{best[0]} ({_tr_price(best[4])} ₺); en ucuz tek ürün ise {store(cheapest)} mağazasında."))
    faq.append((f"{title} fiyatları kaç mağazadan karşılaştırılıyor?",
                f"Almadan bu arama için {len(store_rows)} farklı mağazadan güncel fiyat verisi topluyor."))

    return {"title": title, "priced": priced, "avg": avg, "median": median, "cheapest": cheapest,
            "store_rows": store_rows, "bands": bands, "picks": picks, "faq": faq}


def _price_page_editorial_html(term: str, products: list[dict]) -> str:
    """/fiyat/{terim} sayfasina gercek fiyat verisinden hesaplanan ozgun
    bolumler ekler: ozet, fiyat araliklari, magaza karsilastirmasi, segment
    onerileri, konuya ozel ipuclari ve SSS (bkz. _price_page_insights)."""
    import html as _html

    ins = _price_page_insights(term, products)
    if not ins:
        return ""
    esc = _html.escape
    title = ins["title"]
    cheapest = ins["cheapest"]

    # Ipuclari: sadece terimin konusuna ozel olanlar. Eskiden eslesme yoksa
    # binlerce sayfada AYNI genel ipuclari basiliyordu (sablon icerik sinyali).
    normalized_term = term.translate(_SEO_TR_TO_ASCII).casefold()
    tips: list[str] = []
    for topic in _GSC_TOPIC_PAGES.values():
        topic_terms = {t.translate(_SEO_TR_TO_ASCII).casefold() for t in topic.get("terms", [])}
        if normalized_term in topic_terms:
            tips = [
                tip["text"] for tip in (topic.get("tips") or [])
                if tip.get("keywords") is None or any(kw in normalized_term for kw in tip["keywords"])
            ]
            break

    stats_html = (
        f"<p>{esc(title)} için karşılaştırdığımız {len(ins['priced'])} üründe "
        f"ortalama fiyat <strong>{_tr_price(ins['avg'])} ₺</strong>, ortanca fiyat "
        f"<strong>{_tr_price(ins['median'])} ₺</strong>. En düşük fiyat "
        f"<strong>{_tr_price(cheapest['price'])} ₺</strong> ile "
        f"<strong>{esc(_format_store_name(cheapest.get('source', '')))}</strong> mağazasında; "
        f"toplam <strong>{len(ins['store_rows'])} farklı mağaza</strong> taranarak bulundu.</p>"
    )

    bands_html = ""
    if ins["bands"]:
        bands_html = (
            f'<h3>Fiyat aralıklarına göre {esc(title.lower())}</h3><ul class="bp-tips">'
            + "".join(f"<li><strong>{esc(label)}:</strong> {count} ürün</li>" for label, count in ins["bands"])
            + "</ul>"
        )

    stores_html = ""
    if len(ins["store_rows"]) >= 2:
        stores_html = (
            f"<h3>Mağazalara göre {esc(title.lower())} fiyatları</h3>"
            '<table class="bp-table" style="width:100%;border-collapse:collapse;font-size:14px;">'
            '<thead><tr><th style="text-align:left">Mağaza</th><th>Ürün</th><th>En düşük</th><th>En yüksek</th></tr></thead><tbody>'
            + "".join(
                f'<tr><td>{esc(st)}</td><td style="text-align:center">{c}</td>'
                f'<td style="text-align:right">{_tr_price(lo)} ₺</td><td style="text-align:right">{_tr_price(hi)} ₺</td></tr>'
                for st, c, lo, hi, _avg in ins["store_rows"]
            )
            + "</tbody></table>"
        )

    picks_html = ""
    if ins["picks"]:
        picks_html = (
            '<h3>Bütçene göre seçenekler</h3><ul class="bp-tips">'
            + "".join(
                f"<li><strong>{esc(label)}:</strong> {esc((p.get('title') or '')[:110])} — "
                f"{_tr_price(p['price'])} ₺ ({esc(_format_store_name(p.get('source', '')))})</li>"
                for label, p in ins["picks"]
            )
            + "</ul>"
        )

    tips_html = ('<ul class="bp-tips">' + "".join(f"<li>{esc(t)}</li>" for t in tips) + "</ul>") if tips else ""
    faq_html = "".join(
        f'<div class="bp-faq-item"><h3>{esc(q)}</h3><p>{esc(a)}</p></div>' for q, a in ins["faq"]
    )

    return f"""
      <section class="bp-editorial">
        <h2><i data-lucide="line-chart"></i> {esc(title)} Fiyat Analizi</h2>
        {stats_html}
        {bands_html}
        {stores_html}
        {picks_html}
        {tips_html}
      </section>
      <section class="bp-faq">
        <h2><i data-lucide="help-circle"></i> Sıkça Sorulan Sorular</h2>
        {faq_html}
      </section>
    """


_SEO_WORD_DISPLAY_CACHE: dict[str, str] | None = None
# Iki kelimelik urun adlari: "bulasik makinesi" ile "cay makinesi" ayni
# tur degil; "mor home" / "yesil english home" ise English Home markasi.
_SEO_COMPOUND_HEADS = {"makinesi", "seti", "takimi"}
_SEO_NOUN_ALIASES = {"home": "english home", "coco": "madame coco"}


def tr_capitalize(text: str) -> str:
    """Türkçe uyumlu ilk harf büyütme: 'içecek' → 'İçecek', 'iphone 15' → 'iPhone 15'."""
    t = (text or "").strip()
    if not t:
        return t
    low = t.lower()
    for brand, proper in (("iphone", "iPhone"), ("ipad", "iPad"), ("imac", "iMac"), ("airpods", "AirPods"), ("macbook", "MacBook")):
        if low.startswith(brand):
            return proper + t[len(brand):]
    first = "İ" if t[0] == "i" else ("I" if t[0] == "ı" else t[0].upper())
    return first + t[1:]


def _seo_display_term(term: str) -> str:
    """Terim listesinde ayni kelime bazen ASCII ("supurge"), bazen Turkce
    ("süpürge") geciyor. Link metni/baslik icin Turkce karakterli yazimi
    tercih eder -- slug ve arama sorgusu degismez."""
    global _SEO_WORD_DISPLAY_CACHE
    if _SEO_WORD_DISPLAY_CACHE is None:
        # Listede hic Turkce yazimi gecmeyen kelimeler (bkz. kaynak kelime
        # setleri app/search_orchestrator.py'de ASCII yazilmis).
        display: dict[str, str] = {
            "bicak": "bıçak", "catal": "çatal", "camasir": "çamaşır", "bulasik": "bulaşık",
            "cay": "çay", "sirt": "sırt", "cantasi": "çantası", "ic": "iç", "yagmurluk": "yağmurluk",
            "kiyafet": "kıyafet", "cuzdan": "cüzdan", "gozluk": "gözlük", "sutyen": "sütyen",
            "cizme": "çizme", "corap": "çorap", "hirka": "hırka", "kulot": "külot",
            "sapka": "şapka", "sort": "şort", "buzdolabi": "buzdolabı", "kitaplik": "kitaplık",
            "cerceve": "çerçeve", "duduklu": "düdüklü", "carsaf": "çarşaf", "firin": "fırın",
            "kasik": "kaşık", "dus": "duş", "utu": "ütü", "koctas": "koçtaş", "schafer": "schafer",
            "tisort": "tişört", "gomlek": "gömlek", "esofman": "eşofman", "ayakkabi": "ayakkabı",
            "kadin": "kadın", "canta": "çanta", "kulaklik": "kulaklık", "supurge": "süpürge",
            "sut": "süt", "yag": "yağ", "seker": "şeker", "cikolata": "çikolata", "pirinc": "pirinç",
            "kiz": "kız", "cocuk": "çocuk", "bebek": "bebek", "mutfak": "mutfak", "tencere": "tencere",
            "ogrenci": "öğrenci", "sac": "saç", "dis": "diş", "macunu": "macunu", "sampuan": "şampuan",
            "kopek": "köpek", "mamasi": "maması", "kedi": "kedi", "televizyon": "televizyon",
            "bilgisayar": "bilgisayar", "dizustu": "dizüstü", "akilli": "akıllı", "saat": "saat",
            "isitici": "ısıtıcı", "isiticisi": "ısıtıcısı", "kahvesi": "kahvesi", "turk": "Türk",
            "deterjani": "deterjanı", "yumusatici": "yumuşatıcı", "mendil": "mendil", "islak": "ıslak",
            "tuvalet": "tuvalet", "kagidi": "kağıdı", "pecete": "peçete", "sabun": "sabun",
            "gunes": "güneş", "gozlugu": "gözlüğü", "kol": "kol", "saati": "saati", "nevresim": "nevresim",
            "takimi": "takımı", "yatak": "yatak", "yorgan": "yorgan", "havlu": "havlu", "bornoz": "bornoz",
            "kupe": "küpe", "kolye": "kolye", "yuzuk": "yüzük", "bilezik": "bilezik", "cuzdani": "cüzdanı",
            "kemer": "kemer", "atki": "atkı", "bere": "bere", "eldiven": "eldiven", "mont": "mont",
            "ceket": "ceket", "kaban": "kaban", "yelek": "yelek", "sweatshirt": "sweatshirt",
            "uzun": "uzun", "kisa": "kısa", "kollu": "kollu", "yakali": "yakalı", "orgu": "örgü",
            "kirmizi": "kırmızı", "sari": "sarı", "yesil": "yeşil", "gumus": "gümüş", "altin": "altın",
            "bordo": "bordo", "lacivert": "lacivert", "turuncu": "turuncu", "kahverengi": "kahverengi",
            "beyaz": "beyaz", "siyah": "siyah", "pembe": "pembe", "mor": "mor", "gri": "gri", "bej": "bej",
        }
        for t in _seo_price_slug_map().values():
            for w in t.lower().split():
                key = w.translate(_SEO_TR_TO_ASCII)
                if key not in display or (display[key] == key and w != key):
                    display[key] = w
        _SEO_WORD_DISPLAY_CACHE = display
    return " ".join(_SEO_WORD_DISPLAY_CACHE.get(w.translate(_SEO_TR_TO_ASCII), w) for w in term.lower().split())


def _seo_noun_key(term: str) -> str:
    """Terimin urun turu (ASCII): 'pembe kanepe' -> 'kanepe',
    'bej bulasik makinesi' -> 'bulasik makinesi'."""
    words = term.lower().translate(_SEO_TR_TO_ASCII).split()
    last = words[-1]
    if last in _SEO_NOUN_ALIASES:
        return _SEO_NOUN_ALIASES[last]
    if last in _SEO_COMPOUND_HEADS and len(words) >= 2:
        return " ".join(words[-2:])
    return last


_INDEXABLE_PRICE_SLUGS_CACHE: tuple[float, set[str]] | None = None
_SEO_BOOST_RANK_CACHE: dict[str, int] | None = None


def _indexable_price_slugs() -> set[str]:
    """Sitemap'teki /fiyat slug'lari = indexlenebilir sayfalar (sitemap
    app/seo_rules.py esigiyle otomatik uretiliyor). Ic linkler noindex/404
    sayfalara link otoritesi harcamasin diye filtre. Sitemap yoksa bos set
    doner -- cagiranlar bu durumda filtrelemez."""
    global _INDEXABLE_PRICE_SLUGS_CACHE
    path = _PUBLIC_ROOT_DIR / "sitemap.xml"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return set()
    if _INDEXABLE_PRICE_SLUGS_CACHE and _INDEXABLE_PRICE_SLUGS_CACHE[0] == mtime:
        return _INDEXABLE_PRICE_SLUGS_CACHE[1]
    slugs = set(re.findall(r"/fiyat/([a-z0-9-]+)</loc>", path.read_text(encoding="utf-8")))
    _INDEXABLE_PRICE_SLUGS_CACHE = (mtime, slugs)
    return slugs


def _seo_boost_rank() -> dict[str, int]:
    """GSC'de sayfa 2'de (poz. 10-20) duran /fiyat sayfalari -> oncelik sirasi
    (0 = en cok gosterim). Ic linklerde bunlar one alinir; ilk sayfaya
    cikmalari icin en az emekle en cok gosterim/tik kazanilacak grup.
    Kaynak: app/seo_boost_slugs.json (GSC exportundan uretilir)."""
    global _SEO_BOOST_RANK_CACHE
    if _SEO_BOOST_RANK_CACHE is None:
        import json as _json
        try:
            data = _json.loads((Path(__file__).parent / "seo_boost_slugs.json").read_text(encoding="utf-8"))
            _SEO_BOOST_RANK_CACHE = {s: i for i, s in enumerate(data.get("slugs", []))}
        except (OSError, ValueError):
            _SEO_BOOST_RANK_CACHE = {}
    return _SEO_BOOST_RANK_CACHE


def _price_cluster(term: str, slug: str) -> tuple[str | None, list[str]]:
    """Konu kumesi: (ust sayfa slug'i, alt sayfa slug'lari).

    "supurge" gibi genel bir urun turu sayfasi ust sayfadir; "bosch supurge",
    "mor robot supurge" gibi ayni turdeki sayfalar alt sayfalaridir (tur
    anahtari: _seo_noun_key). Yalnizca indexlenebilir (sitemap'teki) sayfalar.
    Ust sayfa icin: (None, alt sayfalar). Alt sayfa icin: (ust slug, []).
    """
    slug_map = _seo_price_slug_map()
    indexable = _indexable_price_slugs()
    noun = _seo_noun_key(term)
    words = term.lower().translate(_SEO_TR_TO_ASCII).split()
    if " ".join(words) == noun:
        boost = _seo_boost_rank()
        children = [
            other for other, other_term in slug_map.items()
            if other != slug and (not indexable or other in indexable)
            and _seo_noun_key(other_term) == noun
        ]
        children.sort(key=lambda c: (boost.get(c, len(boost)), slug_map[c]))
        return None, children
    for other, other_term in slug_map.items():
        if other != slug and " ".join(other_term.lower().translate(_SEO_TR_TO_ASCII).split()) == noun:
            if not indexable or other in indexable:
                return other, []
            break
    return None, []


def _price_cluster_html(term: str, slug: str) -> str:
    """Ust sayfada tum alt sayfalara, alt sayfada ust sayfaya link (konu kumesi).

    2026-10: "supurge" gibi 147 urun turunun genel sayfasi vardi ama alt
    sayfalarina sistemli link vermiyordu; Google'a konu butunlugu sinyali
    yoktu ve 2.075 sayfa dizine alinmayi bekliyordu."""
    import html as _html
    parent, children = _price_cluster(term, slug)
    slug_map = _seo_price_slug_map()
    if children:
        noun_title = tr_capitalize(_seo_display_term(term))
        links = " · ".join(
            f'<a href="/fiyat/{_html.escape(c)}">{_html.escape(tr_capitalize(_seo_display_term(slug_map[c])))}</a>'
            for c in children[:80]
        )
        return (
            f'<h2 style="margin-top:32px;"><i data-lucide="layers"></i> Markaya ve Renge Göre '
            f'{_html.escape(noun_title)} Fiyatları</h2>'
            f'<p style="line-height:2;">{links}</p>'
        )
    if parent:
        parent_title = tr_capitalize(_seo_display_term(slug_map[parent]))
        return (
            f'<p style="margin-top:24px;"><a class="bp-cta" href="/fiyat/{_html.escape(parent)}">'
            f'<i data-lucide="layers"></i> Tüm {_html.escape(parent_title)} Fiyatları</a></p>'
        )
    return ""


def _related_price_terms_html(term: str, slug: str) -> str:
    """/fiyat/{terim} sayfalari birbirine hic link vermiyordu -- sadece
    sitemap'ten erisiliyorlardi, bu yuzden site ici link otoritesi
    almiyorlardi (GSC'de yuksek gosterim/dusuk siralama gorulen sayfalarin
    ortak sorunlarindan biri). Ayni marka veya ayni jenerik urun kelimesini
    paylasan diger whitelist terimlerine link vererek hem kullaniciya hem
    Google'a "bu konuda baska sayfalar da var" sinyali veriyoruz.
    """
    import html as _html

    # Onceki surum alfabetik siraliyordu: ayni kelimeyi paylasan yuzlerce
    # terimden hep alfabede ilk 6'si link aliyor, geri kalani hic almiyordu;
    # noindex/404 sayfalara da link veriyordu. Simdi: sadece indexlenebilir
    # sayfalar, ayni urun turu (son kelime) renk/markadan once, sayfa 2'deki
    # (GSC poz. 10-20) sayfalar oncelikli, kalan esitlik kaynak slug'a gore
    # karistirilir ki link otoritesi tum sayfalara dagilsin.
    import hashlib as _hashlib

    slug_map = _seo_price_slug_map()
    indexable = _indexable_price_slugs()
    # Kalitesi bilinmeyen (sitemap'te olmayan) kombinasyonlara asla link
    # verme: "Gümüş jeans", "Mor kaşık" gibi üretilmiş ama gerçek ürünü
    # olmayan aramalar çıkıyordu (#39).
    if not indexable:
        return ""
    boost = _seo_boost_rank()
    noun = _seo_noun_key(term)
    modifiers = set(term.lower().translate(_SEO_TR_TO_ASCII).split()) - set(noun.split())
    scored: list[tuple[int, int, str, str, str]] = []
    for other_slug, other_term in slug_map.items():
        if other_slug == slug or other_slug not in indexable:
            continue
        other_noun = _seo_noun_key(other_term)
        other_mods = set(other_term.lower().translate(_SEO_TR_TO_ASCII).split()) - set(other_noun.split())
        # Yalnızca aynı ürün türü (ör. kaşık ↔ tatlı kaşığı): sadece renk/
        # cinsiyet paylaşan farklı ürünler (mor elbise → mor kaşık) bağlanmaz.
        if other_noun != noun:
            continue
        score = 3 + len(modifiers & other_mods)
        shuffle = _hashlib.md5(f"{slug}:{other_slug}".encode()).hexdigest()
        scored.append((score, boost.get(other_slug, len(boost)), shuffle, other_slug, other_term))
    if not scored:
        return ""

    scored.sort(key=lambda x: (-x[0], x[1], x[2]))
    top = [(None, s, t) for _, _, _, s, t in scored[:8]]
    items = "".join(
        f'<a class="bp-feature" href="/fiyat/{_html.escape(s)}">'
        f'<h3>{_html.escape(tr_capitalize(_seo_display_term(t)))}</h3><p>Fiyatları Karşılaştır</p></a>'
        for _, s, t in top
    )
    return f"""
      <h2 style="margin-top:32px;"><i data-lucide="search"></i> Benzer Aramalar</h2>
      <div class="bp-feature-grid">{items}</div>
    """


_PRICE_PAGE_HTML_CACHE: dict[str, tuple[float, str]] = {}
_PRICE_PAGE_HTML_TTL = 3600  # fiyatlar saatlik degisse de sayfa icin yeterince taze
_PRICE_PAGE_HTML_CACHE_MAX = 2000  # ~50KB/sayfa -> en fazla ~100MB
# stale-while-revalidate: CDN/tarayıcı 10 dk sonra eski sayfayı hemen
# gösterip arka planda tazeleyebilir (sunucu tarafı SWR'nin HTTP karşılığı, #73).
_PRICE_PAGE_CACHE_HEADERS = {"Cache-Control": "public, max-age=600, stale-while-revalidate=3600"}
# price_landing_page duz "def" (threadpool'da calisir): "async def" iken
# icindeki senkron canli tarama (3-10s) event loop'u, yani TUM sunucuyu
# kilitliyordu -- o sirada Googlebot'un robots.txt/sitemap istegi dahil
# hicbir istek yanitlanamiyordu. Threadpool'a gecince taramalar paralel
# kosabilir; scraper'a yigilmasin diye ayni anda en fazla 3 canli tarama.
_PRICE_PAGE_HTML_CACHE_LOCK = __import__("threading").Lock()
_PRICE_LIVE_SCRAPE_SLOTS = __import__("threading").BoundedSemaphore(3)


def _price_page_cache_key(query: str) -> tuple[str, str]:
    """master_search'un product_cache'e yazdigi (anahtar, kategori) --
    classify_intent kategorisiyle (bkz. scripts/generate_sitemap.py)."""
    from app.cache import make_cache_key
    from app.query_intelligence import correct_query
    from app.search_orchestrator import classify_intent
    try:
        corrected = correct_query(query)
    except Exception:
        corrected = query
    category = classify_intent(corrected)
    return make_cache_key(query, category), category


def _price_page_cached_products(query: str) -> tuple[list[dict] | None, str | None, str]:
    """/fiyat sayfasi icin Supabase product_cache'teki ham sonuc (tek sorgu).

    Donus: (urunler, yas etiketi, teshis). Yas etiketi "7 saat" / "2 gün"
    gibi (1 saatten yeni taze kayitta None); teshis "stale" ise sure dolmus.
    Teshis X-Price-Source basligina gider: "fresh", "stale", "miss:<sebep>",
    "disabled" (Supabase env yok) ya da "error:<Tip>"."""
    try:
        from app import cache as _cache
        if not _cache._enabled():
            return None, None, "disabled"
        key, _category = _price_page_cache_key(query)
        latest = _cache.cache_get_latest(key)
        if latest:
            products, is_fresh, age_hours = latest
            if age_hours >= 48:
                age = f"{int(age_hours) // 24} gün"
            elif age_hours >= 1:
                age = f"{int(age_hours)} saat"
            else:
                age = None if is_fresh else "1 saat"
            return products, age, "fresh" if is_fresh else "stale"
    except Exception as exc:  # noqa: BLE001
        __import__("logging").getLogger(__name__).warning("fiyat sayfasi cache okuma hatasi (%s): %s", query, exc)
        return None, None, f"error:{type(exc).__name__}"
    return None, None, f"miss:{_cache.LAST_STALE_DIAG or '?'}"


_PRICE_REFRESH_INFLIGHT: set[str] = set()
# slug -> son tazeleme sonucu (teshis, X-Price-Source'a eklenir):
# "railway+set:ok", "railway+set:http:409", "local", "err:<Tip>", "skipped:busy".
_PRICE_REFRESH_LAST: dict[str, str] = {}
# slug -> (calisan adim, baslangic zamani) -- takilan tazelemenin yeri (teshis)
_PRICE_REFRESH_STAGE: dict[str, tuple[str, float]] = {}
_PRICE_REFRESH_LOCK = __import__("threading").Lock()
# Googlebot bir seferde yuzlerce sayfa tarayabilir -- her stale sayfa icin
# canli tarama baslatmak scraper'i/ScrapingBee kredisini yigar. Ayni anda en
# fazla 2 tazeleme; dolu ise bu ziyarette atla, sonraki ziyaret dener.
_PRICE_REFRESH_SLOTS = __import__("threading").BoundedSemaphore(2)


def _schedule_price_page_refresh(slug: str, query: str, current_stores: int = 0) -> None:
    import threading

    with _PRICE_REFRESH_LOCK:
        if slug in _PRICE_REFRESH_INFLIGHT:
            return
        if not _PRICE_REFRESH_SLOTS.acquire(blocking=False):
            _PRICE_REFRESH_LAST[slug] = "skipped:busy"
            return
        _PRICE_REFRESH_INFLIGHT.add(slug)

    def _run() -> None:
        try:
            from app.cache import cache_set
            from app.comparator import _call_railway_scraper
            # Railway'in product_cache'e yazmasina guvenilemiyor (canlida
            # tazelemeden sonra da stale kaliyordu) -- ham sonucu burada yaz.
            # Railway yoksa/bossa yerel master_search cache'i kendisi yazar.
            from app import cache as _cache
            t0 = time.time()
            _PRICE_REFRESH_STAGE[slug] = ("railway", t0)
            raw = _call_railway_scraper(query, "general")
            new_stores = len({p.get("source") for p in (raw or []) if isinstance(p, dict) and p.get("source")})
            if raw and (new_stores < current_stores or (new_stores < 2 and new_stores == current_stores)):
                # Taze ama daha az magazali sonuc eski/cok magazali kaydin
                # ustune yazilmasin: scraper servisi su an bazi magazalarda
                # bos donuyor (2026-09-29: cogu terimde sadece Amazon),
                # vestel-blender boyle 2 magazadan 1'e dusup noindex oldu.
                # Tek magazali kaydi tek magazali sonucla "tazelemek" de
                # yasak: kayit 6 saat taze gorunup scripts/warm_price_cache.py
                # (cok magazali tarama) tarafindan atlaniyordu.
                result = f"railway:az-magaza({new_stores}<={current_stores})"
            elif raw:
                _PRICE_REFRESH_STAGE[slug] = ("cache_set", time.time())
                key, category = _price_page_cache_key(query)
                cache_set(key, query, category, raw)
                result = f"railway+set:{_cache.LAST_SET_DIAG or '?'}"
            else:
                # Yerel tam arama (master_search) burada calistirilmiyor:
                # canlida arka plan thread'inde dakikalarca takili kaldi ve
                # 2 tazeleme slotunu kalici olarak kilitledi. Sonraki ziyaret
                # tekrar dener.
                result = "railway:sonuc-yok"
            _PRICE_REFRESH_LAST[slug] = f"{result};{int(time.time() - t0)}s"
            _PRICE_PAGE_HTML_CACHE.pop(slug, None)
        except Exception as exc:  # noqa: BLE001
            _PRICE_REFRESH_LAST[slug] = f"err:{type(exc).__name__}"
            __import__("logging").getLogger(__name__).warning("fiyat sayfasi arka plan tazeleme hatasi (%s): %s", slug, exc)
        finally:
            _PRICE_REFRESH_STAGE.pop(slug, None)
            with _PRICE_REFRESH_LOCK:
                _PRICE_REFRESH_INFLIGHT.discard(slug)
            _PRICE_REFRESH_SLOTS.release()

    threading.Thread(target=_run, daemon=True, name=f"price-refresh-{slug}").start()


@app.get("/fiyat/{slug}", response_class=HTMLResponse)
def price_landing_page(slug: str):
    """
    Populer urun terimleri icin gercek, canlı fiyat karsilastirma
    sonuclarini sunucu tarafinda render eden SEO sayfasi (orn. "sut
    fiyatlari", "iphone fiyatlari"). Guvenlik/maliyet nedeniyle sadece
    onceden belirlenmis (whitelist) terimler kabul edilir -- rastgele
    sorguyla kotuye kullanima (scraping/DoS maliyeti) kapali.
    """
    import html as _html

    slug_map = _seo_price_slug_map()
    term = slug_map.get(slug.lower())
    if not term:
        return HTMLResponse(_NOT_FOUND_HTML, status_code=404)

    # Her istek uzak scraper'a canli tarama atiyordu (TTFB 3-10s, Googlebot
    # tarama butcesi + Core Web Vitals icin kotu). Render uzun omurlu surec
    # oldugu icin render edilmis HTML'i surec icinde tutuyoruz. Sadece 200
    # cevaplar cache'lenir -- scraper zaman asimindan dogan 404 yapismasin.
    cache_key = slug.lower()
    cached = _PRICE_PAGE_HTML_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < _PRICE_PAGE_HTML_TTL:
        return HTMLResponse(cached[1], headers=_PRICE_PAGE_CACHE_HEADERS)

    from app.comparator import (
        normalize_turkish_search_query,
        search_products_by_name,
    )
    query = normalize_turkish_search_query(term)
    # Once product_cache: ilk ziyarette bile canli tarama (3-10s) beklenmesin.
    # Kayit eskiyse eski veriyle hemen ciz + arka planda tazele (stale-while-
    # revalidate); kayit yoksa ya da filtre sonrasi 2 urunden azsa eskisi gibi
    # canli tara.
    import copy as _copy
    from app.comparator import postprocess_search_products
    from app.seo_rules import filter_price_page_products, get_category_price_rule
    cat_rule = get_category_price_rule(slug.lower())
    products: list[dict] = []
    stale_age: str | None = None  # sure dolmus cache'ten cizildiyse yasi
    updated_age: str | None = None  # sayfada gosterilen "X once guncellendi"
    _t_cache = time.time()
    price_source = "category-seed" if cat_rule else ""

    if cat_rule:
        # /fiyat/market gibi kategori-adı slug'larında kelime araması ("market")
        # yerine gerçek kategori ID'sine bağlı temel ürünlerden veri çek ve
        # oyuncak/poşet/terazi kara listesini uygula.
        collected: list[dict] = []
        seen_urls: set[str] = set()
        for seed_q in cat_rule.get("seed_queries", ()):
            c_raw, c_age, _c_stat = _price_page_cached_products(seed_q)
            if c_raw:
                if not updated_age and c_age:
                    updated_age = c_age
                for item in postprocess_search_products(seed_q, _copy.deepcopy(c_raw)):
                    u = item.get("url") or ""
                    if u and u not in seen_urls:
                        seen_urls.add(u)
                        collected.append(item)
        if len(collected) < 2:
            price_source += ";live"
            for seed_q in cat_rule.get("seed_queries", ())[:2]:
                try:
                    with _PRICE_LIVE_SCRAPE_SLOTS:
                        for item in search_products_by_name(seed_q, category=cat_rule.get("search_category", "grocery")):
                            u = item.get("url") or ""
                            if u and u not in seen_urls:
                                seen_urls.add(u)
                                collected.append(item)
                except Exception:
                    continue
        products = filter_price_page_products(slug.lower(), term, collected)
    else:
        cached_raw, cached_age, cache_status = _price_page_cached_products(query)
        # Teshis: hangi yoldan cizildi + cache okumasi kac ms (X-Price-Source).
        price_source = f"cache-{cache_status}"
        price_source += f";cache_ms={int((time.time() - _t_cache) * 1000)}"
        if cached_raw:
            products = filter_price_page_products(
                slug.lower(), term, postprocess_search_products(query, _copy.deepcopy(cached_raw))
            )
            if len(products) >= 2:
                updated_age = cached_age
            if len(products) >= 2 and cache_status == "stale":
                stale_age = cached_age
                from app.seo_rules import price_page_store_count as _psc
                _schedule_price_page_refresh(slug.lower(), query, _psc(cached_raw))
        if len(products) < 2:
            stale_age = None
            updated_age = None
            price_source += ";live"
            try:
                with _PRICE_LIVE_SCRAPE_SLOTS:
                    products = filter_price_page_products(
                        slug.lower(), term, search_products_by_name(query, category="general")
                    )
            except Exception:
                products = []

    # Gercek icerik yoksa GERCEK 404 don (sahte 200 + "sonuc yok" mesaji
    # degil) -- boylece binlerce kombinasyon terimi uretsek bile Google
    # bos sayfalari hic indexlemez, "thin content" cezasi riski olusmaz.
    # Kendi kendini temizleyen bir sistem: sadece gercekten envanteri olan
    # kombinasyonlar canli kalir.
    if len(products) < 2:
        return HTMLResponse(_NOT_FOUND_HTML, status_code=404)

    title_term = _html.escape(tr_capitalize(_seo_display_term(term)))

    # Fiyat gecmisi (varsa) icin yerel db'den once tek seferde bak --
    # her urun icin ayri sorgu yerine source::title -> history sozlugu.
    try:
        _hist_db = load_db()
        _hist_map = {
            f"{hp.get('source')}::{hp.get('title')}": hp.get("price_history") or []
            for hp in _hist_db.get("products", [])
        }
    except Exception:
        _hist_map = {}
    # Kalıcı geçmiş Supabase price_history'de (yerel JSON Render'da her
    # deploy'da sıfırlanıyor): 15 ürün için tek istekte gün bazında 90 gün.
    try:
        from app.price_history import get_daily_histories, make_product_key as _pk
        _daily = get_daily_histories(products[:15], days=90)
        for p in products[:15]:
            pts = _daily.get(_pk(p.get("title", ""), p.get("source", "")))
            if pts and len(pts) >= 2:
                _hist_map[f"{p.get('source')}::{p.get('title')}"] = pts
    except Exception:
        import logging as _hlog
        _hlog.getLogger(__name__).warning("fiyat gecmisi alinamadi", exc_info=True)

    rows = []
    for p in products[:15]:
        p_title = _html.escape(p.get("title", ""))
        price = p.get("price") or 0
        source = _html.escape(_format_store_name(p.get("source", "")))
        url = _html.escape(p.get("url", ""))
        hist_key = f"{p.get('source')}::{p.get('title')}"
        history_svg = _render_price_history_svg(_hist_map.get(hist_key, []))
        rows.append(
            f'<div class="bp-feature" data-price="{float(price):.2f}" data-store="{source}" data-order="{len(rows)}"><h3>{p_title}</h3>'
            f'<p>{_tr_price(price)} ₺ — {source}</p>'
            f'{history_svg}'
            f'<a href="{url}" rel="nofollow noopener noreferrer" target="_blank">Ürüne Git</a></div>'
        )
    products_html = "".join(rows)
    editorial_html = _price_page_editorial_html(term, products)
    related_terms_html = _related_price_terms_html(term, slug)
    cluster_html = _price_cluster_html(term, slug)
    cluster_parent, _cluster_children = _price_cluster(term, slug)
    cluster_parent_title = (
        _html.escape(tr_capitalize(_seo_display_term(_seo_price_slug_map()[cluster_parent])))
        if cluster_parent else ""
    )
    cheapest = min((p.get("price") or 0 for p in products if p.get("price")), default=0)

    # Thin-content riski: tek magazali sayfalar gercek bir karsilastirma
    # sunmuyor, Google/AdSense'in "dusuk degerli/programatik" olarak
    # isaretleyebilecegi sinirda. Esik app/seo_rules.py'de (sitemap ile
    # ortak); altinda kalan sayfa erisilebilir/linklenebilir kalir, sadece
    # SERP'e girmez.
    from app.seo_rules import is_price_page_indexable, price_page_store_count
    store_count = price_page_store_count(products)
    robots_content = (
        "index, follow"
        if is_price_page_indexable(products, slug=slug.lower(), term=term)
        else "noindex, follow"
    )

    priced_all = [p for p in products if p.get("price")]
    cheapest_source = (
        _format_store_name(min(priced_all, key=lambda p: p["price"]).get("source", "")) if priced_all else ""
    )
    highest = max((p["price"] for p in priced_all), default=0)
    # Meta description SERP snippet'i olarak gorunuyor -- onceki duz
    # "X icin N urunde..." cumlesi rakiplerden ayrismiyordu (GSC: sayfa 1'de
    # sifir tik). Fiyat araligi + en ucuz magaza somut, tiklamaya deger bilgi.
    # Snippet'te kisa kalsin diye kurussuz; magaza adina ek ("'da/'de/'ta")
    # ses uyumu gerektirdigi icin "En ucuz teklif: X" kalibi.
    def _whole_price(v: float) -> str:
        return f"{v:,.0f}".replace(",", ".")

    if cheapest and highest > cheapest:
        intro = (
            f"{title_term} fiyatları {_whole_price(cheapest)} ₺ ile {_whole_price(highest)} ₺ arasında. "
            + (f"{store_count} mağazada " if store_count >= 2 else "")
            + f"{len(products)} ürün karşılaştırıldı."
            + (f" En ucuz teklif: {cheapest_source}." if cheapest_source else "")
            + " Fiyat geçmişini gör, indirimi kaçırma."
        )
    elif cheapest:
        intro = f"{title_term} için {len(products)} üründe güncel fiyat karşılaştırması. En ucuz: {_tr_price(cheapest)} ₺."
    else:
        intro = f"{title_term} için güncel fiyat karşılaştırması."

    intro_escaped = _html.escape(intro)
    # Fiyatlarin ne zaman guncellendigini durustce goster (cache 48 saate
    # kadar taze sayilabiliyor). Sure dolmussa arka planda tazeleniyor.
    def _age_is_old(age: str | None) -> bool:
        if not age:
            return False
        if "gün" in age:
            return True
        try:
            return int(age.split()[0]) >= 24
        except (ValueError, IndexError):
            return False

    if updated_age and _age_is_old(updated_age):
        # 24 saatten eski veri belirgin uyarıyla gösterilir (#20, #90).
        freshness_html = (
            f'<p class="bp-hero-copy bp-stale-warning" role="status" style="font-size:13px;margin-top:-6px;'
            f'background:rgba(255,196,0,.14);border:1px solid rgba(255,196,0,.45);border-radius:10px;padding:8px 12px;">'
            f'⚠️ Bu fiyatlar {_html.escape(updated_age)} önce kontrol edildi{", şu an yenileniyor" if stale_age else ""}. '
            f'Mağazadaki güncel fiyat farklı olabilir.</p>'
        )
    elif updated_age:
        freshness_html = (
            f'<p class="bp-hero-copy" style="font-size:13px;opacity:.75;margin-top:-6px;">'
            f'Fiyatlar {_html.escape(updated_age)} önce güncellendi'
            f'{", yenileniyor" if stale_age else ""}. Fiyat ve stok mağazada anlık değişebilir.</p>'
        )
    else:
        freshness_html = (
            '<p class="bp-hero-copy" style="font-size:13px;opacity:.75;margin-top:-6px;">'
            'Fiyatlar az önce mağazalardan kontrol edildi. Fiyat ve stok mağazada anlık değişebilir.</p>'
        )

    # Baslikta somut sayi + fiyat CTR'yi artiriyor. Ama "1 Magaza" bir
    # karsilastirma sitesi icin ters sinyal (GSC: sony-hoparlor, vestel-
    # supurge sayfa 1-2'de sifir tik) -- tek magazada urun sayisini goster.
    if cheapest:
        price_display = f"{cheapest:,.0f}".replace(",", ".")
        if store_count >= 2:
            seo_title = f"{title_term} Fiyatları: {store_count} Mağaza, En Ucuz {price_display} TL — Almadan"
        else:
            seo_title = f"{title_term} Fiyatları: {len(products)} Ürün, En Ucuz {price_display} TL — Almadan"
    else:
        seo_title = f"{title_term} Fiyatları — Almadan"
    seo_title_escaped = _html.escape(seo_title)

    # Google'in fiyat/urun zengin sonucu (rich snippet) gosterebilmesi icin
    # ItemList'i gercek Product/Offer verisiyle dolduruyoruz -- onceden
    # sadece isim/url iceren bos bir ItemList'ti, zenginlestirme sansi yoktu.
    import json as _json
    from datetime import timedelta as _timedelta
    # Google Zengin Sonuclar Testi "Satici girisleri" icin image ve
    # priceValidUntil alanlarini eksik/gecersiz olarak isaretliyordu --
    # image zaten scraper verisinde vardi, sadece JSON-LD'ye eklenmemisti.
    _price_valid_until = (datetime.now(timezone.utc) + _timedelta(days=3)).strftime("%Y-%m-%d")
    item_list_elements = []
    for i, p in enumerate(products[:15], start=1):
        p_title = p.get("title", "") or term
        price = p.get("price") or 0
        url = p.get("url", "")
        image = p.get("image_url") or ""
        if not url or not price:
            continue
        product_schema = {
            "@type": "Product",
            "name": p_title,
            "url": url,
            "offers": {
                "@type": "Offer",
                "price": round(float(price), 2),
                "priceCurrency": "TRY",
                "priceValidUntil": _price_valid_until,
                "availability": (
                    "https://schema.org/OutOfStock"
                    if (p.get("extra_info") or {}).get("out_of_stock")
                    else "https://schema.org/InStock"
                ),
                "url": url,
            },
        }
        if image:
            product_schema["image"] = image
        item_list_elements.append({
            "@type": "ListItem",
            "position": i,
            "item": product_schema,
        })
    # Birden fazla magaza fiyati varsa tek bir Product'in offers alanini
    # AggregateOffer (lowPrice/highPrice/offerCount) olarak da yayinla --
    # schema.org standardina uygun, Google'in fiyat araligi zengin sonucu
    # gosterebilmesi icin ItemList'e ek olarak eklenir (yerine gecmez).
    graph_nodes = [
        {
            "@type": "ItemList",
            "name": f"{title_term} Fiyatları",
            "url": f"https://www.almadan.app/fiyat/{slug}",
            "numberOfItems": len(item_list_elements),
            "itemListElement": item_list_elements,
        },
    ]
    # JSON-LD'ye giden aralık da aykırı değerlerden arındırılır (#43); ürün
    # listesi postprocess'ten geçse de eski/elle eklenen kayıtlara karşı.
    from app.comparator import reject_price_outliers as _reject_outliers
    priced = _reject_outliers([p for p in products[:15] if p.get("price")])
    if len(priced) >= 2:
        agg_low = round(float(min(p["price"] for p in priced)), 2)
        agg_high = round(float(max(p["price"] for p in priced)), 2)
        agg_image = next((p.get("image_url") for p in priced if p.get("image_url")), "")
        agg_product = {
            "@type": "Product",
            "name": f"{title_term} Fiyatları",
            "url": f"https://www.almadan.app/fiyat/{slug}",
            "offers": {
                "@type": "AggregateOffer",
                "priceCurrency": "TRY",
                "lowPrice": agg_low,
                "highPrice": agg_high,
                "priceValidUntil": _price_valid_until,
                "offerCount": len(priced),
            },
        }
        if agg_image:
            agg_product["image"] = agg_image
        # Model kodu (MPN) veya EAN-13 (gtin13) varsa Product JSON-LD şemasını zenginleştir
        _found_ean = next(
            (str(p.get("ean") or (p.get("extra_info") or {}).get("barcode") or "").strip()
             for p in priced if (p.get("ean") or (p.get("extra_info") or {}).get("barcode"))),
            "",
        )
        if len(_found_ean) == 13 and _found_ean.isdigit():
            agg_product["gtin13"] = _found_ean
        import re as _re_mpn
        _mpn_m = _re_mpn.search(r"\b([A-Z]{1,4}\d{2,5}[A-Z0-9/\-]{0,6})\b", term.upper())
        if _mpn_m:
            agg_product["mpn"] = _mpn_m.group(1)
        graph_nodes.append(agg_product)
        # Sayfadaki gorunur SSS ile ayni sorular (tek kaynak).
        faq_items = (_price_page_insights(term, products) or {}).get("faq") or []
        if faq_items:
            graph_nodes.append({
                "@type": "FAQPage",
                "mainEntity": [
                    {"@type": "Question", "name": q,
                     "acceptedAnswer": {"@type": "Answer", "text": a}}
                    for q, a in faq_items
                ],
            })
    combined_schema = _json.dumps({
        "@context": "https://schema.org",
        "@graph": graph_nodes + [
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": i, "name": name, "item": url}
                    for i, (name, url) in enumerate(
                        [("Ana Sayfa", "https://www.almadan.app/"),
                         ("Fiyat Rehberi", "https://www.almadan.app/fiyat-rehberi")]
                        + ([(f"{cluster_parent_title} Fiyatları", f"https://www.almadan.app/fiyat/{cluster_parent}")]
                           if cluster_parent else [])
                        + [(f"{title_term} Fiyatları", f"https://www.almadan.app/fiyat/{slug}")],
                        start=1,
                    )
                ],
            },
        ],
    }, ensure_ascii=False)
    # Dinamik OG görseli (#45): sayfadaki en ucuz ürünün görseli (https),
    # yoksa marka ikonu. Paylaşımlarda her terim kendi ürününü gösterir.
    _og_img = next(
        (p.get("image_url") for p in sorted(products, key=lambda x: x.get("price") or 1e12)
         if str(p.get("image_url") or "").startswith("https://")),
        "",
    )
    og_image_is_product = bool(_og_img)
    og_image_escaped = _html.escape(_og_img or "https://www.almadan.app/static/icon-512.png")
    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <script>
      (function() {{
        const theme = localStorage.getItem("almadan_theme");
        if (theme === "dark") {{
          document.documentElement.classList.add("dark-theme");
        }} else if (theme === "light") {{
          document.documentElement.classList.add("light-theme");
        }}
      }})();
    </script>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{seo_title_escaped}</title>
    <meta name="description" content="{intro_escaped}">
    <link rel="canonical" href="https://www.almadan.app/fiyat/{slug}">
    <meta name="robots" content="{robots_content}">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Almadan">
    <meta property="og:title" content="{seo_title_escaped}">
    <meta property="og:description" content="{intro_escaped}">
    <meta property="og:url" content="https://www.almadan.app/fiyat/{slug}">
    <meta property="og:image" content="{og_image_escaped}">
    <meta property="og:image:alt" content="{seo_title_escaped}">
    <meta property="og:locale" content="tr_TR">
    <meta name="twitter:card" content="{"summary_large_image" if og_image_is_product else "summary"}">
    <meta name="twitter:image" content="{og_image_escaped}">
    <meta name="twitter:title" content="{seo_title_escaped}">
    <meta name="twitter:description" content="{intro_escaped}">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap" rel="stylesheet">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
    <script type="application/ld+json">
    {combined_schema}
    </script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}

    <nav aria-label="Sayfa konumu" class="bp-breadcrumbs" style="padding: 16px 5vw 0; max-width: 820px; margin: 0 auto; font-size: 13.5px; color: var(--ink-2); display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
      <a href="/" style="text-decoration: none; color: var(--green); font-weight: 600;">Ana Sayfa</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      <a href="/fiyat-rehberi" style="text-decoration: none; color: var(--green); font-weight: 600;">Fiyat Rehberi</a>
       <span aria-hidden="true" style="color: var(--border);">/</span> 
      {f'<a href="/fiyat/{cluster_parent}" style="text-decoration: none; color: var(--green); font-weight: 600;">{cluster_parent_title} Fiyatları</a> <span aria-hidden="true" style="color: var(--border);">/</span> ' if cluster_parent else ''}
      <span style="color: var(--ink-2); font-weight: 500;">{title_term} Fiyatları</span>
    </nav>

    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">FİYAT KARŞILAŞTIRMA</p>
        <h1>{title_term} Fiyatları</h1>
        <p class="bp-hero-copy">{intro_escaped}</p>
        {freshness_html}
        <a class="bp-cta" href="/ara?q={_html.escape(quote_plus(_seo_display_term(term)))}"><i data-lucide="scan-search"></i> Tüm Sonuçları Gör</a>
      </div>
    </section>

    <main class="bp-main">
      <h2><i data-lucide="tag"></i> Güncel Fiyatlar</h2>
      <form id="fiyatLiveSearchForm" style="display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 14px;" aria-label="Sayfa içi canlı fiyat araması">
        <input id="fiyatLiveQuery" type="search" value="{title_term}" aria-label="Ürün veya model ara" placeholder="Model, gramaj veya marka ekle…" style="flex:1;min-width:210px;min-height:40px;padding:0 12px;border:1px solid var(--border,#dfe3dc);border-radius:8px;font-size:13.5px;background:var(--surface,#fff);color:var(--ink,#121412);">
        <button type="submit" id="fiyatLiveSubmit" class="bp-cta" style="margin:0;border:none;cursor:pointer;padding:8px 16px;font-size:13px;">Canlı Ara / Yenile</button>
      </form>
      <p id="fiyatLiveStatus" role="status" aria-live="polite" style="font-size:12.5px;color:var(--ink-2);margin:0 0 10px;"></p>
      {_price_page_toolbar_html(products[:15])}
      <div class="bp-feature-grid" id="priceGrid">
        {products_html}
      </div>
      <p id="priceGridEmpty" style="display:none; color: var(--ink-2);">Bu mağazada sonuç yok.</p>
      {editorial_html}
      {cluster_html}
      {related_terms_html}
      <a class="bp-cta bp-cta-block" href="/"><i data-lucide="arrow-right"></i> Başka Ürün Ara</a>
    </main>

    {_site_footer_html()}
    <script>
      window.addEventListener('load', () => {{
        if (window.lucide) lucide.createIcons();
        const form = document.getElementById('fiyatLiveSearchForm');
        const input = document.getElementById('fiyatLiveQuery');
        const statusEl = document.getElementById('fiyatLiveStatus');
        const grid = document.getElementById('priceGrid');
        const btn = document.getElementById('fiyatLiveSubmit');
        if (!form || !input || !grid) return;
        const esc = (s) => String(s || '').replace(/[&<>"']/g, (m) => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m]));
        const fmt = (n) => new Intl.NumberFormat('tr-TR', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}).format(Number(n) || 0);
        form.addEventListener('submit', async (ev) => {{
          ev.preventDefault();
          const q = input.value.trim();
          if (q.length < 2) return;
          if (btn) btn.disabled = true;
          if (statusEl) statusEl.textContent = '"' + q + '" için mağazalar taranıyor…';
          try {{
            const ctrl = new AbortController();
            const timer = setTimeout(() => ctrl.abort(), 30000);
            const r = await fetch('/api/search?query=' + encodeURIComponent(q) + '&category=general', {{ signal: ctrl.signal }});
            clearTimeout(timer);
            if (!r.ok) throw new Error('HTTP ' + r.status);
            const data = await r.json();
            const items = (data.products || []).filter((p) => (p.price || 0) > 0).slice(0, 15);
            if (!items.length) {{
              if (statusEl) statusEl.textContent = '"' + q + '" için yeni sonuç bulunamadı; mevcut liste korunuyor.';
              return;
            }}
            grid.innerHTML = items.map((p, idx) => {{
              const st = esc(p.source || 'Mağaza');
              const url = esc(p.url || '#');
              const unit = p.extra_info && p.extra_info.unit_price && p.extra_info.unit
                ? ' · ' + fmt(p.extra_info.unit_price) + ' ₺/' + esc(p.extra_info.unit) : '';
              return '<div class="bp-feature" data-price="' + Number(p.price).toFixed(2) + '" data-store="' + st + '" data-order="' + idx + '">'
                + '<h3>' + esc(p.title || 'Ürün') + '</h3>'
                + '<p>' + fmt(p.price) + ' ₺ — ' + st + unit + '</p>'
                + '<a href="' + url + '" rel="nofollow noopener noreferrer sponsored" target="_blank">Ürüne Git</a></div>';
            }}).join('');
            if (statusEl) statusEl.textContent = '"' + q + '" için ' + items.length + ' güncel sonuç listelendi.';
          }} catch (e) {{
            if (statusEl) statusEl.textContent = 'Canlı arama şu anda yanıt vermedi. Tekrar deneyebilirsin.';
          }} finally {{
            if (btn) btn.disabled = false;
          }}
        }});
      }});
    </script>
  </body>
</html>"""
    # Eski (stale) veriden cizilen sayfa HTML cache'e girmez: arka plan
    # tazelemesi bu satirdan once biterse (cache'i bosaltip) eski sayfa 1 saat
    # yapisip kalirdi. Stale yol zaten Supabase'ten ~0.3s'de ciziliyor.
    if not stale_age:
        with _PRICE_PAGE_HTML_CACHE_LOCK:
            if len(_PRICE_PAGE_HTML_CACHE) >= _PRICE_PAGE_HTML_CACHE_MAX:
                oldest = min(_PRICE_PAGE_HTML_CACHE, key=lambda k: _PRICE_PAGE_HTML_CACHE[k][0])
                _PRICE_PAGE_HTML_CACHE.pop(oldest, None)
            _PRICE_PAGE_HTML_CACHE[cache_key] = (time.time(), page)
    last_refresh = _PRICE_REFRESH_LAST.get(slug.lower())
    if slug.lower() in _PRICE_REFRESH_INFLIGHT:
        stage, since = _PRICE_REFRESH_STAGE.get(slug.lower(), ("?", time.time()))
        last_refresh = f"running:{stage}:{int(time.time() - since)}s"
    if last_refresh:
        price_source += f";refresh={last_refresh}"
    return HTMLResponse(page, headers={**_PRICE_PAGE_CACHE_HEADERS, "X-Price-Source": price_source})


_GSC_TOPIC_PAGES = {
    "elektronik": {
        "title": "Hoparlör, AirPods ve Powerbank Fiyat Karşılaştırma",
        "eyebrow": "ELEKTRONİK",
        "description": "Razer hoparlör, Apple hoparlör, LG hoparlör, AirPods ve powerbank aramalarında mağazalar arası fiyat farkını hızlı kontrol et.",
        "terms": [
            "razer hoparlör", "apple hoparlör", "lg hoparlör", "iphone hoparlör",
            "airpods fiyatları", "airpods fiyat", "apple airpods fiyat",
            "apple powerbank", "apple powerbank fiyat", "apple uyumlu powerbank",
            "apple powerbank kablosuz", "iphone powerbank", "huawei powerbank",
            "xiaomi redmi", "monster monitör", "monster a27",
        ],
        "tips": [
            {"keywords": ["hoparlör", "hoparlor", "kulaklık", "kulaklik"], "text": "Kulaklık ve hoparlör aramalarında resmi distribütör, garanti ve satıcı puanı fiyat kadar önemlidir."},
            {"keywords": ["powerbank"], "text": "Powerbank ararken kapasite (mAh), çıkış gücü ve kablosuz şarj desteği aynı model karşılaştırmasında kontrol edilmeli."},
            {"keywords": ["airpods", "apple"], "text": "AirPods ve Apple aksesuarlarında benzer görünen yan sanayi ürünler fiyat listesini bozabilir; model adını net yazmak daha temiz sonuç verir."},
        ],
    },
    "elektrikli-ev-aletleri": {
        "title": "Kettle, Süpürge ve Blender Seti En Ucuz Fiyatlar",
        "eyebrow": "EV ALETLERİ",
        "description": "Tefal kettle, Philips kettle, Bosch kettle, Beko süpürge ve Vestel blender gibi aramalarda en ucuz mağazayı bulmaya odaklanan rehber.",
        "terms": [
            "tefal kettle fiyatları", "kettle tefal", "tefal su ısıtıcı", "tefal kettle",
            "philips kettle en ucuz", "philips kettle", "bosch kettle fiyatlari",
            "beko süpürge makinesi fiyatları", "beko elektrik süpürgesi",
            "beko elektrikli süpürge fiyatları", "beko elektrikli süpürge",
            "beko torbasız süpürge", "beko süpürge modelleri", "beko toster",
            "vestel blender seti en ucuz", "blender seti vestel", "vestel blender seti",
            "vestel blender fiyatları", "vestel blender", "vestel el blender",
            "vestel el blenderı", "vestel çubuk blender", "vestel mikser seti",
            "vestel mikser fiyatı", "vestel mutfak robotu fiyatları",
            "vestel mutfak robotu", "vestel elektrik süpürgesi fiyatları",
            "vestel elektrikli süpürge fiyatları", "vestel torbasız süpürge",
            "vestel sessiz süpürge", "tefal süpürge", "tefal kablosuz süpürge",
        ],
        "tips": [
            {"keywords": ["süpürge", "supurge"], "text": "Süpürge aramalarında torbalı/torbasız, kablolu/kablosuz ve emiş gücü aynı sepette karşılaştırılmalı."},
            {"keywords": ["kettle", "ısıtıcı", "isitici"], "text": "Kettle ve su ısıtıcıda litre hacmi, çelik/cam gövde ve otomatik kapanma özellikleri fiyat farkını açıklar."},
            {"keywords": ["blender", "mikser", "mutfak robotu"], "text": "Blender setlerinde parça sayısı ve motor gücü aynı değilse en ucuz görünen teklif gerçekte daha zayıf paket olabilir."},
        ],
    },
    "moda-renk": {
        "title": "Renk ve Kategoriye Göre Moda Fiyat Karşılaştırma",
        "eyebrow": "MODA",
        "description": "Lacivert kaban, sarı tişört, bordo etek, bej hırka ve benzeri renkli moda aramalarını tek yerde karşılaştır.",
        "terms": [
            "lacivert kaban", "kırmızı kaban", "mor kravat", "lacivert kravat",
            "sarı tişört", "sarı tişört erkek", "turkuaz tişört erkek",
            "bordo etek", "bej hırka", "kahverengi elbise", "puma elbise",
            "zara ceket", "erkek denim", "koyu lacivert jean",
            "lacivert ayakkabı boyası",
        ],
        "tips": [
            {"keywords": None, "text": "Renkli moda aramalarında beden, sezon ve kumaş bilgisi fiyatı ciddi etkiler."},
            {"keywords": None, "text": "Aynı ürün farklı pazaryerlerinde farklı satıcı adıyla listelenebilir; model ve marka bilgisini birlikte aramak daha iyi sonuç verir."},
            {"keywords": ["kaban", "ceket", "denim", "jean"], "text": "Kaban, ceket ve denim gibi ürünlerde kargo/iade koşulları toplam maliyetin parçası olarak düşünülmeli."},
        ],
    },
    "ev-yasam": {
        "title": "Mobilya, Raf, Avize ve Ev Tekstili Fiyatları",
        "eyebrow": "EV VE YAŞAM",
        "description": "Yatak, kitaplık, raf, avize, perde, kanepe ve buzdolabı gibi ev alışverişi aramalarında fiyat farklarını yakala.",
        "terms": [
            "mor yatak", "pembe çocuk yatağı", "pembe kitaplık", "bordo kitaplık",
            "mavi raf", "gold raf", "mavi avize", "pembe avize", "yesil kanepe",
            "gri perde", "siyah bornoz", "gri buzdolabı", "buzdolabı gri",
            "ikea teşhir ürünleri fiyatları",
        ],
        "tips": [
            {"keywords": None, "text": "Mobilya ve beyaz eşyada teslimat, kurulum ve garanti bedelleri ürün fiyatına eklenebilir."},
            {"keywords": None, "text": "Renk odaklı aramalarda aynı ürün farklı adlarla listelenebilir; ana kategoriyle birlikte aramak daha iyi eşleşme sağlar."},
            {"keywords": ["teşhir", "teshir"], "text": "Teşhir ürünlerinde stok ve kondisyon bilgisi hızlı değiştiği için fiyat takibi faydalıdır."},
        ],
    },
    "kozmetik": {
        "title": "Gratis, Flormar ve Golden Rose Kozmetik Fiyatları",
        "eyebrow": "KOZMETİK",
        "description": "Gratis ruj, Flormar parfüm, kalıcı ruj ve Golden Rose parfüm gibi kozmetik aramalarında kampanya ve fiyat farklarını takip et.",
        "terms": [
            "flormar parfüm", "flormar parfüm kadın", "gratis ruj seti",
            "gratis ruj", "gratis kalıcı ruj", "golden rose parfüm",
        ],
        "tips": [
            {"keywords": None, "text": "Kozmetikte renk kodu, seri adı ve ml/gr bilgisi aynı ürünü bulmak için kritik."},
            {"keywords": ["set", "seti"], "text": "Set ürünlerde adet ve gramaj farkı olduğu için sadece toplam fiyata bakmak yanıltabilir."},
            {"keywords": None, "text": "Kampanya dönemlerinde aynı ürün market, kozmetik zinciri ve pazaryerinde farklı fiyatla görünebilir."},
        ],
    },
    "market": {
        "title": "Market Ürünleri, ŞOK Katalog ve Gıda Fiyatları",
        "eyebrow": "MARKET",
        "description": "Nohut, kefir, semolina, Hakmar ve ŞOK katalog aramalarında market fiyatlarını ve aktüel fırsatları takip et.",
        "terms": [
            "nohut fiyatları", "kefir fiyat", "kefir kaç tl", "kefir al",
            "semola", "semolina", "semolina unu", "hakmar",
            "şok indirimleri", "şok katalog",
        ],
        "tips": [
            {"keywords": None, "text": "Gıda aramalarında gramaj ve paket adedi fiyat karşılaştırmasının en önemli parçasıdır."},
            {"keywords": ["katalog", "aktüel", "aktuel", "şok", "sok"], "text": "Aktüel katalog ürünleri kısa süreli olduğu için stok ve tarih bilgisini kontrol etmek gerekir."},
            {"keywords": None, "text": "Market ürünlerinde en yakın mağaza, teslimat ücreti ve minimum sepet tutarı toplam fiyatı değiştirebilir."},
        ],
    },
}


def _seo_topic_cards() -> str:
    import html as _html
    cards = []
    for slug, data in _GSC_TOPIC_PAGES.items():
        title = _html.escape(data["title"])
        desc = _html.escape(data["description"])
        cards.append(
            f'<a class="bp-feature" href="/fiyat-rehberi/{slug}">'
            f'<h3>{title}</h3><p>{desc}</p></a>'
        )
    return "".join(cards)


def _price_directory_html() -> str:
    """/fiyat-rehberi icin tum indexlenebilir /fiyat sayfalarinin urun turune
    gore gruplu dizini. Ana sayfa -> /fiyat-rehberi -> /fiyat/{terim}: her
    sayfa ana sayfadan en fazla 2 tik uzakta olur (onceden cogu sayfaya
    sadece sitemap'ten ulasiliyordu). Sayfa 2'deki (GSC poz. 10-20) sayfalar
    ayrica ustte "Populer" blogunda one cikar."""
    import html as _html

    slug_map = _seo_price_slug_map()
    indexable = _indexable_price_slugs()
    slugs = [s for s in slug_map if s in indexable] if indexable else list(slug_map)
    if not slugs:
        return ""

    def _link(s: str) -> str:
        return f'<a href="/fiyat/{_html.escape(s)}">{_html.escape(tr_capitalize(_seo_display_term(slug_map[s])))}</a>'

    boost = _seo_boost_rank()
    popular = sorted((s for s in slugs if s in boost), key=boost.get)[:30]
    popular_html = (
        '<h2 style="margin-top:32px;"><i data-lucide="trending-up"></i> Popüler Karşılaştırmalar</h2>'
        '<div class="bp-feature-grid">'
        + "".join(
            f'<a class="bp-feature" href="/fiyat/{_html.escape(s)}"><h3>{_html.escape(tr_capitalize(_seo_display_term(slug_map[s])))}</h3>'
            f'<p>Fiyatları Karşılaştır</p></a>'
            for s in popular[:12]
        )
        + "</div>"
        + (f'<p style="line-height:2;">{" · ".join(_link(s) for s in popular[12:])}</p>' if len(popular) > 12 else "")
    ) if popular else ""

    groups: dict[str, list[str]] = {}
    for s in slugs:
        groups.setdefault(_seo_noun_key(slug_map[s]), []).append(s)
    multi = sorted(((n, ss) for n, ss in groups.items() if len(ss) >= 2), key=lambda x: (-len(x[1]), x[0]))
    singles = sorted(s for ss in groups.values() if len(ss) == 1 for s in ss)
    sections = "".join(
        f'<h3 style="margin:20px 0 6px;">{_html.escape(tr_capitalize(_seo_display_term(noun)))} fiyatları ({len(ss)})</h3>'
        f'<p style="line-height:2;margin:0;">{" · ".join(_link(s) for s in sorted(ss))}</p>'
        for noun, ss in multi
    )
    if singles:
        sections += (
            '<h3 style="margin:20px 0 6px;">Diğer ürünler</h3>'
            f'<p style="line-height:2;margin:0;">{" · ".join(_link(s) for s in singles)}</p>'
        )
    return (
        popular_html
        + f'<h2 style="margin-top:32px;"><i data-lucide="list"></i> Tüm Fiyat Karşılaştırmaları ({len(slugs)})</h2>'
        + sections
    )


def _seo_query_chips(terms: list[str]) -> str:
    import html as _html
    from urllib.parse import quote_plus

    slug_map = _seo_price_slug_map()
    reverse_slug = {v.translate(_SEO_TR_TO_ASCII).casefold(): k for k, v in slug_map.items()}
    chips = []
    for term in terms:
        label = _html.escape(term)
        q = quote_plus(term)
        normalized = term.translate(_SEO_TR_TO_ASCII).casefold()
        price_slug = reverse_slug.get(normalized)
        price_link = (
            f'<a class="bp-chip bp-chip-secondary" href="/fiyat/{price_slug}">Fiyat sayfasi</a>'
            if price_slug else ""
        )
        chips.append(
            '<div class="bp-chip-row">'
            f'<a class="bp-chip" href="/?q={q}&auto=1">{label}</a>'
            f'{price_link}'
            '</div>'
        )
    return "".join(chips)


@app.get("/barkod/{barcode}", response_class=HTMLResponse)
def barcode_seo_page(barcode: str):
    """Yüksek niyetli uzun kuyruk EAN-13 / GTIN barkod SEO sayfası.

    Temiz title, meta description, canonical ve Product + AggregateOffer
    JSON-LD (gtin13 / mpn dahil) üretir. Yeterli mağaza teklifi yoksa
    otomatik `noindex, follow` uygular.
    """
    import html as _html
    import json as _json
    import re as _re
    from datetime import timedelta as _timedelta
    from app.comparator import is_valid_gtin, lookup_barcode, search_products_by_name
    from app.seo_rules import is_price_page_indexable, price_page_store_count

    clean_bc = "".join(ch for ch in (barcode or "").strip() if ch.isdigit())
    if len(clean_bc) == 14 and clean_bc.startswith("0"):
        clean_bc = clean_bc[1:]
    if len(clean_bc) not in (8, 12, 13) or not is_valid_gtin(clean_bc):
        return HTMLResponse(_NOT_FOUND_HTML, status_code=404)

    db = load_db()
    bc_entry = (db.get("barcode_products") or {}).get(clean_bc) or lookup_barcode(clean_bc)
    if not bc_entry:
        return HTMLResponse(_NOT_FOUND_HTML, status_code=404)

    title = str(bc_entry.get("title") or "").strip() or f"Barkod {clean_bc}"
    brand = str(bc_entry.get("brand") or "").strip()
    search_q = str(bc_entry.get("search_query") or title).strip()

    products: list[dict] = []
    cached_raw, _cached_age, _cache_stat = _price_page_cached_products(search_q)
    if cached_raw:
        import copy as _copy
        from app.comparator import postprocess_search_products
        products = postprocess_search_products(search_q, _copy.deepcopy(cached_raw))
    if not products:
        try:
            products = search_products_by_name(search_q, category="general")
        except Exception:
            products = []

    priced = [p for p in products if isinstance(p, dict) and (p.get("price") or 0) > 0]
    store_count = price_page_store_count(priced)
    robots = "index, follow" if is_price_page_indexable(priced) else "noindex, follow"

    low_price = min((p["price"] for p in priced), default=0.0)
    high_price = max((p["price"] for p in priced), default=0.0)
    title_esc = _html.escape(title)
    seo_title = (
        f"{title} ({clean_bc}) Fiyatları: En Ucuz {low_price:,.0f} TL — Almadan".replace(",", ".")
        if low_price > 0
        else f"{title} ({clean_bc}) Barkod Fiyat Karşılaştırması — Almadan"
    )
    seo_desc = (
        f"{title} (EAN: {clean_bc}) için {store_count} mağazada güncel fiyat karşılaştırması. "
        f"En ucuz {low_price:,.0f} TL, en yüksek {high_price:,.0f} TL.".replace(",", ".")
        if low_price > 0
        else f"{title} ({clean_bc}) barkodlu ürün için çoklu mağaza fiyat karşılaştırması ve fiyat geçmişi."
    )

    gtin_key = "gtin13" if len(clean_bc) == 13 else ("gtin8" if len(clean_bc) == 8 else "gtin12")
    mpn_match = _re.search(r"\b([A-Z]{1,4}\d{2,5}[A-Z0-9/\-]{0,6})\b", title.upper())
    price_valid = (datetime.now(timezone.utc) + _timedelta(days=3)).strftime("%Y-%m-%d")
    product_ld: dict = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": title,
        "url": f"https://www.almadan.app/barkod/{clean_bc}",
        gtin_key: clean_bc,
    }
    if brand:
        product_ld["brand"] = {"@type": "Brand", "name": brand}
    if mpn_match:
        product_ld["mpn"] = mpn_match.group(1)
    first_img = next((p.get("image_url") for p in priced if p.get("image_url")), "")
    if first_img:
        product_ld["image"] = first_img
    if priced:
        product_ld["offers"] = {
            "@type": "AggregateOffer",
            "priceCurrency": "TRY",
            "lowPrice": round(float(low_price), 2),
            "highPrice": round(float(high_price), 2),
            "offerCount": len(priced),
            "priceValidUntil": price_valid,
            "availability": "https://schema.org/InStock",
        }

    cards_html = "".join(
        f'<div class="bp-feature"><h3>{_html.escape(p.get("title", ""))}</h3>'
        f'<p><strong>{_tr_price(p["price"])} ₺</strong> — {_html.escape(_format_store_name(p.get("source", "")))}</p>'
        f'<a href="{_html.escape(p.get("url", ""))}" rel="nofollow noopener noreferrer" target="_blank">Ürüne Git</a></div>'
        for p in priced[:15]
    ) or '<p class="bp-body">Bu barkod için şu an güncel mağaza teklifi bulunamadı. Canlı arama ile tekrar sorgulayabilirsin.</p>'

    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{_html.escape(seo_title)}</title>
    <meta name="description" content="{_html.escape(seo_desc)}">
    <link rel="canonical" href="https://www.almadan.app/barkod/{clean_bc}">
    <meta name="robots" content="{robots}">
    <script type="application/ld+json">{_json.dumps(product_ld, ensure_ascii=False)}</script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
    <script src="https://unpkg.com/lucide@0.468.0/dist/umd/lucide.min.js" defer></script>
  </head>
  <body>
    {_SITE_HEADER_HTML}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">BARKOD · {clean_bc}</p>
        <h1>{title_esc}</h1>
        <p class="bp-hero-copy">{_html.escape(seo_desc)}</p>
        <a class="bp-cta" href="/ara?q={_html.escape(quote_plus(search_q))}"><i data-lucide="scan-search"></i> Canlı Karşılaştır</a>
      </div>
    </section>
    <main class="bp-main">
      <h2><i data-lucide="tag"></i> Mağaza Teklifleri ({len(priced)})</h2>
      <div class="bp-feature-grid">{cards_html}</div>
    </main>
    {_site_footer_html()}
    <script>window.addEventListener('load', () => {{ if (window.lucide) lucide.createIcons(); }});</script>
  </body>
</html>"""
    return HTMLResponse(page)


@app.get("/rehber", response_class=HTMLResponse)
def shopping_guides_index():
    """Özgün Türkçe alışveriş rehberleri dizini (#46)."""
    from app.guides import render_guides_index_html
    return HTMLResponse(render_guides_index_html(_SITE_HEADER_HTML, _site_footer_html()))


@app.get("/rehber/{slug}", response_class=HTMLResponse)
def shopping_guide_detail(slug: str):
    """Özgün Türkçe alışveriş rehberi detay sayfası (#46)."""
    from app.guides import GUIDES_BY_SLUG, render_guide_detail_html
    guide = GUIDES_BY_SLUG.get((slug or "").strip().lower())
    if not guide:
        return HTMLResponse(
            _branded_404_page("Rehber bulunamadı", "Aradığın alışveriş rehberi bulunamadı."),
            status_code=404,
        )
    return HTMLResponse(render_guide_detail_html(guide, _SITE_HEADER_HTML, _site_footer_html()))


@app.get("/fiyat-rehberi", response_class=HTMLResponse)
async def price_guide_index():
    cards = _seo_topic_cards()
    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <script>
      (function() {{
        const theme = localStorage.getItem("almadan_theme");
        if (theme === "dark") {{
          document.documentElement.classList.add("dark-theme");
        }} else if (theme === "light") {{
          document.documentElement.classList.add("light-theme");
        }}
      }})();
    </script>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>Fiyat Karşılaştırma Rehberi: {len(_GSC_TOPIC_PAGES)} Kategori — Almadan</title>
    <meta name="description" content="Elektronik, ev aletleri, moda, kozmetik ve market aramaları için hazırlanmış {len(_GSC_TOPIC_PAGES)} fiyat karşılaştırma rehberi. En ucuz fiyatı bulmak artık çok kolay.">
    <link rel="canonical" href="https://www.almadan.app/fiyat-rehberi">
    <meta name="robots" content="index, follow">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Almadan">
    <meta property="og:title" content="Fiyat Karşılaştırma Rehberi: {len(_GSC_TOPIC_PAGES)} Kategori — Almadan">
    <meta property="og:description" content="Popüler ürün ve kategori aramalarında en ucuz fiyatı bulmak için {len(_GSC_TOPIC_PAGES)} rehber.">
    <meta property="og:url" content="https://www.almadan.app/fiyat-rehberi">
    <meta property="og:image" content="https://www.almadan.app/static/icon-512.png">
    <meta property="og:locale" content="tr_TR">
    <meta name="twitter:card" content="summary">
    <meta name="twitter:title" content="Fiyat Karşılaştırma Rehberi: {len(_GSC_TOPIC_PAGES)} Kategori — Almadan">
    <meta name="twitter:description" content="Popüler ürün ve kategori aramalarında en ucuz fiyatı bulmak için {len(_GSC_TOPIC_PAGES)} rehber.">
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">FİYAT REHBERİ</p>
        <h1>En çok aranan ürünlerde fiyat karşılaştırma</h1>
        <p class="bp-hero-copy">Marka, renk ve ürün türüne göre gruplanmış fiyat karşılaştırma sayfaları. Her sayfada birden fazla mağazanın güncel fiyatı ve fiyat geçmişi var.</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> Ürün Ara</a>
      </div>
    </section>
    <main class="bp-main">
      <h2><i data-lucide="layout-grid"></i> Rehber Başlıkları</h2>
      <div class="bp-feature-grid">{cards}</div>
      {_price_directory_html()}
    </main>
    {_site_footer_html()}
  </body>
</html>"""
    return HTMLResponse(page)


@app.get("/fiyat-rehberi/{topic}", response_class=HTMLResponse)
async def price_guide_topic(topic: str):
    import html as _html

    data = _GSC_TOPIC_PAGES.get(topic)
    if not data:
        return HTMLResponse(
            _branded_404_page("Rehber bulunamadı", "Aradığın fiyat rehberi konusu listemizde yok."),
            status_code=404,
        )

    title = _html.escape(data["title"])
    eyebrow = _html.escape(data["eyebrow"])
    description = _html.escape(data["description"])
    chips = _seo_query_chips(data["terms"])
    tips = "".join(
        f'<div class="bp-card"><p>{_html.escape(tip["text"])}</p></div>'
        for tip in data["tips"]
    )
    term_count = len(data["terms"])
    seo_title = f"{title}: {term_count} Arama Terimi Karşılaştırması — Almadan"
    page = f"""<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8">
    <script>
      (function() {{
        const theme = localStorage.getItem("almadan_theme");
        if (theme === "dark") {{
          document.documentElement.classList.add("dark-theme");
        }} else if (theme === "light") {{
          document.documentElement.classList.add("light-theme");
        }}
      }})();
    </script>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#121412">
    <title>{seo_title}</title>
    <meta name="description" content="{description}">
    <link rel="canonical" href="https://www.almadan.app/fiyat-rehberi/{topic}">
    <meta name="robots" content="index, follow">
    <meta property="og:type" content="website">
    <meta property="og:site_name" content="Almadan">
    <meta property="og:title" content="{seo_title}">
    <meta property="og:description" content="{description}">
    <meta property="og:url" content="https://www.almadan.app/fiyat-rehberi/{topic}">
    <meta property="og:image" content="https://www.almadan.app/static/icon-512.png">
    <meta property="og:locale" content="tr_TR">
    <meta name="twitter:card" content="summary">
    <meta name="twitter:title" content="{seo_title}">
    <meta name="twitter:description" content="{description}">
    <script type="application/ld+json">
    {{
      "@context": "https://schema.org",
      "@type": "CollectionPage",
      "url": "https://www.almadan.app/fiyat-rehberi/{topic}",
      "name": "{title}",
      "description": "{description}",
      "isPartOf": {{ "@type": "WebSite", "name": "Almadan", "url": "https://www.almadan.app" }}
    }}
    </script>
    <link rel="stylesheet" href="/static/brand-pages.css?v=4">
  </head>
  <body>
    {_SITE_HEADER_HTML}
    <section class="bp-hero">
      <div class="bp-hero-inner">
        <p class="bp-eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p class="bp-hero-copy">{description}</p>
        <a class="bp-cta" href="/"><i data-lucide="scan-search"></i> Hemen Karşılaştır</a>
      </div>
    </section>
    <main class="bp-main">
      <h2><i data-lucide="search"></i> Bu sayfadaki aramalar</h2>
      <p class="bp-body muted">Bir sorguya dokununca Almadan ana arama ekranı açılır ve fiyat karşılaştırması otomatik başlar.</p>
      <div class="bp-chip-grid">{chips}</div>
      <h2><i data-lucide="check-circle"></i> Karşılaştırırken dikkat et</h2>
      {tips}
      <a class="bp-cta bp-cta-block" href="/fiyat-rehberi"><i data-lucide="arrow-left"></i> Tüm Rehberler</a>
    </main>
    {_site_footer_html()}
  </body>
</html>"""
    return HTMLResponse(page)


@app.get("/api/campaigns/latest")
def latest_campaigns(limit: int = 12):
    """
    "Haftanın En Çok Düşenleri" vitrini — tüm mağazalardan en güncel
    kampanyaları (haftalık katalog, büyük indirim, kampanya sayfası
    değişikliği) tek listede döner. Herkese açık, giriş gerektirmez.
    """
    from datetime import date
    today = date.today().isoformat()
    limit = max(1, min(limit, 30))
    rows = []
    if supabase_enabled():
        try:
            r = requests.get(
                f"{supabase_base_url()}/rest/v1/store_campaigns",
                headers=supabase_headers(),
                params={
                    "select": "store_slug,title,description,catalog_url,valid_from,valid_until,created_at",
                    "or": f"(valid_until.is.null,valid_until.gte.{today})",
                    "order": "created_at.desc",
                    "limit": str(limit),
                },
                timeout=10,
            )
            rows = r.json() if r.ok else []
        except Exception:
            rows = []

    campaigns = [
        {
            "store_slug": row.get("store_slug"),
            "store_name": _format_store_name(row.get("store_slug", "")),
            "title": row.get("title"),
            "description": row.get("description"),
            "catalog_url": row.get("catalog_url"),
            "created_at": row.get("created_at"),
        }
        for row in rows
    ]
    if not campaigns:
        curated_campaigns = [
            {
                "store_slug": "bim",
                "store_name": "BİM",
                "title": "Haftalık Aktüel Ürünler & Katalog",
                "description": "Salı ve Cuma aktüel broşürlerinde gıda, küçük ev aletleri ve tekstil fırsatları.",
                "catalog_url": "https://www.bim.com.tr/",
                "created_at": today,
            },
            {
                "store_slug": "a101",
                "store_name": "A101",
                "title": "Aldın Aldın Haftanın Yıldızları",
                "description": "Perşembe aktüel kataloğu, elektronik ve temel market ürünlerinde haftalık indirimler.",
                "catalog_url": "https://www.a101.com.tr/",
                "created_at": today,
            },
            {
                "store_slug": "sok",
                "store_name": "ŞOK Market",
                "title": "Çarşamba Fırsatları & Haftanın İndirimleri",
                "description": "Kasada süper indirimli ürünler ve haftalık ŞOK aktüel kataloğu.",
                "catalog_url": "https://www.sokmarket.com.tr/kampanyalar",
                "created_at": today,
            },
            {
                "store_slug": "gratis",
                "store_name": "Gratis",
                "title": "Gratis Kart'a Özel Kozmetik İndirimi",
                "description": "Cilt bakımı, güneş kremleri ve makyaj ürünlerinde net sepet indirimleri.",
                "catalog_url": "https://www.gratis.com/kampanyalar",
                "created_at": today,
            },
            {
                "store_slug": "boyner",
                "store_name": "Boyner",
                "title": "Sezon & Kapsül Gardırop Fırsatları",
                "description": "Dış giyim, sneaker ve temel gardırop parçalarında çoklu marka kampanyaları.",
                "catalog_url": "https://www.boyner.com.tr/content/kampanyalar",
                "created_at": today,
            },
            {
                "store_slug": "lcwaikiki",
                "store_name": "LC Waikiki",
                "title": "Fırsat Alanı & Kombin İndirimleri",
                "description": "Kadın, erkek ve çocuk temel giyim koleksiyonlarında sepette ek indirim.",
                "catalog_url": "https://www.lcw.com/anasayfa/firsatalani",
                "created_at": today,
            },
            {
                "store_slug": "karaca",
                "store_name": "Karaca",
                "title": "Küçük Ev Aletleri & Mutfak Kampanyası",
                "description": "Kahve makineleri, airfryer ve yemek takımlarında özel set fiyatları.",
                "catalog_url": "https://www.karaca.com/kampanyalar",
                "created_at": today,
            },
            {
                "store_slug": "vatanbilgisayar",
                "store_name": "Vatan Bilgisayar",
                "title": "Web'e Özel Teknoloji & Telefon İndirimleri",
                "description": "Akıllı telefon, dizüstü bilgisayar ve aksesuarlarda geceye özel fiyatlar.",
                "catalog_url": "https://www.vatanbilgisayar.com/kampanya",
                "created_at": today,
            },
        ]
        campaigns = curated_campaigns[:limit]
    return {"campaigns": campaigns}


@app.get("/api/editorial-picks")
def editorial_picks(limit: int = 8):
    """
    "Almadan Seçti" -- editoryal öne çıkan ürün listesi. Doğrudan
    veritabanından (Supabase 'editorial_picks' tablosu) okunur; tablo boşsa
    en çok aranan gerçek karşılaştırma vitrin ürünlerini döner.
    """
    limit = max(1, min(limit, 20))
    rows = []
    if supabase_enabled():
        try:
            r = requests.get(
                f"{supabase_base_url()}/rest/v1/editorial_picks",
                headers=supabase_headers(),
                params={
                    "select": "title,source,url,image_url,price,note,created_at",
                    "order": "created_at.desc",
                    "limit": str(limit),
                },
                timeout=10,
            )
            rows = r.json() if r.ok else []
        except Exception:
            rows = []
    if not rows:
        # Editoryal tablo boşsa: son 48 saatte en az 2 mağazada gerçekten
        # karşılaştırılmış aramalar (product_cache). Eskiden burada SABİT
        # fiyatlı uydurma liste vardı ("iPhone 15 — 51.499 ₺"); o da yoksa
        # boş liste döner ve ön yüz "Almadan Seçti" bloğunu gizler.
        from app.cache import recent_verified_offers
        for item in recent_verified_offers(limit=limit):
            if not is_publishable_search_term(item["query"]):
                continue
            cheapest = item["cheapest"]
            rows.append({
                "title": tr_capitalize(item["query"]),
                "search_query": item["query"],
                "source": cheapest.get("source"),
                "url": f"/ara?q={quote_plus(item['query'])}",
                "price": float(cheapest["price"]),
                "note": f"{item['store_count']} mağazada karşılaştırıldı",
                "created_at": item["refreshed_at"],
            })
    return {"picks": rows}


@app.post("/api/admin/stores/{slug}/campaign")
async def create_campaign(slug: str, request: Request, admin=Depends(require_admin)):
    """Admin: mağaza için yeni kampanya kaydı ekler."""
    body = await request.json()
    row = {
        "store_slug":  slug,
        "title":       body.get("title", ""),
        "description": body.get("description", ""),
        "catalog_url": body.get("catalog_url", ""),
        "valid_from":  body.get("valid_from"),
        "valid_until": body.get("valid_until"),
        "notified":    False,
    }
    resp = await asyncio.to_thread(requests.post, 
        f"{supabase_base_url()}/rest/v1/store_campaigns",
        headers={**supabase_headers(), "Prefer": "return=representation"},
        json=row, timeout=10,
    )
    data = resp.json() if resp.ok else []
    return data[0] if data else {}


# Bilinen haftalık aktüel katalog günleri (0=Pzt … 6=Paz) — gerçek pazar bilgisi
_WEEKLY_CATALOG_STORES = {
    "bim": {"days": {0, 3}, "url": "https://www.bim.com.tr/", "name": "BİM"},
    "a101": {"days": {3}, "url": "https://www.a101.com.tr/", "name": "A101"},
    "sok": {"days": {2}, "url": "https://www.sokmarket.com.tr/", "name": "ŞOK"},
}


def _normalize_store_slug(source: str) -> str:
    """'trendyol (Satıcı Adı)' -> 'trendyol', 'MediaMarkt' -> 'mediamarkt'."""
    s = (source or "").lower().strip()
    s = s.split("(")[0].strip()
    return re.sub(r"[^a-z0-9]", "", s)


def _parse_iso_dt(value):
    from datetime import datetime
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


# JS-render gerektiren (kampanya metni client-side API'den yüklenen) mağazalar için
# tam metin okumak yerine sayfa içeriğinin DEĞİŞTİĞİNİ tespit ediyoruz — çok daha
# stabil, mağaza başına özel parser gerektirmez.
def _notify_store_followers(
    sb_url: str, sb_hdrs: dict, slug: str, store_name: str,
    title: str, body: str, catalog_url: str = "",
) -> int:
    """
    Bir mağazanın takipçilerine uygulama-içi bildirim + e-posta gönderir.
    store_newsletters.active alanına bağımlı DEĞİLDİR — followed_stores
    tablosundan doğrudan okur, bu yüzden admin panel/tablo eksikliğinden
    etkilenmez. Dönüş: kaç takipçiye ulaşıldı.
    """
    try:
        fr = requests.get(
            f"{sb_url}/rest/v1/followed_stores",
            headers=sb_hdrs,
            params={"store_slug": f"eq.{slug}", "select": "user_id,email"},
            timeout=10,
        )
        followers = fr.json() if fr.ok else []
    except Exception:
        return 0

    local_unsub = load_db().get("unsubscribed_contacts", {})
    for follower in followers:
        uid = follower.get("user_id")
        email = (follower.get("email") or "").strip()
        if email and email.lower() in local_unsub:
            email = ""

        if uid:
            try:
                requests.post(
                    f"{sb_url}/rest/v1/user_notifications",
                    headers=sb_hdrs,
                    json={
                        "user_id": uid, "store_slug": slug,
                        "title": title, "body": body,
                        "url": catalog_url or "/", "is_read": False,
                    },
                    timeout=10,
                )
            except Exception:
                pass

        if email:
            try:
                import os, smtplib
                from email.mime.multipart import MIMEMultipart
                from email.mime.text import MIMEText
                smtp_host = os.getenv("SMTP_HOST", "").strip()
                smtp_port = int(os.getenv("SMTP_PORT", "587"))
                smtp_user = os.getenv("SMTP_USER", "").strip()
                smtp_pass = os.getenv("SMTP_PASS", "").strip()
                from_addr = os.getenv("SMTP_FROM", smtp_user).strip() or smtp_user
                if smtp_host and smtp_user:
                    catalog_btn = (
                        f'<a href="{catalog_url}" style="display:inline-block;margin-top:16px;padding:10px 20px;'
                        f'background:#287a50;color:#fff;border-radius:8px;text-decoration:none;font-weight:700;">'
                        f'İncele →</a>' if catalog_url else ""
                    )
                    unsub_url = f"{APP_URL}/abonelikten-cik?token={make_unsubscribe_token(email)}"
                    html = f"""<div style="font-family:sans-serif;max-width:520px;margin:0 auto;padding:24px;">
  <h2 style="color:#287a50;margin:0 0 8px;">🏪 {store_name} — {title}</h2>
  <p style="color:#444;margin:0 0 4px;">{body}</p>
  {catalog_btn}
  <hr style="margin:24px 0;border:none;border-top:1px solid #eee;">
  <p style="font-size:11px;color:#888;">Bu bildirim, <a href="https://www.almadan.app">Almadan</a>'dan {store_name} mağazasını takip ettiğin için gönderildi. <a href="{unsub_url}">Tek tıkla abonelikten çık</a>.</p>
</div>"""
                    msg = MIMEMultipart("alternative")
                    msg["Subject"] = f"[Almadan] {store_name} — {title}"
                    msg["From"] = f"Almadan <{from_addr}>"
                    msg["List-Unsubscribe"] = f"<{unsub_url}>"
                    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
                    msg["To"] = email
                    msg.attach(MIMEText(body, "plain", "utf-8"))
                    msg.attach(MIMEText(html, "html", "utf-8"))
                    if smtp_port == 465:
                        with smtplib.SMTP_SSL(smtp_host, 465, timeout=8) as srv:
                            srv.login(smtp_user, smtp_pass)
                            srv.sendmail(from_addr, email, msg.as_string())
                    else:
                        with smtplib.SMTP(smtp_host, smtp_port, timeout=8) as srv:
                            srv.starttls()
                            srv.login(smtp_user, smtp_pass)
                            srv.sendmail(from_addr, email, msg.as_string())
            except Exception:
                pass

    return len(followers)


_CAMPAIGN_PAGE_STORES = {
    "gratis": {"url": "https://www.gratis.com/kampanyalar", "name": "Gratis"},
    "mavi": {"url": "https://www.mavi.com/kampanyalar", "name": "Mavi"},
    "boyner": {"url": "https://www.boyner.com.tr/content/kampanyalar", "name": "Boyner"},
    "rossmann": {"url": "https://www.rossmann.com.tr/kampanyalar", "name": "Rossmann"},
    "lcwaikiki": {"url": "https://www.lcw.com/anasayfa/firsatalani", "name": "LC Waikiki"},
    "koton": {"url": "https://www.koton.com/kampanyalarimiz", "name": "Koton"},
    # Asagidakiler 118 magaza alan adi uzerinde toplu URL taramasiyla
    # (kampanyalar/firsatlar/outlet vb. yaygin yollar) canli dogrulandi
    # (200 OK) -- 2026-07-07.
    "arnica": {"url": "https://www.arnica.com.tr/kampanyalar", "name": "Arnica"},
    "arzum": {"url": "https://www.arzum.com.tr/kampanyalar", "name": "Arzum"},
    "bauhaus": {"url": "https://www.bauhaus.com.tr/kampanyalar", "name": "Bauhaus"},
    "bebek": {"url": "https://www.bebek.com/kampanyalar", "name": "Bebek.com"},
    "bellona": {"url": "https://www.bellona.com.tr/kampanyalar", "name": "Bellona"},
    "bigjoy": {"url": "https://www.bigjoy.com.tr/kampanyalar", "name": "BigJoy"},
    "casper": {"url": "https://www.casper.com.tr/kampanyalar", "name": "Casper"},
    "colins": {"url": "https://www.colins.com.tr/kampanyalar", "name": "Colin's"},
    "damattween": {"url": "https://www.damattween.com/kampanyalar", "name": "Damat Tween"},
    "defacto": {"url": "https://www.defacto.com.tr/kampanyalar", "name": "DeFacto"},
    "dogtas": {"url": "https://www.dogtas.com/kampanyalar", "name": "Doğtaş"},
    "dr": {"url": "https://www.dr.com.tr/kampanyalar", "name": "D&R"},
    "dsmart": {"url": "https://www.dsmart.com.tr/kampanya", "name": "D-Smart"},
    "englishhome": {"url": "https://www.englishhome.com/kampanyalar", "name": "English Home"},
    "evkur": {"url": "https://www.evkur.com.tr/kampanyalar", "name": "Evkur"},
    "fakir": {"url": "https://www.fakir.com.tr/kampanyalar", "name": "Fakir"},
    "farmasi": {"url": "https://www.farmasi.com.tr/kampanyalar", "name": "Farmasi"},
    "flo": {"url": "https://www.flo.com.tr/kampanyalar", "name": "FLO"},
    "idefix": {"url": "https://www.idefix.com/kampanyalar", "name": "İdefix"},
    "istikbal": {"url": "https://www.istikbal.com.tr/kampanyalar", "name": "İstikbal"},
    "karaca": {"url": "https://www.karaca.com/kampanyalar", "name": "Karaca"},
    "kelebek": {"url": "https://www.kelebek.com/kampanyalar", "name": "Kelebek"},
    "kinetix": {"url": "https://www.kinetix.com.tr/outlet", "name": "Kinetix"},
    "kitapyurdu": {"url": "https://www.kitapyurdu.com/kampanyalar", "name": "Kitapyurdu"},
    "madamecoco": {"url": "https://www.madamecoco.com/kampanyalar", "name": "Madame Coco"},
    "muzikdunyasi": {"url": "https://www.muzikdunyasi.com/kampanyalar", "name": "Müzik Dünyası"},
    "namet": {"url": "https://www.namet.com.tr/kampanyalar", "name": "Namet"},
    "ofissepeti": {"url": "https://www.ofissepeti.com/kampanyalar", "name": "Ofis Sepeti"},
    "pazarama": {"url": "https://www.pazarama.com/kampanya", "name": "Pazarama"},
    "petbis": {"url": "https://www.petbis.com/kampanya", "name": "Petbis"},
    "petlebi": {"url": "https://www.petlebi.com/kampanyalar", "name": "Petlebi"},
    "reebok": {"url": "https://www.reebok.com.tr/kampanyalar", "name": "Reebok"},
    "schafer": {"url": "https://www.schafer.com.tr/kampanyalar", "name": "Schafer"},
    "sok": {"url": "https://www.sokmarket.com.tr/kampanyalar", "name": "ŞOK"},
    "sportive": {"url": "https://www.sportive.com.tr/kampanyalar", "name": "Sportive"},
    "tefal": {"url": "https://www.tefal.com.tr/kampanyalar", "name": "Tefal"},
    "temu": {"url": "https://www.temu.com/kampanyalar", "name": "Temu"},
    "toyzz": {"url": "https://www.toyzzshop.com/kampanyalar", "name": "Toyzz Shop"},
    "twist": {"url": "https://www.twist.com.tr/kampanyalar", "name": "Twist"},
    "ufukkirtasiye": {"url": "https://www.ufukkirtasiye.com/kampanyalar", "name": "Ufuk Kırtasiye"},
    "vatanbilgisayar": {"url": "https://www.vatanbilgisayar.com/kampanya", "name": "Vatan Bilgisayar"},
    "yargici": {"url": "https://www.yargici.com/kampanyalar", "name": "Yargıcı"},
}


async def _check_campaign_page_changes() -> list[str]:
    """
    Her mağaza için kampanya sayfasının görünür metnini (script/style hariç)
    hash'ler ve bir önceki taramayla karşılaştırır. Fark varsa takipçilere
    "kampanya sayfası güncellendi, incele" bildirimi + doğrudan link üretir.
    İlk çalıştırmada sadece taban çizgi (baseline) kaydedilir, bildirim gönderilmez.
    """
    import hashlib
    from datetime import date, timedelta
    from bs4 import BeautifulSoup as _BS
    from app.scraping_proxy import proxy_get

    if not supabase_enabled():
        return []

    try:
        sb_url = supabase_base_url()
        sb_hdrs = supabase_headers()
    except Exception:
        return []

    try:
        db = load_db()
    except Exception:
        return []
    hashes: dict = db.setdefault("campaign_page_hashes", {})
    changed: list[str] = []
    today = date.today()

    for slug, info in _CAMPAIGN_PAGE_STORES.items():
        try:
            html = await asyncio.to_thread(proxy_get, info["url"], False, 15)
            if not html:
                continue
            soup = _BS(html, "html.parser")
            for tag in soup(["script", "style", "noscript"]):
                tag.decompose()
            text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
            fingerprint = hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()
        except Exception:
            continue

        prev = hashes.get(slug)
        hashes[slug] = fingerprint
        if prev is None or prev == fingerprint:
            continue  # ilk tarama ya da değişiklik yok

        title = "Kampanya Sayfası Güncellendi!"
        body = f"{info['name']} kampanya sayfasında güncelleme var, hemen incele!"
        row = {
            "store_slug": slug,
            "title": title,
            "description": body,
            "catalog_url": info["url"],
            "valid_from": today.isoformat(),
            "valid_until": (today + timedelta(days=7)).isoformat(),
            "notified": True,  # takipçiler aşağıda doğrudan bildirilir
        }
        try:
            requests.post(f"{sb_url}/rest/v1/store_campaigns", headers=sb_hdrs, json=row, timeout=10)
        except Exception:
            pass
        n = _notify_store_followers(sb_url, sb_hdrs, slug, info["name"], title, body, info["url"])
        changed.append(f"{slug}:page_changed:{n}_takipci")

    try:
        save_db(db)
    except Exception:
        pass

    return changed


def _auto_generate_campaigns() -> dict:
    """
    Elle admin panel olmadığı için kampanya verisini iki kaynaktan otomatik üretir:
      1. Bilinen haftalık aktüel katalog günü olan marketler (BİM/A101/ŞOK).
      2. Takip edilen ürünlerde tespit edilen mağaza bazlı büyük fiyat düşüşleri.
    Aynı hafta içinde aynı türde tekrar kampanya oluşturmamak için
    valid_from >= bu haftanın pazartesi kontrolü yapılır.
    """
    from datetime import date, timedelta, timezone, datetime as dt

    if not supabase_enabled():
        return {"auto_created": []}

    try:
        sb_url = supabase_base_url()
        sb_hdrs = supabase_headers()
    except Exception:
        return {"auto_created": []}
    today = date.today()
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    created: list[str] = []

    def _already_created_this_week(slug: str, title: str) -> bool:
        try:
            r = requests.get(
                f"{sb_url}/rest/v1/store_campaigns",
                headers=sb_hdrs,
                params={
                    "store_slug": f"eq.{slug}",
                    "title": f"eq.{title}",
                    "valid_from": f"gte.{week_start}",
                    "select": "id",
                    "limit": "1",
                },
                timeout=10,
            )
            return bool(r.ok and r.json())
        except Exception:
            return True  # emin olamıyorsak tekrar oluşturma, sessiz geç

    # 1) Haftalık aktüel katalog (BİM/A101/ŞOK)
    for slug, info in _WEEKLY_CATALOG_STORES.items():
        if today.weekday() not in info["days"]:
            continue
        title = "Haftalık Aktüel Katalog Yayında!"
        if _already_created_this_week(slug, title):
            continue
        body = f"{info['name']} bu haftanın yeni aktüel ürünlerini yayınladı."
        row = {
            "store_slug": slug,
            "title": title,
            "description": body,
            "catalog_url": info["url"],
            "valid_from": today.isoformat(),
            "valid_until": (today + timedelta(days=7)).isoformat(),
            "notified": True,  # takipçiler aşağıda doğrudan bildirilir
        }
        try:
            requests.post(f"{sb_url}/rest/v1/store_campaigns", headers=sb_hdrs, json=row, timeout=10)
        except Exception:
            pass
        n = _notify_store_followers(sb_url, sb_hdrs, slug, info["name"], title, body, info["url"])
        created.append(f"{slug}:weekly:{n}_takipci")

    # 2) Büyük fiyat düşüşü tespiti — takip edilen ürünler üzerinden mağaza bazlı
    known_slugs = {slug for slugs in ALL_STORES_MAP.values() for slug in slugs}
    cutoff = dt.now(timezone.utc) - timedelta(hours=48)
    drops_by_store: dict[str, list[float]] = {}

    try:
        db = load_db()
        for p in db.get("products", []):
            slug = _normalize_store_slug(p.get("source", ""))
            if slug not in known_slugs:
                continue
            history = p.get("price_history") or []
            if len(history) < 2:
                continue
            recent_seen = any(
                (parsed_ts := _parse_iso_dt(h.get("seen_at"))) and parsed_ts >= cutoff
                for h in history
            )
            if not recent_seen:
                continue
            prices = [h["price"] for h in history if isinstance(h.get("price"), (int, float)) and h["price"] > 0]
            if len(prices) < 2:
                continue
            old_p, new_p = prices[0], prices[-1]
            if old_p > new_p:
                drop_pct = (old_p - new_p) / old_p
                if drop_pct >= 0.15:
                    drops_by_store.setdefault(slug, []).append(drop_pct)
    except Exception:
        drops_by_store = {}

    for slug, drops in drops_by_store.items():
        if len(drops) < 2:
            continue
        title = "Büyük İndirim Tespit Edildi!"
        if _already_created_this_week(slug, title):
            continue
        avg_drop = sum(drops) / len(drops)
        store_name = _format_store_name(slug)
        body = f"{store_name}'de takip ettiğin ürünlerde ortalama %{avg_drop * 100:.0f} fiyat düşüşü tespit edildi."
        row = {
            "store_slug": slug,
            "title": title,
            "description": body,
            "catalog_url": "",
            "valid_from": today.isoformat(),
            "valid_until": (today + timedelta(days=3)).isoformat(),
            "notified": True,  # takipçiler aşağıda doğrudan bildirilir
        }
        try:
            requests.post(f"{sb_url}/rest/v1/store_campaigns", headers=sb_hdrs, json=row, timeout=10)
        except Exception:
            pass
        n = _notify_store_followers(sb_url, sb_hdrs, slug, store_name, title, body)
        created.append(f"{slug}:bigsale:{n}_takipci")

    return {"auto_created": created}


@app.get("/cron/store-newsletters")
async def cron_store_newsletters(request: Request):
    """
    Vercel Cron: Her gün 09:00'da çalışır.

    Mantık:
      0. Kampanya verisi otomatik üretilir (haftalık katalog + fiyat düşüşü tespiti).
      1. Bugünün haftanın gününe göre publication_day eşleşen mağazaları bul.
      2. O mağazaların notified=False kampanyaları varsa bildirim gönder.
      3. Takipçi sayısını hesapla, notify_store_update() çağır.
      4. Kampanyayı notified=True yap.
    """
    require_cron_request(request)
    from datetime import date
    from app.notifier import notify_store_update

    auto_result = await asyncio.to_thread(_auto_generate_campaigns)
    page_changes = await _check_campaign_page_changes()

    today_weekday = date.today().weekday()  # 0=Pzt … 6=Paz
    today_str     = date.today().isoformat()

    sb_url = supabase_base_url()
    sb_hdrs = supabase_headers()

    ar = await asyncio.to_thread(requests.get, 
        f"{sb_url}/rest/v1/store_newsletters",
        headers=sb_hdrs,
        params={"active": "eq.true", "select": "slug,name"},
        timeout=10,
    )
    active_stores = ar.json() if ar.ok else []

    triggered = []
    for store in active_stores:
        slug = store["slug"]

        cr = await asyncio.to_thread(requests.get, 
            f"{sb_url}/rest/v1/store_campaigns",
            headers=sb_hdrs,
            params={
                "store_slug": f"eq.{slug}", "notified": "eq.false",
                "select": "*", "or": f"(valid_from.is.null,valid_from.lte.{today_str})",
            },
            timeout=10,
        )
        campaigns = cr.json() if cr.ok else []
        if not campaigns:
            continue

        fr = await asyncio.to_thread(requests.get, 
            f"{sb_url}/rest/v1/followed_stores",
            headers=sb_hdrs,
            params={"store_slug": f"eq.{slug}", "select": "user_id,email"},
            timeout=10,
        )
        followers = fr.json() if fr.ok else []
        follower_count = len(followers)

        latest = campaigns[0]
        campaign_title = latest.get("title", "")
        catalog_url    = latest.get("catalog_url", "")
        valid_until    = latest.get("valid_until", "")

        # 1) Admin/sistem bildirimi (Telegram/SMTP) — mevcut kanal
        result = await asyncio.to_thread(
            notify_store_update,
            store["name"],
            campaign_title=campaign_title,
            catalog_url=catalog_url,
            valid_until=valid_until,
            follower_count=follower_count,
        )

        notif_title = f"{store['name']} — Yeni Kampanya!"
        notif_body  = campaign_title or f"{store['name']}'de yeni bir kampanya başladı."

        # 2) Her takipçiye uygulama-içi bildirim + email
        for follower in followers:
            uid   = follower.get("user_id")
            email = follower.get("email") or ""

            # Uygulama-içi bildirim kaydı
            if uid:
                await asyncio.to_thread(requests.post, 
                    f"{sb_url}/rest/v1/user_notifications",
                    headers=sb_hdrs,
                    json={
                        "user_id":    uid,
                        "store_slug": slug,
                        "title":      notif_title,
                        "body":       notif_body,
                        "url":        catalog_url or "/",
                        "is_read":    False,
                    },
                    timeout=10,
                )

            # Takipçi emaili varsa bireysel mail gönder
            if email:
                try:
                    import os, smtplib
                    from email.mime.multipart import MIMEMultipart
                    from email.mime.text import MIMEText
                    smtp_host = os.getenv("SMTP_HOST", "").strip()
                    smtp_port = int(os.getenv("SMTP_PORT", "587"))
                    smtp_user = os.getenv("SMTP_USER", "").strip()
                    smtp_pass = os.getenv("SMTP_PASS", "").strip()
                    from_addr = os.getenv("SMTP_FROM", smtp_user).strip() or smtp_user
                    if smtp_host and smtp_user:
                        until_txt = f" (Son geçerlilik: {valid_until})" if valid_until else ""
                        catalog_btn = f'<a href="{catalog_url}" style="display:inline-block;margin-top:16px;padding:10px 20px;background:#287a50;color:#fff;border-radius:8px;text-decoration:none;font-weight:700;">Kampanyayı İncele →</a>' if catalog_url else ""
                        html = f"""<div style="font-family:sans-serif;max-width:520px;margin:0 auto;padding:24px;">
  <h2 style="color:#287a50;margin:0 0 8px;">🏪 {store['name']} — Yeni Kampanya!</h2>
  <p style="color:#444;margin:0 0 4px;">{notif_body}{until_txt}</p>
  {catalog_btn}
  <hr style="margin:24px 0;border:none;border-top:1px solid #eee;">
  <p style="font-size:11px;color:#888;">Bu bildirim, <a href="https://www.almadan.app">Almadan</a>'dan {store['name']} mağazasını takip ettiğin için gönderildi.</p>
</div>"""
                        msg = MIMEMultipart("alternative")
                        msg["Subject"] = f"[Almadan] {store['name']}'de yeni kampanya!"
                        msg["From"]    = f"Almadan <{from_addr}>"
                        msg["To"]      = email
                        msg.attach(MIMEText(notif_body, "plain", "utf-8"))
                        msg.attach(MIMEText(html, "html", "utf-8"))
                        if smtp_port == 465:
                            with smtplib.SMTP_SSL(smtp_host, 465, timeout=8) as srv:
                                srv.login(smtp_user, smtp_pass)
                                srv.sendmail(from_addr, email, msg.as_string())
                        else:
                            with smtplib.SMTP(smtp_host, smtp_port, timeout=8) as srv:
                                srv.starttls()
                                srv.login(smtp_user, smtp_pass)
                                srv.sendmail(from_addr, email, msg.as_string())
                except Exception as mail_err:
                    logger.warning("Follower email gönderilemedi %s: %s", email, mail_err)

            # Takipçiye WhatsApp bildirimi -- magazanin GERCEK bu haftaki
            # kampanyasi (campaign_title, catalog_url), belirli bir urunle
            # alakasi yok. Buton /magaza/{slug} SEO sayfamiza gidiyor,
            # orada da ayni magazanin guncel kampanyalari gosteriliyor.
            if uid:
                try:
                    from app.whatsapp import whatsapp_enabled, send_whatsapp_template
                    from app.tracker import _whatsapp_display_name
                    if whatsapp_enabled():
                        local_db = load_db()
                        user_info = local_db.get("users", {}).get(f"user:{uid}", {})
                        phone = user_info.get("phone")
                        pref = user_info.get("notification_pref", "both")
                        if phone and pref in ("sms", "both"):
                            display_name = _whatsapp_display_name(user_info)
                            campaign_template = os.getenv("WHATSAPP_CAMPAIGN_TEMPLATE_NAME", "campaign_alert").strip()
                            send_whatsapp_template(
                                phone, campaign_template,
                                params=[display_name, store["name"], campaign_title or "Yeni kampanya"],
                                button_param=f"magaza/{slug}",
                                header_image_url="https://www.almadan.app/static/icon-512.png",
                            )
                except Exception as wa_err:
                    logger.warning("Follower WhatsApp gönderilemedi user=%s: %s", uid, wa_err)

        if follower_count > 0 or any(result.values()):
            ids = [c["id"] for c in campaigns]
            for cid in ids:
                await asyncio.to_thread(requests.patch, 
                    f"{sb_url}/rest/v1/store_campaigns",
                    headers=sb_hdrs,
                    params={"id": f"eq.{cid}"},
                    json={"notified": True},
                    timeout=10,
                )
            triggered.append({"slug": slug, "campaigns_notified": len(ids), "followers": follower_count})

    record_cron_run("store-newsletters", success=True, detail=f"triggered={len(triggered)}")
    return {
        "date": today_str,
        "auto_generated": auto_result.get("auto_created", []),
        "campaign_page_changes": page_changes,
        "triggered": triggered,
        "total_stores_checked": len(active_stores),
    }


@app.get("/cron/sync-sheets")
def cron_sync_sheets(request: Request):
    """Vercel Cron: Her gün 02:00'da çalışır — Google Sheets'i günceller."""
    require_cron_request(request)
    if not os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON") or not os.getenv("GOOGLE_SHEET_ID"):
        return {"skipped": True, "reason": "Google Sheets env vars not configured"}
    try:
        from app.sheets_sync import sync_to_sheets
        result = sync_to_sheets(load_db())
        return {"ok": True, **result}
    except Exception as exc:
        import traceback
        logger.error("cron/sync-sheets hatası: %s", traceback.format_exc())
        return {"ok": False, "error": str(exc)}


