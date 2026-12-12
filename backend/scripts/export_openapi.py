"""Write the API's OpenAPI schema for the frontend's generated types.

    python -m scripts.export_openapi                 # -> ../frontend/openapi.json
    (cd ../frontend && npm run gen:api)              # -> src/api/schema.ts

Run both after changing a route or a response model; CI-style check: the test suite fails if
the committed frontend/openapi.json is stale (tests/test_api.py).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app import db
from app.api.main import app

DEFAULT_OUT = db.REPO_ROOT / "frontend" / "openapi.json"


def schema_text() -> str:
    return json.dumps(app.openapi(), indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    args.out.write_text(schema_text())
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
