"""
Sprint 1 — Güvenlik katmanı:
  - Security Headers (CSP, HSTS, X-Frame-Options, vb.)
  - CSRF token üretimi / doğrulaması
  - XSS: input sanitizasyonu
  - RBAC yardımcıları (require_role, require_premium)
  - Audit log yazma
"""
from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
import re
import secrets
import time
from functools import wraps
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.storage import supabase_base_url, supabase_headers, supabase_enabled

logger = logging.getLogger(__name__)

# ── Ortam değişkenleri ──────────────────────────────────────
_CSRF_SECRET = (
    os.getenv("CSRF_SECRET", "").strip()
    or os.getenv("CRON_SECRET", "").strip()
    or secrets.token_hex(32)
)
_ENV = os.getenv("VERCEL_ENV", "development")
# Uretim ortami: Render (RENDER env'ini Render kendisi set eder) veya Vercel production.
# Eskiden yalnizca VERCEL_ENV bakiliyordu; Render'a gecince HSTS ve Secure cookie
# sessizce kapanmisti.
IS_PRODUCTION = bool(os.getenv("RENDER")) or _ENV == "production"
_IS_PROD = IS_PRODUCTION

# ── Security Headers ────────────────────────────────────────

# Content-Security-Policy
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com "
    "https://pagead2.googlesyndication.com https://*.googlesyndication.com "
    "https://*.googleadservices.com https://*.doubleclick.net https://*.google.com "
    "https://*.adtrafficquality.google; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net "
    "https://*.googlesyndication.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: https:; "
    "frame-src https://*.googlesyndication.com https://*.doubleclick.net https://*.google.com "
    "https://*.adtrafficquality.google; "
    "connect-src 'self' https://*.supabase.co https://api.replicate.com https://app.scrapingbee.com "
    "https://*.googlesyndication.com https://*.doubleclick.net https://*.google.com "
    "https://*.adtrafficquality.google; "
    "frame-ancestors 'none';"
)

SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy":           _CSP,
    "X-Content-Type-Options":            "nosniff",
    "X-Frame-Options":                   "DENY",
    "X-XSS-Protection":                  "1; mode=block",
    "Referrer-Policy":                   "strict-origin-when-cross-origin",
    "Permissions-Policy":                "camera=(self), microphone=(), geolocation=(self)",
    "Strict-Transport-Security":         "max-age=31536000; includeSubDomains" if _IS_PROD else "",
    "Cross-Origin-Opener-Policy":        "same-origin",
    "Cross-Origin-Resource-Policy":      "same-origin",
}


def apply_security_headers(response) -> None:
    """FastAPI Response nesnesine güvenlik başlıklarını ekle."""
    for key, value in SECURITY_HEADERS.items():
        if value:
            response.headers[key] = value


# ── Embed CSP (yalnızca /embed/* rotası) ────────────────────
# Karşılaştırma widget'ının başka sitelere iframe içinde gömülebilmesi için
# frame-ancestors'ı gevşetiyoruz. Bu SADECE /embed/* rotasına uygulanır --
# genel SECURITY_HEADERS'taki frame-ancestors 'none' değişmez.
_EMBED_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: https:; "
    "connect-src 'self'; "
    "frame-ancestors *;"
)


def apply_embed_security_headers(response) -> None:
    """/embed/* rotası için gevşetilmiş CSP -- diğer sitelerde iframe ile gömülebilsin."""
    for key, value in SECURITY_HEADERS.items():
        if value and key not in ("X-Frame-Options", "Content-Security-Policy"):
            response.headers[key] = value
    response.headers["Content-Security-Policy"] = _EMBED_CSP
    # X-Frame-Options kasıtlı olarak set edilmiyor -- frame-ancestors CSP ile kontrol ediliyor.


# ── CSRF Koruması ────────────────────────────────────────────

