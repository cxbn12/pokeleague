"""Recommend a team for a season and export it in the submission format.

    python -m scripts.export_team                                   # S1 -> season1-team.json
    python -m scripts.export_team --season ../seasons/s2-live.yaml --out ../season2-team.json
    python -m scripts.export_team --budget 30 --max-evals 400       # shorter / reproducible
    python -m scripts.export_team --budget 0                        # legal team only, no battles
    python -m scripts.export_team --season ../seasons/s2.yaml --out - > season2-team.json   # JSON on stdout

Runs the recommender (search.py): a legal team first, then simulation against the optimisation
opponents (default: opponents/optimization/, or opponents/sample.json while that is empty)
until --budget seconds (default 110, inside the 2-minute limit) or --max-evals evaluations.
The file is re-validated from the exact JSON being written; nothing illegal is ever written.
Exit codes: 0 written, 1 no legal team (infeasible or timeout), 2 invalid season file / snapshot.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app import db
from app.context import open_rules, season_path_for
from app.recommender.deadline import DEFAULT_TOTAL_S, Deadline
from app.recommender.search import load_opponents, recommend
from app.rules.config import ConfigError
from app.rules.validator import Team, validate


def default_out(season_id: str) -> Path:
    digits = "".join(ch for ch in season_id if ch.isdigit()) or season_id.lower()
    return db.REPO_ROOT / f"season{digits}-team.json"


def default_opponents() -> list[Path]:
    opt = db.REPO_ROOT / "opponents" / "optimization"
    if opt.is_dir() and any(opt.glob("*.json")):
        return [opt]
    return [db.REPO_ROOT / "opponents" / "sample.json"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", type=Path, default=season_path_for("S1"), help="season YAML file")
    ap.add_argument("--out", type=Path,
                    help="output JSON (default: seasonN-team.json at the repo root); '-' writes it to stdout "
                         "and the progress lines to stderr (handy from a container)")
    ap.add_argument("--snapshot", type=Path, help="snapshot SQLite file (default: data/snapshot.sqlite)")
    ap.add_argument("--opponents", type=Path, nargs="*", help="opponent files or directories")
    ap.add_argument("--budget", type=float, default=DEFAULT_TOTAL_S,
                    help=f"seconds for the whole run (default {DEFAULT_TOTAL_S:g}); 0 = legal team only")
    ap.add_argument("--max-evals", type=int, help="stop after this many team evaluations (reproducible)")
    ap.add_argument("--seed", type=int, default=0, help="seed for the search's proposals")
    ap.add_argument("--report", type=Path, help="also write the run's details (timings, fitness) as JSON")
    args = ap.parse_args(argv)

    to_stdout = str(args.out) == "-"
    log = (lambda *a: print(*a, file=sys.stderr)) if to_stdout else print
    t0 = time.perf_counter()
    try:
        dex, season = open_rules(args.season, args.snapshot)
        opponents = load_opponents(args.opponents if args.opponents is not None else default_opponents())
    except (ConfigError, FileNotFoundError, KeyError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.budget <= 0:
        opponents = []
    rec = recommend(season, dex, opponents, Deadline(max(args.budget, 1.0)),
                    max_evals=args.max_evals, seed=args.seed)

    stages = ", ".join(f"{k} {v:.2f}s" for k, v in rec.timings.get("stages", {}).items())
    if rec.status != "ok" or rec.team is None:
        print(f"{season.season}: {rec.status} — {rec.reason}", file=sys.stderr)
        print(f"timings: {stages}, total {time.perf_counter() - t0:.2f}s", file=sys.stderr)
        return 1

    payload = rec.team.model_dump(mode="json")
    check = validate(Team.model_validate(json.loads(json.dumps(payload))), season, dex)
    if not check.legal:  # defensive: never write an illegal file
        print(f"refusing to write: {[v.message for v in check.violations]}", file=sys.stderr)
        return 1

    text = json.dumps(payload, indent=2) + "\n"
    if to_stdout:
        out = "stdout"
        sys.stdout.write(text)
    else:
        out = args.out or default_out(season.season)
        out.write_text(text)

    log(f"{season.season}: legal team via {rec.method} -> {out}")
    for c, entry in zip(rec.members, payload["team"]):
        log(f"  {entry['slot']}. {c.name:<14} BST {c.mon.bst:<4} {c.ability:<16} {', '.join(c.moves)}")
    log("  caps: " + ", ".join(f">{c.gt}: {c.count}/{c.max}" for c in check.cap_counts))
    if rec.evaluation:
        log(f"  search: {len(opponents)} opponents, fitness {rec.start_fitness:.3f} -> "
              f"{rec.evaluation.fitness:.3f} (win rate {rec.evaluation.win_rate:.1%} over "
              f"{rec.evaluation.games} games), {rec.evals} evaluations, {rec.battles} battles, "
              f"{len(rec.accepted)} changes kept")
    elif rec.reason:
        log(f"  search skipped: {rec.reason}")
    log(f"timings: {stages}, total {time.perf_counter() - t0:.2f}s")
    if args.report:
        args.report.write_text(json.dumps(report(rec, opponents, time.perf_counter() - t0), indent=1) + "\n")
    return 0


def report(rec, opponents, total_s: float) -> dict:
    ev = rec.evaluation
    return {
        "season": rec.season, "status": rec.status, "method": rec.method, "reason": rec.reason,
        "engine_version": rec.engine_version, "total_s": round(total_s, 3), "timings": rec.timings,
        "team": [c.name for c in rec.members],
        "opponents": [o.name for o in opponents],
        "start_fitness": rec.start_fitness,
        "fitness": ev.fitness if ev else None, "win_rate": ev.win_rate if ev else None,
        "games": ev.games if ev else 0, "per_opponent": ev.per_opponent if ev else {},
        "evals": rec.evals, "battles": rec.battles, "games_per_opponent": rec.games_per_opponent,
        "accepted": rec.accepted,
    }


if __name__ == "__main__":
    raise SystemExit(main())
