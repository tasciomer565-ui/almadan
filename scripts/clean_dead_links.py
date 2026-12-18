"""Periyodik ölü / stoksuz ürün linki temizleme betiği (audit #107).

Kullanım:
    python scripts/clean_dead_links.py --limit 50
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.link_checker import clean_dead_product_links  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Ölü ve stoksuz ürün linklerini doğrula ve pasife çek.")
    parser.add_argument("--limit", type=int, default=50, help="Tek turda kontrol edilecek maksimum ürün sayısı")
    parser.add_argument("--timeout", type=int, default=8, help="HTTP zaman aşımı (sn)")
    args = parser.parse_args()

    result = clean_dead_product_links(limit=args.limit, timeout=args.timeout)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