def generate_csrf_token(session_id: str) -> str:
    """
    HMAC-SHA256 tabanlı durumsuz (stateless) CSRF token.
    Format: {timestamp}.{hmac}
    """
    ts = str(int(time.time()))
    payload = f"{session_id}:{ts}"
    sig = hmac.new(_CSRF_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{ts}.{sig}"


def verify_csrf_token(token: str, session_id: str, max_age_seconds: int = 7200) -> bool:
    """Token'ı doğrula; geçerliyse True döner."""
    if not token or "." not in token:
        return False
    try:
        ts_str, sig = token.split(".", 1)
        ts = int(ts_str)
    except ValueError:
        return False

    if time.time() - ts > max_age_seconds:
        return False

    payload = f"{session_id}:{ts_str}"
    expected = hmac.new(_CSRF_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


CSRF_EXEMPT_PATHS = {
    "/auth/",
    "/api/auth/",
    "/api/barcode/",
    "/api/search",
    "/api/warm-slow-stores",  # salt-okunur cache ısıtma; IP rate-limit ile korunur
    "/api/cart/optimize",  # stateless sepet fiyat optimizasyonu; kullanıcı verisi değiştirmez
    "/api/vton/",
    "/cron/",
    "/parse-url",
    "/api/client-error",  # sendBeacon header taşıyamaz; endpoint salt-log, durum değiştirmez
    "/api/track-share",  # sendBeacon header taşıyamaz; endpoint salt-log, durum değiştirmez
    "/api/find-alternatives",  # salt-okunur arama (DB'ye yazmaz); tarayıcı uzantısı 3. taraf sayfadan çağırır, csrf_token cookie'sine erişimi yok
    "/api/admin/products/",  # çerez değil, ayrı bir paylaşımlı sır (X-Admin-Secret) ile korunuyor -- diğer /api/admin/* endpoint'leri session-çerez tabanlı olduğu için buraya DAHIL EDİLMEDİ, sadece bu yol muaf
    "/api/v1/sync",  # Mobil B2B/B2C Cloud Sync: Cookie değil, Authorization: Bearer <JWT> ile korunuyor
    "/api/v1/finance",  # Vision AI Fiş Okuma ve Bütçe API: Multipart & Bearer <JWT> ile çalışır
    "/api/v1/alerts",  # Otonom Fiyat İzleme (Price Tracker) API: Bearer <JWT> ile korunuyor
    "/api/v1/wardrobe",  # Konum Tabanlı Kirli Sepeti & Yıkama Asistanı API: Bearer <JWT> ile korunuyor
}
CSRF_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _csrf_exempt(path: str) -> bool:
    return any(path.startswith(p) for p in CSRF_EXEMPT_PATHS)


async def csrf_middleware(request: Request, call_next):
    """
    Durum değiştiren isteklerde (POST/PUT/PATCH/DELETE) CSRF token doğrula.
    Muaf yollar: auth, barcode, search (GET-benzeri semantik POST'lar).
    """
    if request.method in CSRF_MUTATING_METHODS and not _csrf_exempt(request.url.path):
        # Cookie'yi tek başına kabul etmek CSRF korumasını etkisizleştirir;
        # tarayıcı cookie'yi saldırgan isteğine de otomatik ekler. İstemci aynı
        # değeri açıkça header olarak göndermek zorunda (double-submit).
        token = request.headers.get("x-csrf-token")
        # Token, sayfa ilk yuklenirken (X-Device-ID basligi olmayan HTML
        # istegi) cerezdeki cihaz kimligine baglanip uretiliyor; JS ise
        # POST'larda localStorage'daki kimligi X-Device-ID ile gonderiyor ve
        # ensure_device_id basligi cereze tercih ediyor. Yeni ziyaretcide bu
        # ikisi farkli oldugu icin ilk POST (oneriler, takip...) hep 403
        # aliyordu. Iki aday kimlikten biriyle uyusan token gecerlidir --
        # koruma, saldirganin okuyamadigi token'in basliga yazilmasina dayanir.
        candidates = []
        for cand in (
            getattr(request.state, "device_id", None),
            request.cookies.get("almadan_device_id"),
        ):
            if cand and cand not in candidates:
                candidates.append(cand)
        if not candidates:
            candidates.append("anonymous")  # uretimdeki fallback ile ayni
        if not any(verify_csrf_token(token or "", c) for c in candidates):
            response = JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "CSRF token geçersiz veya eksik."},
            )
            # Bayat/uyumsuz csrf_token çerezini temizle -- aksi halde cookie
            # varlığı yeni token üretimini engelleyip kullanıcıyı kalıcı 403'e
            # kilitliyor (elle çerez temizlemeden veya gizli pencereden başka çıkış yolu yoktu).
            response.delete_cookie("csrf_token", path="/")
            return response
    return await call_next(request)


