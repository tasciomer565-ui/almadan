"""Mağaza adları tek kaynaktan (audit #24): app.js STORE_BRANDS ile aynı olmalı."""
import re
from pathlib import Path

from app.store_names import STORE_DISPLAY_NAMES, store_display_name

ROOT = Path(__file__).resolve().parent.parent


def _js_names(fname):
    js = (ROOT / "public" / "static" / fname).read_text(encoding="utf-8")
    st = js.index("const STORE_BRANDS = {")
    blk = js[st:js.index("\n};", st)]
    return dict(re.findall(r'^\s*"?([a-z0-9]+)"?\s*:\s*\{\s*name:\s*"([^"]+)"', blk, re.M))


def test_js_store_names_match_python():
    for f in ("app.js", "app.min.js"):
        for k, v in _js_names(f).items():
            assert STORE_DISPLAY_NAMES.get(k) == v, (f, k, v)


def test_known_spellings():
    assert store_display_name("suvari") == "Süvari"
    assert store_display_name("instreet") == "In Street"
    assert store_display_name("superstep") == "SuperStep"
    assert store_display_name("sokmarket") == "ŞOK"
    assert store_display_name("") == "Mağaza"
