"""Generate the proxy opponent pool and check every opponent file.

    python -m scripts.gen_opponents            # (re)write the 8 generated teams, then check all 12
    python -m scripts.gen_opponents --check    # only check the committed files

The brief: opponents can be stronger than season entrants and may use Pokémon banned for them.
Pool = 8 styled teams (4 styles x 2) + 4 hand-written, split 6/6 into opponents/optimization/
(the search tunes against these) and opponents/holdout/ (only the final report uses these);
each half gets one team of every style, so the held-out score is not a different kind of test.
The optimisation half also gets 12 seeded random strong teams: with only 6 opponents the search
memorised them (held-out win rate 0.26-0.29 vs 0.36-0.43 with 18; see experiments.md).

Generated styles (from the same scoring code as the recommender, under a "free" season with no
bans and no caps, Scarlet/Violet learnsets, unmodelled moves and harmful abilities skipped):
  fast        top Speed x expected damage
  bulky       top HP x (Def + Sp. Def) / 2, then by score
  balanced    greedy best team score (coverage, few shared weaknesses, physical/special mix)
  unrestricted  2 legendary / mythical / paradox / ultra beast members + 4 top-scored others
The non-unrestricted styles use non-legendary Pokémon with BST >= 470, our stand-in for "fully
evolved" (the snapshot has no evolution data). Variant 2 of a style never reuses variant 1's
species.   random      6 distinct random fully evolved non-legendary Pokémon (optimisation only)
Slot 1 (the lead) is the fastest member. Deterministic: same snapshot, same files.

--check: every opponent's Pokémon, ability and moves must exist and be legal for that Pokémon
under the S1 learnset rules (roster rules such as bans and BST caps do not apply to opponents).
Exit codes: 0 ok, 1 a file failed the check.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from app import db
from app.context import open_rules
from app.recommender.candidates import candidates
from app.recommender.scoring import Scored, greedy_team, score_candidates
from app.rules.config import Season, parse_season
from app.rules.validator import Team, validate

OPP_DIR = db.REPO_ROOT / "opponents"
FULLY_EVOLVED_BST = 470
RANDOM_TEAMS = 12
RANDOM_SEED = 11
# Which half each generated team goes to: variant 1 tunes, variant 2 is held out.
SPLIT = {1: "optimization", 2: "holdout"}
ROSTER_CODES = {"BANNED_CATEGORY", "BANNED_POKEMON", "BANNED_TYPE", "BST_CAP", "TOTAL_BST", "TYPE_LIMIT",
                "MEMBER_BST", "NOT_DEFAULT_FORM", "UNKNOWN_CLASSIFICATION"}


def free_season(s1: Season) -> Season:
    raw = s1.model_dump(mode="json")
    raw["season"] = "OPP"
    raw["bans"] = {"categories": []}
    raw["limits"] = {}
    return parse_season(raw, "opponents (no bans, no caps)")


def _pick(pool: list[Scored], key, used: set[str], n: int = 6) -> list[Scored]:
    out: list[Scored] = []
    for s in sorted(pool, key=lambda s: (key(s), s.name)):
        sp = s.cand.mon.species
        if sp not in used and all(o.cand.mon.species != sp for o in out):
            out.append(s)
        if len(out) == n:
            break
    return out


def _lead_fastest(team: list[Scored]) -> list[Scored]:
    return sorted(team, key=lambda s: (-s.stats.spe, s.name))


def generate(free: Season, scored: list[Scored]) -> dict[str, dict]:
    strong = [s for s in scored if not s.cand.mon.categories and s.cand.mon.bst >= FULLY_EVOLVED_BST]
    special = [s for s in scored if s.cand.mon.categories]
    teams: dict[str, dict] = {}
    used: dict[str, set[str]] = {}

    def add(style: str, variant: int, members: list[Scored], how: str) -> None:
        used.setdefault(style, set()).update(m.cand.mon.species for m in members)
        name = f"gen-{style}-{variant}"
        teams[name] = {"name": name, "style": style, "generated": True, "split": SPLIT[variant],
                       "description": how,
                       "team": [m.cand.as_entry(i + 1) for i, m in enumerate(_lead_fastest(members))]}

    for v in (1, 2):
        add("fast", v, _pick(strong, lambda s: -s.stats.spe * s.offense, used.get("fast", set())),
            "Top Speed x expected damage among fully evolved non-legendary Pokémon.")
        add("bulky", v, _pick(strong, lambda s: (-(s.stats.hp * (s.stats.def_ + s.stats.spd)) // 2000, -s.score),
                              used.get("bulky", set())),
            "Top HP x defences among fully evolved non-legendary Pokémon.")
        pool = [s for s in strong if s.cand.mon.species not in used.get("balanced", set())]
        add("balanced", v, greedy_team(pool, free) or [],
            "Greedy best team score: type coverage, few shared weaknesses, physical/special mix.")
        u = used.get("unrestricted", set())
        two = _pick(special, lambda s: -s.score, u, n=2)
        four = _pick(strong, lambda s: -s.score, u | {m.cand.mon.species for m in two}, n=4)
        add("unrestricted", v, two + four,
            "Two legendary/mythical/paradox/ultra beast members plus four top-scored others.")

    rng = random.Random(RANDOM_SEED)
    for k in range(1, RANDOM_TEAMS + 1):
        pool = list(strong)
        rng.shuffle(pool)
        members = []
        for s in pool:
            if all(m.cand.mon.species != s.cand.mon.species for m in members):
                members.append(s)
            if len(members) == 6:
                break
        name = f"gen-random-{k:02d}"
        teams[name] = {"name": name, "style": "random", "generated": True, "split": "optimization",
                       "description": f"Six random fully evolved non-legendary Pokémon (seed {RANDOM_SEED}, "
                                      f"team {k}); widens the optimisation pool against overfitting.",
                       "team": [m.cand.as_entry(i + 1) for i, m in enumerate(_lead_fastest(members))]}
    return teams


def check_file(path: Path, s1: Season, dex) -> list[str]:
    data = json.loads(path.read_text())
    team = Team.model_validate({"season": s1.season, "team": data["team"]})
    errors = [f"{v.code}: {v.message}" for v in validate(team, s1, dex).violations
              if v.code not in ROSTER_CODES]
    if len(data["team"]) != s1.team.size:
        errors.append(f"team has {len(data['team'])} members, expected {s1.team.size}")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only check the committed opponent files")
    args = ap.parse_args(argv)
    dex, s1 = open_rules(db.REPO_ROOT / "seasons" / "s1.yaml")

    if not args.check:
        free = free_season(s1)
        scored = score_candidates(candidates(free, dex), free, dex)
        for name, data in generate(free, scored).items():
            out = OPP_DIR / data.pop("split") / f"{name}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
            print(f"wrote {out.relative_to(db.REPO_ROOT)}: {', '.join(e['pokemon'] for e in data['team'])}")

    failed = 0
    files = sorted((OPP_DIR / "optimization").glob("*.json")) + sorted((OPP_DIR / "holdout").glob("*.json"))
    for f in files:
        errors = check_file(f, s1, dex)
        status = "ok" if not errors else "FAIL"
        failed += bool(errors)
        print(f"{status:4} {f.relative_to(db.REPO_ROOT)}" + "".join(f"\n       {e}" for e in errors))
    halves = {h: len(list((OPP_DIR / h).glob("*.json"))) for h in ("optimization", "holdout")}
    print(f"{len(files)} opponents ({halves['optimization']} optimization, {halves['holdout']} holdout), "
          f"{failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