# ── XSS: Input Sanitizasyon ─────────────────────────────────

_SCRIPT_RE = re.compile(r"<\s*script[^>]*>.*?<\s*/\s*script\s*>", re.IGNORECASE | re.DOTALL)
_TAG_RE    = re.compile(r"<[^>]+>")
_EVENT_RE  = re.compile(r"\bon\w+\s*=", re.IGNORECASE)


def sanitize(value: str, max_length: int = 500) -> str:
    """Kullanıcı girdisinden HTML/script etiketlerini temizle."""
    if not isinstance(value, str):
        return value
    value = value[:max_length]
    value = _SCRIPT_RE.sub("", value)
    value = _EVENT_RE.sub("", value)
    value = _TAG_RE.sub("", value)
    return html.escape(value, quote=True).strip()


def sanitize_dict(data: dict[str, Any], max_length: int = 500) -> dict[str, Any]:
    """Dict içindeki string değerleri sanitize et (tek seviye)."""
    return {
        k: sanitize(v, max_length) if isinstance(v, str) else v
        for k, v in data.items()
    }


# ── RBAC ────────────────────────────────────────────────────

async def _get_user_role(request: Request) -> str:
    """profiles tablosundan kullanıcı rolünü çek. Oturum yoksa 'anonymous'."""
    import requests as _req
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        return "anonymous"
    if not supabase_enabled():
        return "free"
    try:
        url = f"{supabase_base_url()}/rest/v1/profiles?id=eq.{user_id}&select=role"
        resp = _req.get(url, headers=supabase_headers(), timeout=3)
        if resp.ok:
            rows = resp.json()
            if rows:
                return rows[0].get("role", "free")
    except Exception:
        pass
    return "free"


class RequireRole:
    """
    FastAPI Depends() ile kullanılacak RBAC guard.

    Örnek:
        @app.get("/api/premium")
        async def endpoint(user=Depends(RequireRole("premium"))):
            ...
    """
    _ROLE_RANK = {"anonymous": 0, "free": 1, "premium": 2, "admin": 3}

    def __init__(self, minimum_role: str):
        self.minimum_rank = self._ROLE_RANK.get(minimum_role, 1)

    async def __call__(self, request: Request) -> dict:
        role = await _get_user_role(request)
        if self._ROLE_RANK.get(role, 0) < self.minimum_rank:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": "Bu özellik için yetkiniz yok.",
                    "required_role": list(self._ROLE_RANK.keys())[self.minimum_rank],
                    "current_role": role,
                },
            )
        user_id = getattr(request.state, "user_id", None)
        # Eski ve yeni endpoint'ler farklı anahtarlar bekliyordu. Tek dependency
        # tüm çağrılara aynı kimliği sağlayarak None/KeyError kaynaklı veri
        # karışmasını ve oturum açmış kullanıcının 401 almasını önler.
        return {
            "id": user_id,
            "sub": user_id,
            "user_id": user_id,
            "email": getattr(request.state, "user_email", None),
            "role": role,
        }


