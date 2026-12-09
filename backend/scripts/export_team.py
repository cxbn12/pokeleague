"""Build a legal team for a season and export it in the submission format.

    python -m scripts.export_team                                   # S1 -> season1-team.json
    python -m scripts.export_team --season ../seasons/s2-live.yaml --out ../season2-team.json

The file is re-validated from the exact JSON being written; nothing illegal is ever written.
Exit codes: 0 written, 1 no legal team (infeasible or illegal), 2 invalid season file / snapshot.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app import db
from app.context import open_rules, season_path_for
from app.recommender.candidates import candidates
from app.recommender.feasibility import first_legal_team
from app.rules.config import ConfigError
from app.rules.validator import Team, validate


def default_out(season_id: str) -> Path:
    digits = "".join(ch for ch in season_id if ch.isdigit()) or season_id.lower()
    return db.REPO_ROOT / f"season{digits}-team.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", type=Path, default=season_path_for("S1"), help="season YAML file")
    ap.add_argument("--out", type=Path, help="output JSON (default: seasonN-team.json at the repo root)")
    ap.add_argument("--snapshot", type=Path, help="snapshot SQLite file (default: data/snapshot.sqlite)")
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    try:
        dex, season = open_rules(args.season, args.snapshot)
    except (ConfigError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    t1 = time.perf_counter()
    cands = candidates(season, dex)
    t2 = time.perf_counter()
    result = first_legal_team(cands, season, dex)
    t3 = time.perf_counter()

    timings = f"load {t1 - t0:.2f}s, candidates {t2 - t1:.2f}s ({len(cands)}), search {t3 - t2:.2f}s"
    if result.status != "ok" or result.team is None:
        print(f"{season.season}: {result.status} — {result.reason}", file=sys.stderr)
        print(f"timings: {timings}", file=sys.stderr)
        return 1

    payload = result.team.model_dump(mode="json")
    check = validate(Team.model_validate(json.loads(json.dumps(payload))), season, dex)
    if not check.legal:  # defensive: never write an illegal file
        print(f"refusing to write: {[v.message for v in check.violations]}", file=sys.stderr)
        return 1

    out = args.out or default_out(season.season)
    out.write_text(json.dumps(payload, indent=2) + "\n")

    print(f"{season.season}: legal team via {result.method} -> {out}")
    for c, entry in zip(result.members, payload["team"]):
        print(f"  {entry['slot']}. {c.name:<14} BST {c.mon.bst:<4} {c.ability:<16} {', '.join(c.moves)}")
    print("  caps: " + ", ".join(f">{c.gt}: {c.count}/{c.max}" for c in check.cap_counts))
    print(f"timings: {timings}, total {time.perf_counter() - t0:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
