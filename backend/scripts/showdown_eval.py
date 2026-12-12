"""Compare our engine with Pokémon Showdown's (@pkmn/sim) on the same teams and opponents.

    (cd ../eval && npm ci)                     # once: installs the pinned @pkmn/sim, offline after
    python -m scripts.showdown_eval            # season1-team.json -> reports/showdown-eval.json
    python -m scripts.showdown_eval --games 50 --out /tmp/sd.json

For our team and both baselines, against the held-out and optimisation pools, it plays N games
per opponent in each engine and reports both win rates (95% Wilson intervals) and the gap
(Showdown minus ours), overall and per opponent. Both engines use the same greedy move chooser
and the same replacement order, so the gap comes from mechanics our engine does not model
(abilities, secondary effects, status, multi-turn moves, ...). The evaluators' engine follows the
main-series games, which Showdown reproduces closely; the README turns this into a judged range.
Exit codes: 0 report written, 1 illegal team, 2 missing Node / @pkmn/sim or unreadable input.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from app import db
from app.battle.engine import ENGINE_VERSION
from app.context import open_rules, season_path_for
from app.recommender.search import evaluate, load_opponents
from app.rules.validator import Team, validate
from scripts.evaluate import EVAL_SEED_BASE, build_teams, snapshot_version, wilson

EVAL_DIR = db.REPO_ROOT / "eval"


def run_showdown(teams: dict, opponents: list, fmt, games: int) -> dict:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js not found: install Node 18+ to run the Showdown evaluation")
    if not (EVAL_DIR / "node_modules" / "@pkmn" / "sim").exists():
        raise RuntimeError(f"@pkmn/sim is not installed: run `npm ci` in {EVAL_DIR}")
    payload = {"format": {"level": fmt.level, "ivs": fmt.ivs, "evs": fmt.evs}, "games": games,
               "seed_base": EVAL_SEED_BASE,
               "teams": {name: [c.as_entry(i + 1) for i, c in enumerate(members)] for name, members in teams.items()},
               "opponents": [{"name": o.name, "team": o.team} for o in opponents]}
    proc = subprocess.run([node, "showdown_eval.mjs"], cwd=EVAL_DIR, input=json.dumps(payload),
                          capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"showdown_eval.mjs failed: {proc.stderr.strip()[-2000:]}")
    return json.loads(proc.stdout)


def _rate(wins: float, n: int) -> dict:
    lo, hi = wilson(wins, n)
    return {"win_rate": round(wins / n, 4) if n else 0.0, "ci95": [round(lo, 4), round(hi, 4)], "games": n}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--team", type=Path, default=db.REPO_ROOT / "season1-team.json")
    ap.add_argument("--season", type=Path)
    ap.add_argument("--games", type=int, default=100, help="games per opponent in each engine (default 100)")
    ap.add_argument("--out", type=Path, default=db.REPO_ROOT / "reports" / "showdown-eval.json")
    args = ap.parse_args(argv)

    try:
        team = Team.model_validate(json.loads(args.team.read_text()))
        dex, season = open_rules(args.season or season_path_for(team.season))
        pools = {"holdout": load_opponents([db.REPO_ROOT / "opponents" / "holdout"]),
                 "optimization": load_opponents([db.REPO_ROOT / "opponents" / "optimization"])}
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not validate(team, season, dex).legal:
        print(f"error: {args.team.name} is not legal under {season.season}", file=sys.stderr)
        return 1
    teams = build_teams(team, season, dex)

    all_opps = pools["holdout"] + pools["optimization"]
    try:
        sd = run_showdown(teams, all_opps, season.format, args.games)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    results: dict = {}
    for name, members in teams.items():
        results[name] = {"team": [c.name for c in members]}
        for pool, opps in pools.items():
            ours = evaluate(members, opps, season, dex, args.games, seed_base=EVAL_SEED_BASE)
            per = {}
            sd_wins = 0.0
            for o in opps:
                r = sd["results"][name][o.name]
                w = r["wins"] + 0.5 * r["draws"]
                sd_wins += w
                ours_o = ours.per_opponent[o.name]
                per[o.name] = {"ours": round(ours_o, 4), "showdown": round(w / args.games, 4),
                               "gap": round(w / args.games - ours_o, 4),
                               "showdown_turns": r["turns"], "showdown_capped": r["capped"]}
            n = args.games * len(opps)
            ours_cell = _rate(ours.win_rate * n, n)
            sd_cell = _rate(sd_wins, n)
            results[name][pool] = {"ours": ours_cell, "showdown": sd_cell,
                                   "gap": round(sd_cell["win_rate"] - ours_cell["win_rate"], 4),
                                   "per_opponent": per}

    report = {"season": season.season, "rules_hash": season.rules_hash, "engine_version": ENGINE_VERSION,
              "showdown_sim": f"@pkmn/sim {sd['sim_version']} (gen9customgame, no items, Hardy nature)",
              "snapshot_version": snapshot_version(), "team_file": args.team.name,
              "games_per_opponent": args.games, "seed_base": EVAL_SEED_BASE, "draw": "half a win",
              "name_fixes": sd["name_fixes"], "unknown_names": sd["unknown"],
              "pools": {p: [o.name for o in opps] for p, opps in pools.items()}, "results": results}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1) + "\n")

    print(f"{season.season}: our engine {ENGINE_VERSION} vs Showdown ({report['showdown_sim']}), "
          f"{args.games} games per opponent")
    for name, r in results.items():
        for pool in ("holdout", "optimization"):
            c = r[pool]
            print(f"  {name:<11} {pool:<13} ours {c['ours']['win_rate']:6.1%}   showdown {c['showdown']['win_rate']:6.1%} "
                  f"[{c['showdown']['ci95'][0]:.1%}, {c['showdown']['ci95'][1]:.1%}]   gap {c['gap']:+.1%}")
    print("  ours, held-out per opponent (ours -> showdown):")
    for o, v in results["ours"]["holdout"]["per_opponent"].items():
        print(f"    {o:<22} {v['ours']:.2f} -> {v['showdown']:.2f}  ({v['gap']:+.2f})")
    if sd["unknown"]:
        print(f"  warning: names Showdown did not recognise: {sd['unknown']}")
    print(f"report: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