# Kısayollar
require_login   = RequireRole("free")
require_premium = RequireRole("premium")
require_admin   = RequireRole("admin")


# ── Supabase JWT / GoTrue Kimlik Doğrulama (require_auth_user) ─

# Gomulu varsayilan anahtar KALDIRILDI: depo herkese acik oldugu icin o anahtarla
# herkes gecerli JWT uretebilirdi. Ortam degiskeni yoksa surec basina rastgele bir
# anahtar uretilir -- sahte token imzalanamaz; yerelde uretilen token'lar yeniden
# baslatmaya kadar gecerlidir. Uretimde SUPABASE_JWT_SECRET mutlaka tanimlanmalidir.
SUPABASE_JWT_SECRET = (
    os.getenv("SUPABASE_JWT_SECRET", "").strip()
    or os.getenv("JWT_SECRET", "").strip()
)
if not SUPABASE_JWT_SECRET:
    SUPABASE_JWT_SECRET = secrets.token_urlsafe(48)
    logger.warning(
        "SUPABASE_JWT_SECRET tanimli degil -- gecici rastgele anahtar kullaniliyor; "
        "Supabase oturum token'lari yerel olarak dogrulanamayacak."
    )


def create_access_jwt(
    user_id: str,
    email: str = "user@negiysem.app",
    expires_in: int = 3600,
) -> str:
    """Supabase GoTrue uyumlu HS256 JWT üretir."""
    import jwt as _pyjwt

    secret = SUPABASE_JWT_SECRET or _CSRF_SECRET
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "user_id": str(user_id),
        "email": email,
        "role": "authenticated",
        "aud": "authenticated",
        "iat": now,
        "exp": now + expires_in,
    }
    return _pyjwt.encode(payload, secret, algorithm="HS256")


async def require_auth_user(request: Request) -> dict[str, Any]:
    """
    Supabase JWT / GoTrue Bearer Token doğrulaması yapan FastAPI Dependency.
    Her kullanıcının yalnızca kendi `user_id`'sine ait veriyi eşitleyebilmesini garanti eder.
    """
    import asyncio
    import jwt as _pyjwt

    # 1. Middleware tarafından çözümlenmiş aktif oturum varsa
    state_uid = getattr(request.state, "user_id", None)
    if state_uid:
        return {
            "id": str(state_uid),
            "sub": str(state_uid),
            "user_id": str(state_uid),
            "email": getattr(request.state, "user_email", None),
            "role": "authenticated",
        }

    # 2. Authorization: Bearer <JWT> başlığı kontrolü
    auth_header = request.headers.get("authorization", "").strip()
    if not auth_header or not auth_header.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Yetkilendirme başlığı (Authorization: Bearer <JWT>) eksik.",
        )

    token = auth_header[7:].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Boş Bearer token gönderildi.",
        )

    # 3. Yerel HS256 JWT imza doğrulaması — create_access_jwt ile AYNI anahtar
    _verify_secret = SUPABASE_JWT_SECRET or _CSRF_SECRET
    if _verify_secret:
        try:
            decoded = _pyjwt.decode(
                token,
                _verify_secret,
                algorithms=["HS256"],
                options={"verify_aud": False},
            )
            uid = decoded.get("sub") or decoded.get("user_id") or decoded.get("id")
            if not uid:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="JWT içerisinde geçerli kullanıcı kimliği ('sub') bulunamadı.",
                )
            request.state.user_id = str(uid)
            request.state.user_email = decoded.get("email")
            return {
                "id": str(uid),
                "sub": str(uid),
                "user_id": str(uid),
                "email": decoded.get("email"),
                "role": decoded.get("role", "authenticated"),
            }
        except _pyjwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Oturum süresi (JWT) dolmuş.",
            ) from exc
        except _pyjwt.InvalidTokenError:
            pass

    # 4. Bulut Supabase GoTrue /auth/v1/user üzerinden doğrulama fallback'i
    from app.auth import AuthError, auth_enabled, get_user

    if auth_enabled():
        try:
            user = await asyncio.to_thread(get_user, token)
            uid = user.get("id")
            if uid:
                request.state.user_id = str(uid)
                request.state.user_email = user.get("email")
                return {
                    "id": str(uid),
                    "sub": str(uid),
                    "user_id": str(uid),
                    "email": user.get("email"),
                    "role": user.get("role", "authenticated"),
                }
        except AuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"GoTrue kimlik doğrulaması başarısız: {exc}",
            ) from exc

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Geçersiz veya doğrulanamayan JWT token.",
    )


