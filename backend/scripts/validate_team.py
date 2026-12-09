"""Check a team file against a season's rules.

    python -m scripts.validate_team ../season1-team.json
    python -m scripts.validate_team my-team.json --season ../seasons/s2-live.yaml
    python -m scripts.validate_team my-team.json --json

The season defaults to seasons/<team's "season" field>.yaml (S1 -> seasons/s1.yaml).
Exit codes: 0 legal, 1 illegal, 2 unreadable team file or invalid season file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from app.context import open_rules, season_path_for
from app.rules.config import ConfigError
from app.rules.validator import Team, validate


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("team", type=Path, help="team JSON in the submission format")
    ap.add_argument("--season", type=Path, help="season YAML file")
    ap.add_argument("--snapshot", type=Path, help="snapshot SQLite file")
    ap.add_argument("--role", choices=["trainer", "opponent"], default="trainer")
    ap.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = ap.parse_args(argv)

    try:
        team = Team.model_validate(json.loads(args.team.read_text()))
    except (OSError, json.JSONDecodeError, ValidationError) as e:
        print(f"error: cannot read team file {args.team}: {e}", file=sys.stderr)
        return 2
    season_file = args.season or season_path_for(team.season)
    try:
        dex, season = open_rules(season_file, args.snapshot)
    except (ConfigError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    result = validate(team, season, dex, role=args.role)
    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        print(f"{args.team} under {season.season} ({season_file.name}): {'LEGAL' if result.legal else 'ILLEGAL'}")
        for v in result.violations:
            where = f"slot {v.slot}" if v.slot is not None else "team"
            print(f"  [{v.code}] {where}: {v.message}")
        for c in result.cap_counts:
            print(f"  BST > {c.gt}: {c.count}/{c.max} {'ok' if c.ok else 'OVER'}  {', '.join(c.members)}")
    return 0 if result.legal else 1


if __name__ == "__main__":
    raise SystemExit(main())
