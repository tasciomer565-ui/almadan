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