# ── Auth-Wall Middleware ─────────────────────────────────────

# Frontend'de kimlik gerektiren route prefix'leri
_PROTECTED_API_PATHS = {
    "/api/cart",
    "/api/profile",
    "/api/vton",
    "/api/admin",
    "/api/sync",
}


_CRON_BYPASS_PATHS = {
    "/api/admin/notifier/status",
    "/api/admin/notifier/test",
    "/api/admin/run-health-check",
}

# Giriş oturumu olmayan admin paneli (/admin, public/static/admin.html)
# için: X-Admin-Secret header'ı ADMIN_DEBUG_SECRET ile eşleşirse gecer.
# Gercek dogrulama (require_admin_secret) yine endpoint icinde de yapılır.
_ADMIN_SECRET_BYPASS_PATHS = {
    "/api/admin/stats",
    "/api/admin/failed-searches",
    "/api/admin/scraper-health-report",
    "/api/admin/notification-channels",
    "/api/admin/cron-health",
    "/api/admin/system-progress",
    "/api/admin/business-metrics",
    "/api/admin/user-details",
    "/api/admin/sync-google-sheets",
}
_ADMIN_SECRET_BYPASS_PREFIXES = (
    "/api/admin/products/",
)


_PUBLIC_CART_EXACT_PATHS = {
    "/api/cart/optimize",
}


async def auth_wall_middleware(request: Request, call_next):
    """
    Korumalı API yollarına oturumsuz erişimi 401 ile engelle.
    Frontend bu 401'i alınca /login'e yönlendirir.

    İstisna: X-Cron-Secret header'ı ile gelen istekler
    _CRON_BYPASS_PATHS listesindeyse middleware'i geçer.
    Gerçek doğrulama endpoint içinde yapılır.
    """
    path = request.url.path

    # Cron/secret bypass — önce kontrol et
    if path in _CRON_BYPASS_PATHS:
        cron_secret = request.headers.get("x-cron-secret", "").strip()
        env_secret  = os.getenv("CRON_SECRET", "").strip()
        if cron_secret and env_secret and hmac.compare_digest(env_secret, cron_secret):
            return await call_next(request)

    if path in _ADMIN_SECRET_BYPASS_PATHS or any(path.startswith(p) for p in _ADMIN_SECRET_BYPASS_PREFIXES):
        admin_secret = request.headers.get("x-admin-secret", "").strip()
        env_secret = os.getenv("ADMIN_DEBUG_SECRET", "").strip()
        if admin_secret and env_secret and hmac.compare_digest(env_secret, admin_secret):
            return await call_next(request)

    if path in _PUBLIC_CART_EXACT_PATHS:
        return await call_next(request)

    if any(path.startswith(p) for p in _PROTECTED_API_PATHS):
        user_id = getattr(request.state, "user_id", None)
        if not user_id:
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"detail": "Oturum açmanız gerekiyor.", "redirect": "/login"},
            )
    return await call_next(request)


