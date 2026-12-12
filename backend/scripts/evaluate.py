"""Evaluate a team against the opponent pools, with baselines and uncertainty.

    python -m scripts.evaluate                                # season1-team.json -> reports/s1-eval.json
    python -m scripts.evaluate --games 200 --team my-team.json --out /tmp/eval.json

For each team (ours plus two baselines) and each pool (held-out, optimisation):
  win rate with a 95% Wilson interval, and the same per opponent.
Baselines:
  greedy       the recommender's scored team without any simulation (scoring.py)
  lowest-bst   the first legal team the feasibility search finds (six lowest-BST members)
All teams play the same games: seeds = 1,000,000 + 1000 x opponent index + game index, a range
the search (seeds 0..~64,000) never uses. A draw counts as half a win. Every team is validated
first; an illegal team is reported and not evaluated.
These numbers are from OUR engine. The evaluators' engine models more mechanics; see the
Showdown comparison (task 3.7) for the gap.
Exit codes: 0 report written, 1 our team is illegal, 2 unreadable input.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from app import db
from app.battle.engine import ENGINE_VERSION
from app.context import open_rules, season_path_for
from app.recommender.candidates import Candidate, candidates
from app.recommender.deadline import Deadline
from app.recommender.feasibility import first_legal_team
from app.recommender.search import Opponent, evaluate, load_opponents, recommend
from app.rules.validator import Team, validate

EVAL_SEED_BASE = 1_000_000
Z95 = 1.959964


def wilson(wins: float, n: int, z: float = Z95) -> tuple[float, float]:
    """95% Wilson score interval for a win rate (draws counted as half a win)."""
    if n == 0:
        return (0.0, 1.0)
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _cell(rate: float, n: int) -> dict:
    lo, hi = wilson(rate * n, n)
    return {"win_rate": round(rate, 4), "ci95": [round(lo, 4), round(hi, 4)], "games": n}


def evaluate_team(members, pools: dict[str, list[Opponent]], season, dex, games: int) -> dict:
    out = {}
    for pool_name, opps in pools.items():
        ev = evaluate(members, opps, season, dex, games, seed_base=EVAL_SEED_BASE)
        out[pool_name] = {**_cell(ev.win_rate, ev.games),
                          "per_opponent": {o: _cell(r, games) for o, r in ev.per_opponent.items()}}
    return out


def build_teams(team: Team, season, dex, baselines: bool = True) -> dict[str, list[Candidate]]:
    """Our team (from the file, exactly as written) plus the two baselines."""
    ours = [Candidate(dex.mon(m.pokemon), m.ability, tuple(m.moves)) for m in team.team]
    teams = {"ours": ours}
    if baselines:
        teams["greedy"] = recommend(season, dex, [], Deadline(60)).members
        teams["lowest-bst"] = first_legal_team(candidates(season, dex), season, dex).members
    return teams


def snapshot_version() -> str | None:
    manifest = db.REPO_ROOT / "data" / "manifest.json"
    try:
        return json.loads(manifest.read_text()).get("snapshot_version")
    except (OSError, json.JSONDecodeError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--team", type=Path, default=db.REPO_ROOT / "season1-team.json")
    ap.add_argument("--season", type=Path, help="season YAML (default: from the team's season field)")
    ap.add_argument("--games", type=int, default=100, help="games per opponent (default 100)")
    ap.add_argument("--out", type=Path, default=db.REPO_ROOT / "reports" / "s1-eval.json")
    ap.add_argument("--no-baselines", action="store_true")
    args = ap.parse_args(argv)

    try:
        team = Team.model_validate(json.loads(args.team.read_text()))
        dex, season = open_rules(args.season or season_path_for(team.season))
        pools = {"holdout": load_opponents([db.REPO_ROOT / "opponents" / "holdout"]),
                 "optimization": load_opponents([db.REPO_ROOT / "opponents" / "optimization"])}
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    check = validate(team, season, dex)
    if not check.legal:
        print(f"error: {args.team.name} is not legal: {[v.message for v in check.violations]}", file=sys.stderr)
        return 1
    teams = build_teams(team, season, dex, baselines=not args.no_baselines)

    results = {name: {"team": [c.name for c in members],
                      **evaluate_team(members, pools, season, dex, args.games)}
               for name, members in teams.items()}
    report = {
        "season": season.season, "rules_hash": season.rules_hash, "engine_version": ENGINE_VERSION,
        "snapshot_version": snapshot_version(), "team_file": args.team.name,
        "games_per_opponent": args.games, "seed_base": EVAL_SEED_BASE, "draw": "half a win",
        "pools": {p: [o.name for o in opps] for p, opps in pools.items()},
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1) + "\n")

    print(f"{season.season} evaluation in our engine {ENGINE_VERSION}: {args.games} games per opponent")
    for name, r in results.items():
        h, o = r["holdout"], r["optimization"]
        print(f"  {name:<11} held-out {h['win_rate']:.1%} [{h['ci95'][0]:.1%}, {h['ci95'][1]:.1%}]   "
              f"optimisation {o['win_rate']:.1%} [{o['ci95'][0]:.1%}, {o['ci95'][1]:.1%}]   "
              f"{', '.join(r['team'])}")
    print("  held-out per opponent:")
    names = list(results)
    print("    " + f"{'':<22}" + "".join(f"{n:>12}" for n in names))
    for opp in report["pools"]["holdout"]:
        print("    " + f"{opp:<22}" + "".join(f"{results[n]['holdout']['per_opponent'][opp]['win_rate']:>12.2f}"
                                           for n in names))
    print(f"report: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
