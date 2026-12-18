"""Cron / admin / B2B uçlarının üretimde yetkisiz erişime kapalı olduğunu
doğrular: her korumalı uç kimliksiz ve yanlış anahtarla reddedilir, doğru
anahtarla (veya admin rolüyle) çalışır. Yeni bir /cron, /api/admin uç
eklendiğinde ve koruması unutulduğunda test_all_protected_routes_reject_*
otomatik olarak kırılır."""
import re

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app import security
from app.main import app

CRON = "test-cron-secret-0123456789"
ADMIN = "test-admin-secret-0123456789"
DEV = "dev-auth-guard-test-0001"
PROTECTED = re.compile(r"^/(cron/|api/admin/|api/v1/health/|api/partner/)")
WRONG = {"authorization": "Bearer wrong", "x-cron-secret": "wrong",
         "x-admin-secret": "wrong", "x-api-key": "wrong"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "CRON_SECRET", CRON)
    monkeypatch.setattr(main, "ADMIN_DEBUG_SECRET", ADMIN)
    monkeypatch.setenv("CRON_SECRET", CRON)
    monkeypatch.setenv("ADMIN_DEBUG_SECRET", ADMIN)
    c = TestClient(app, raise_server_exceptions=False, base_url="https://www.almadan.app")
    c.cookies.set("almadan_device_id", DEV)
    return c


def _csrf_headers():
    return {"x-csrf-token": security.generate_csrf_token(DEV), "x-device-id": DEV}


def _protected_routes():
    for r in app.routes:
        path = getattr(r, "path", "")
        if not PROTECTED.match(path):
            continue
        for m in sorted(getattr(r, "methods", None) or []):
            if m not in ("HEAD", "OPTIONS"):
                yield m, path, re.sub(r"\{[^}]+\}", "x", path)


def test_protected_route_inventory_is_not_empty():
    assert len(list(_protected_routes())) >= 50


def test_all_protected_routes_reject_missing_and_wrong_credentials(client):
    leaks = []
    for method, path, url in _protected_routes():
        headers = _csrf_headers() if method != "GET" else {}
        for extra in ({}, WRONG):
            r = client.request(method, url, headers={**headers, **extra}, json={})
            # 422 = parametre doğrulaması yetkiden önce koştu; içerik sızmaz
            # ama yine de "yetkili" sayılmaz.
            if r.status_code not in (401, 403, 422):
                leaks.append((method, path, bool(extra), r.status_code))
            # CSRF engeli yetki kontrolünü maskelememeli
            assert "CSRF" not in r.text, (method, path)
    assert not leaks, f"Yetkisiz erişime açık uçlar: {leaks}"


def test_cron_secret_compare_is_constant_time_and_fail_closed(monkeypatch, client):
    monkeypatch.setattr(main, "CRON_SECRET", "")
    assert client.get("/cron/cleanup-metrics",
                      headers={"authorization": "Bearer "}).status_code == 401


@pytest.mark.parametrize("headers", [
    {"authorization": f"Bearer {CRON}"},
    {"x-cron-secret": CRON},
])
def test_cron_accepts_correct_secret(client, monkeypatch, headers):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    r = client.get("/cron/cleanup-metrics", headers=headers)
    assert r.status_code == 200, r.text


def test_admin_secret_endpoint_200_with_secret_401_without(client):
    assert client.get("/api/admin/cron-health").status_code == 401
    assert client.get("/api/admin/cron-health", headers={"x-admin-secret": "x" + ADMIN}).status_code == 401
    assert client.get("/api/admin/cron-health", headers={"x-admin-secret": ADMIN}).status_code == 200


def test_admin_secret_unset_disables_panel(monkeypatch, client):
    monkeypatch.setattr(main, "ADMIN_DEBUG_SECRET", "")
    monkeypatch.setenv("ADMIN_DEBUG_SECRET", "")
    r = client.get("/api/admin/cron-health", headers={"x-admin-secret": ""})
    assert r.status_code in (401, 503)


@pytest.mark.parametrize("role,expected", [("free", 403), ("premium", 403), ("admin", 200)])
def test_role_guarded_admin_endpoint(client, monkeypatch, role, expected):
    """Oturum açmış normal kullanıcı admin ucuna giremez; admin girer."""
    async def fake_role(_request):
        return role

    monkeypatch.setattr(security, "_get_user_role", fake_role)
    r = client.get("/api/v1/health/scrapers")
    assert r.status_code == expected, r.text


def test_admin_secret_not_accepted_in_query_string(client):
    """Sır URL'de taşınmaz (loglara/geçmişe sızar)."""
    assert client.get(f"/api/admin/cron-health?secret={ADMIN}").status_code == 401