# ── Basit IP-bazlı Rate Limiting (in-memory, best-effort) ──────
# Vercel serverless ortamında process bellek arasında kalıcı DEĞİL —
# her invocation ayrı bir süreç olabileceğinden bu KESİN bir garanti
# değildir. Ama sıcak (warm) lambda'larda ve tek-worker/uzun-ömürlü
# çalıştırmalarda (ör. Render/local) makul bir güvenlik ağı sağlar.
# Amaç: ScrapingBee kredisi tüketen public scraper endpoint'lerini
# tek bir IP'nin kısa sürede aşırı yormasını engellemek.
_RATE_LIMIT_BUCKETS: dict[str, list[float]] = {}
_RATE_LIMIT_MAX_KEYS = 5000  # bellek şişmesin diye üst sınır


def get_client_ip(request: Request) -> str:
    return (
        request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )


def check_rate_limit(request: Request, bucket: str, limit: int, window_seconds: int) -> None:
    """IP başına sliding-window rate limit. Aşılırsa 429 fırlatır.

    Kesin/dağıtık bir garanti değildir (bkz. yukarıdaki not) — amaç ScrapingBee
    kredisini tüketen uçlara karşı düşük riskli, basit bir güvenlik ağı eklemek.
    """
    check_rate_limit_key(f"{bucket}:{get_client_ip(request)}", limit, window_seconds)


def check_rate_limit_key(key: str, limit: int, window_seconds: int) -> None:
    """Rastgele bir anahtar (ör. telefon numarası, e-posta) için sliding-window
    limit -- IP değiştiren saldırgana karşı (SMS pumping, şifre deneme)."""
    now = time.time()

    if len(_RATE_LIMIT_BUCKETS) > _RATE_LIMIT_MAX_KEYS:
        # Basit temizlik: pencere dışı kalan tüm kayıtları at
        for k in list(_RATE_LIMIT_BUCKETS.keys()):
            _RATE_LIMIT_BUCKETS[k] = [t for t in _RATE_LIMIT_BUCKETS[k] if now - t < window_seconds]
            if not _RATE_LIMIT_BUCKETS[k]:
                del _RATE_LIMIT_BUCKETS[k]

    timestamps = [t for t in _RATE_LIMIT_BUCKETS.get(key, []) if now - t < window_seconds]

    if len(timestamps) >= limit:
        retry_after = max(1, int(window_seconds - (now - timestamps[0])) + 1)
        _RATE_LIMIT_BUCKETS[key] = timestamps
        raise HTTPException(
            status_code=429,
            detail="Çok fazla istek gönderdin, biraz sonra tekrar dene.",
            headers={"Retry-After": str(retry_after)},
        )

    timestamps.append(now)
    _RATE_LIMIT_BUCKETS[key] = timestamps


# ── Genel Geliştirici & B2B API Anahtarı ────────────────────
# Basit, ücretsiz, rate-limited salt-okunur API ve Ne Giysem B2B Köprüsü için X-API-Key doğrulaması.
# Anahtarlar Supabase'deki api_keys tablosunda veya kurumsal B2B anahtar havuzunda (sha256) tutulur.

# Gomulu B2B partner anahtari KALDIRILDI (herkese acik depoda duruyordu).
# Partner anahtari yalnizca B2B_API_KEY / NE_GIYSEM_API_KEY ortam degiskeninden
# veya Supabase api_keys tablosundan gelir.


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


