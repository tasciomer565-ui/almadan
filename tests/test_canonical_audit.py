"""Audit #48: kanonik host ve sondaki eğik çizgi 301 kuralları."""
from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app, follow_redirects=False)


def test_apex_redirects_to_www_permanently():
    r = client.get("/fiyat-rehberi?x=1", headers={"host": "almadan.app"})
    assert r.status_code == 301
    assert r.headers["location"] == "https://www.almadan.app/fiyat-rehberi?x=1"


def test_trailing_slash_is_stripped_with_301():
    r = client.get("/fiyat-rehberi/", headers={"host": "www.almadan.app"})
    assert r.status_code == 301
    assert r.headers["location"] == "/fiyat-rehberi"


def test_root_and_api_and_post_untouched():
    assert client.get("/", headers={"host": "www.almadan.app"}).status_code != 301
    assert client.get("/static/", headers={"host": "www.almadan.app"}).status_code != 301
    r = client.post("/api/does-not-exist/", headers={"host": "almadan.app"})
    assert r.status_code != 301


def test_html_shells_are_revalidated():
    for path in ("/", "/gizlilik"):
        r = client.get(path, headers={"host": "www.almadan.app"})
        assert r.status_code == 200
        assert r.headers.get("cache-control") == "no-cache", path


def test_index_references_current_asset_version():
    from pathlib import Path
    html = Path("public/static/index.html").read_text(encoding="utf-8")
    assert "app.min.js?v=" in html and "qa6" not in html


def test_service_worker_registered_from_root_scope():
    from pathlib import Path
    js = Path("public/static/app.js").read_text(encoding="utf-8")
    assert 'register("/sw.js", { scope: "/" })' in js
    assert 'register("/static/sw.js")' not in js
    # app.min.js window load'dan sonra yüklenir; readyState kontrolü olmadan
    # SW hiç kaydolmuyordu.
    assert 'document.readyState === "complete"' in js
    r = client.get("/sw.js")
    assert r.status_code == 200 and r.headers.get("cache-control") == "no-cache"


def test_no_fabricated_store_distances():
    from app.shopping import get_store_distance
    assert get_store_distance("bim", 41.0, 29.0, "besiktas") is None
