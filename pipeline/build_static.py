#!/usr/bin/env python3
"""Build a self-contained static copy of the stock-radar dashboard.

The generated dist/index.html embeds the current JSON payload and references
only the two local assets, so it can be published on a static host or opened
through a local static server. The development server keeps using live data.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "stock_dashboard.json")
    parser.add_argument("--public", type=Path, default=ROOT / "public")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    data = json.loads(args.data.read_text(encoding="utf-8"))
    html = (args.public / "index.html").read_text(encoding="utf-8")
    if "__INITIAL_DATA__" not in html:
        raise RuntimeError("index.html does not contain the __INITIAL_DATA__ placeholder")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    html = html.replace("__INITIAL_DATA__", payload)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(html, encoding="utf-8")
    for asset in ("styles.css", "app.js"):
        shutil.copyfile(args.public / asset, args.out / asset)
    print(f"[static] wrote {args.out / 'index.html'} size={(args.out / 'index.html').stat().st_size / 1024 / 1024:.2f}MB")
    print(f"[static] assets: styles.css, app.js; data asOf={data.get('asOf')} stocks={len(data.get('stocks', []))}")


if __name__ == "__main__":
    main()