async def require_api_key(request: Request) -> dict:
    """X-API-Key header'ını B2B ortak anahtarlarına ve api_keys tablosuna karşı doğrular.

    Ham anahtar hiçbir yerde saklanmaz -- yalnızca sha256 hash'i tutulur.
    Geçersiz/eksik anahtar veya pasif kayıt 401 döner.
    """
    import requests as _req

    raw_key = request.headers.get("x-api-key", "").strip()
    if not raw_key:
        raise HTTPException(status_code=401, detail="X-API-Key başlığı eksik.")

    key_hash = hash_api_key(raw_key)

    # 1. Ortam değişkeni ile tanımlanmış kurumsal B2B anahtarı kontrolü
    from app.b2b_keys import enforce_b2b_quota_and_log, get_active_local_b2b_key

    env_b2b_key = (
        os.getenv("B2B_API_KEY", "").strip()
        or os.getenv("NE_GIYSEM_API_KEY", "").strip()
    )
    if env_b2b_key and hmac.compare_digest(hash_api_key(env_b2b_key), key_hash):
        key_row = {
            "key_hash": key_hash,
            "label": "Ne Giysem B2B (Env)",
            "active": True,
            "partner": "ne_giysem",
            "daily_quota": int(os.getenv("B2B_DAILY_QUOTA", "5000")),
            "per_minute_limit": 120,
        }
        enforce_b2b_quota_and_log(
            key_hash,
            endpoint=request.url.path,
            daily_quota=key_row["daily_quota"],
            per_minute_limit=key_row["per_minute_limit"],
        )
        return key_row

    # 1b. Yerel/döndürülmüş B2B anahtar deposu kontrolü (#79)
    local_key = get_active_local_b2b_key(key_hash)
    if local_key:
        enforce_b2b_quota_and_log(
            key_hash,
            endpoint=request.url.path,
            daily_quota=int(local_key.get("daily_quota", 1000)),
            per_minute_limit=int(local_key.get("per_minute_limit", 60)),
        )
        return local_key

    # 2. Supabase api_keys tablosu kontrolü
    rows = []
    if supabase_enabled():
        try:
            url = f"{supabase_base_url()}/rest/v1/api_keys"
            resp = _req.get(
                url,
                headers=supabase_headers(),
                params={"key_hash": f"eq.{key_hash}", "active": "eq.true", "select": "*"},
                timeout=5,
            )
            rows = resp.json() if resp.ok else []
        except Exception:
            rows = []

    if not rows:
        raise HTTPException(status_code=401, detail="Geçersiz veya pasif API anahtarı.")

    key_row = rows[0]

    # Anahtar başına dakikalık + günlük kota ve kullanım logu (#79)
    enforce_b2b_quota_and_log(
        key_hash,
        endpoint=request.url.path,
        daily_quota=int(key_row.get("daily_quota") or 1000),
        per_minute_limit=int(key_row.get("per_minute_limit") or 60),
    )

    return key_row


# ── Audit Log ────────────────────────────────────────────────

def log_activity(
    request: Request,
    event: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """activity_logs tablosuna fire-and-forget kayıt yazar."""
    import threading
    import requests as _req

    user_id   = getattr(request.state, "user_id", None)
    device_id = request.cookies.get("almadan_device_id")
    ip = (
        request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    ua = request.headers.get("user-agent", "")

    payload = {
        "user_id":    user_id,
        "session_id": device_id,
        "event":      event,
        "metadata":   metadata or {},
        "ip_address": ip[:64],
        "user_agent": ua[:256],
    }

    def _write():
        if not supabase_enabled():
            return
        try:
            url = f"{supabase_base_url()}/rest/v1/activity_logs"
            _req.post(url, json=payload, headers=supabase_headers(), timeout=3)
        except Exception:
            pass

    threading.Thread(target=_write, daemon=True).start()


# ── Social Login Helper ──────────────────────────────────────

OAUTH_PROVIDERS = {
    "google": "google",
    "apple":  "apple",
}


def get_oauth_url(provider: str, redirect_url: str, supabase_url: str, anon_key: str) -> str:
    """
    Supabase OAuth yönlendirme URL'si döner.
    /api/auth/oauth/{provider} endpoint'inden çağrılır.
    """
    if provider not in OAUTH_PROVIDERS:
        raise ValueError(f"Desteklenmeyen provider: {provider}")
    encoded = redirect_url.replace(":", "%3A").replace("/", "%2F")
    return (
        f"{supabase_url}/auth/v1/authorize"
        f"?provider={OAUTH_PROVIDERS[provider]}"
        f"&redirect_to={encoded}"
    )
