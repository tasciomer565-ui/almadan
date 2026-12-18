"""Audit #33/#78: yakalanmamış hatalar markalı sayfa/JSON döner ve kaydedilir."""
from fastapi.testclient import TestClient

from app import main


def _boom_app():
    @main.app.get("/__test_boom_page")
    def _boom_page():
        raise RuntimeError("kaboom")

    @main.app.get("/api/__test_boom")
    def _boom_api():
        raise ValueError("kaboom")


_boom_app()
client = TestClient(main.app, raise_server_exceptions=False)


def test_html_route_gets_branded_500():
    r = client.get("/__test_boom_page", headers={"accept": "text/html"})
    assert r.status_code == 500
    assert "Geçici sorun" in r.text
    assert "kaboom" not in r.text  # iç hata metni sızmaz


def test_api_route_gets_json_500_and_error_is_recorded():
    before = len(main._RECENT_ERRORS)
    r = client.get("/api/__test_boom", headers={"accept": "application/json"})
    assert r.status_code == 500
    assert r.json()["detail"].startswith("Beklenmeyen")
    assert len(main._RECENT_ERRORS) >= min(before + 1, main._RECENT_ERRORS_MAX)
    assert main._RECENT_ERRORS[-1]["type"] == "ValueError"


def test_catalog_ocr_ignores_mock_output(monkeypatch):
    from types import SimpleNamespace
    import app.ai_orchestrator as orch_mod
    from app.catalog_parser import CatalogParser
    monkeypatch.setattr(orch_mod.orchestrator, "submit_ocr", lambda **kw: {"job_id": "j1"})
    monkeypatch.setattr(orch_mod.orchestrator, "get_status",
                        lambda jid: SimpleNamespace(status="done", output_data={"text": "MOCK OCR ÇIKTISI\nFiyat: 24,90 TL", "mock": True}))
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert CatalogParser().parse_image_url("https://example.com/x.jpg") == []
