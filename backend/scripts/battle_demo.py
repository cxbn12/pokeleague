"""Play one seeded battle and print the log and its explanation.

    python -m scripts.battle_demo                       # season1-team.json vs opponents/sample.json, seed 7
    python -m scripts.battle_demo --seed 7 --log full   # every event, including MOVE lines
    python -m scripts.battle_demo --opponent ../opponents/sample.json --team my-team.json --json

The same files, seed and engine version always print the same battle. The trainer team is
checked against its season (a warning is printed if it is illegal, and the battle still runs);
the opponent may use any Pokémon, as the brief allows.
Exit codes: 0 battle played, 2 unreadable file, unknown Pokémon/move, or invalid season file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from app import db
from app.battle.abilities import simulated
from app.battle.engine import ENGINE_VERSION, simulate
from app.battle.events import BattleResult, Event
from app.battle.explain import pretty, pretty_move, summarize
from app.context import open_rules, season_path_for
from app.rules.config import ConfigError
from app.rules.validator import Team, validate

DEFAULT_TEAM = db.REPO_ROOT / "season1-team.json"
DEFAULT_OPPONENT = db.REPO_ROOT / "opponents" / "sample.json"


def _who(side: str | None) -> str:
    return {"p1": "us", "p2": "them"}.get(side or "", "")


def format_event(e: Event) -> str | None:
    """One line per event; None for MOVE lines unless the full log is asked for (the DAMAGE,
    MISS or IMMUNE line after it already names the move)."""
    a, t, m = pretty(e.actor), pretty(e.target), pretty_move(e.move)
    if e.kind == "SEND_OUT":
        return f"{_who(e.side):>4}  sends out {a} ({e.hp_after}/{e.max_hp} HP)"
    if e.kind == "MOVE":
        first = f"  [first: {e.detail.removeprefix('first:')}]" if e.detail else ""
        return f"{_who(e.side):>4}  {a} uses {m}{first}"
    if e.kind == "MISS":
        return f"{_who(e.side):>4}  {a}'s {m} missed {t}"
    if e.kind == "IMMUNE":
        return f"{_who(e.side):>4}  {a}'s {m} had no effect on {t} ({e.detail})"
    if e.kind == "DAMAGE":
        if e.detail == "recoil":
            return f"{_who(e.side):>4}  {a} is hurt by recoil: {e.damage} ({e.hp_after}/{e.max_hp} HP)"
        eff = "" if e.effectiveness in (None, 1.0) else f" x{e.effectiveness:g}"
        crit = " crit" if e.detail == "crit" else ""
        return f"{_who(e.side):>4}  {a}'s {m} hits {t} for {e.damage}{eff}{crit} ({e.hp_after}/{e.max_hp} HP)"
    if e.kind == "STAT":
        change, _, cause = (e.detail or "").partition("; ability:")
        stat, _, change = change.partition(":")
        names = {"atk": "Attack", "def": "Defense", "spa": "Sp. Atk", "spd": "Sp. Def", "spe": "Speed"}
        why = f"{pretty_move(cause)}, {t}" if cause else m
        if change == "blocked":
            return f"{_who(e.side):>4}  {a}'s {pretty_move(cause)} blocks {t}'s Intimidate"
        return f"{_who(e.side):>4}  {a}'s {names.get(stat, stat)} {change} ({why})"
    if e.kind == "FAINT":
        return f"{_who(e.side):>4}  {a} fainted"
    if e.kind == "TURN_CAP":
        return f"      battle ended early: {e.detail}"
    if e.kind == "WIN":
        return "      draw" if e.side is None else f"      winner: {_who(e.side)}"
    return None


def print_log(result: BattleResult, full: bool) -> None:
    turn = None
    for e in result.events:
        if e.kind == "MOVE" and not full:
            continue
        if e.turn != turn:
            turn = e.turn
            print(f"-- turn {turn} --" if turn else "-- start --")
        line = format_event(e)
        if line:
            print(line)


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--team", type=Path, default=DEFAULT_TEAM, help="trainer team JSON (default: season1-team.json)")
    ap.add_argument("--opponent", type=Path, default=DEFAULT_OPPONENT, help="opponent team JSON")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--season", type=Path, help="season YAML (default: from the team's season field)")
    ap.add_argument("--snapshot", type=Path, help="snapshot SQLite file")
    ap.add_argument("--log", choices=["short", "full", "none"], default="short",
                    help="short: no MOVE lines; full: every event; none: summary only")
    ap.add_argument("--json", action="store_true", help="print the BattleResult as JSON instead")
    args = ap.parse_args(argv)

    try:
        team_raw, opp_raw = _load(args.team), _load(args.opponent)
        team = Team.model_validate(team_raw)
    except (OSError, json.JSONDecodeError, ValidationError) as e:
        print(f"error: cannot read team files: {e}", file=sys.stderr)
        return 2
    try:
        dex, season = open_rules(args.season or season_path_for(team.season), args.snapshot)
    except (ConfigError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    check = validate(team, season, dex)
    entries = [m.model_dump() for m in team.team]
    try:
        result = simulate(entries, opp_raw["team"], dex, season.format, seed=args.seed)
    except (ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    summarize(result)

    if args.json:
        print(json.dumps(result.to_dict(), indent=1, ensure_ascii=False))
        return 0

    names = lambda es: ", ".join(pretty(e["pokemon"]) for e in es)  # noqa: E731
    print(f"us:   {args.team.name} [{names(entries)}]")
    print(f"them: {opp_raw.get('name', args.opponent.name)} [{names(opp_raw['team'])}]")
    print(f"seed {result.seed}, engine {ENGINE_VERSION}, level {season.format.level}, season {season.season}")
    if not check.legal:
        print(f"warning: our team is not legal in {season.season} "
              f"({', '.join(v.code for v in check.violations)}); playing anyway")
    ignored = sorted({f"{e.get('ability')} ({pretty(e['pokemon'])})" for e in entries + opp_raw["team"]
                      if e.get("ability") and not simulated(e["ability"])})
    if ignored:
        print(f"abilities not simulated: {', '.join(ignored)}")
    if args.log != "none":
        print()
        print_log(result, full=args.log == "full")
    print("\nSummary")
    for line in result.summary:
        print(f"  - {line['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
