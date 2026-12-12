"""Candidates (member filters, ability, moves), lowest-BST feasibility, and the export / validate CLIs."""

import json

import pytest

from app import db
from app.rules.config import load_season, parse_season
from app.recommender.candidates import candidates, pick_moves, usable_attacks
from app.recommender.feasibility import first_legal_team, to_team
from app.rules.validator import validate
from scripts import export_team, validate_team
from tests import factory
from tests.factory import mon

S1 = load_season(db.REPO_ROOT / "seasons" / "s1.yaml")
ATTACKS = ["earthquake", "outrage", "fire-fang", "stone-edge", "thunderbolt", "tackle"]


def season_with(**overrides):
    raw = S1.model_dump()
    for section, values in overrides.items():
        raw[section] = {**raw[section], **values}
    return parse_season(raw)


@pytest.fixture
def dex(tmp_path):
    mons = [mon(f"m{b}", b) for b in (300, 310, 320, 330, 340, 350, 460, 520, 600)] + [
        mon("legend", 200, legendary=True),               # lowest BST but banned
        mon("form", 205, species="m300", is_default=False),  # non-default form
        mon("mystery", 210, unknown=True),
        mon("statusonly", 215, moves=["swords-dance", "protect"]),
        mon("hidden-first", 400, abilities=("chlorophyll", "solar-power")),
        mon("dragon", 420, types=("dragon", "ground"), moves=ATTACKS),
    ]
    return factory.build(tmp_path, mons)


# ---------------------------------------------------------------- candidates

def test_member_filters(dex):
    names = {c.name for c in candidates(S1, dex)}
    assert {"legend", "form", "mystery", "statusonly"}.isdisjoint(names)
    assert {"m300", "m600", "dragon"} <= names


def test_ability_is_first_regular_unless_banned(dex):
    by = {c.name: c for c in candidates(S1, dex)}
    assert by["hidden-first"].ability == "chlorophyll"
    banned = {c.name: c for c in candidates(season_with(bans={"abilities": ["chlorophyll"]}), dex)}
    assert banned["hidden-first"].ability == "solar-power"


def test_moves_prefer_stab_and_coverage(dex):
    by = {c.name: c for c in candidates(S1, dex)}
    moves = by["dragon"].moves
    assert len(moves) == 4
    assert moves[0] == "earthquake"                    # ground STAB
    assert "outrage" not in moves                      # lock-in move: not modelled, never picked
    assert len({dex.moves[m].type for m in moves}) == 4  # one per type first
    assert "swords-dance" not in moves and "protect" not in moves


def test_unmodelled_and_banned_moves_skipped(dex):
    m = dex.mon("dragon")
    attacks = {a.name for a in usable_attacks(m, season_with(bans={"moves": ["earthquake"]}), dex)}
    assert "earthquake" not in attacks and "stone-edge" in attacks     # banned
    assert "outrage" not in attacks                                      # unmodelled (lock-in)


def test_pick_moves_fills_with_same_type_when_short(dex):
    m = dex.mon("dragon")
    picked = pick_moves(m, [dex.moves["earthquake"], dex.moves["tackle"]], 4)
    assert set(picked) == {"earthquake", "tackle"}


# ---------------------------------------------------------------- feasibility

def test_lowest_bst_six_is_legal(dex):
    r = first_legal_team(candidates(S1, dex), S1, dex)
    assert r.status == "ok" and r.method == "lowest-bst"
    assert [c.name for c in r.members] == ["m300", "m310", "m320", "m330", "m340", "m350"]
    assert validate(r.team, S1, dex).legal


def test_infeasible_when_lowest_six_break_a_cap(dex):
    s = season_with(limits={"bst_caps": [{"gt": 330, "max": 1}]})  # 340 and 350 are both over 330
    r = first_legal_team(candidates(s, dex), s, dex)
    assert r.status == "infeasible" and "lowest-BST" in r.reason


def test_infeasible_when_too_few_eligible(dex):
    s = season_with(limits={"member_bst": {"min": 450, "max": None}})
    r = first_legal_team(candidates(s, dex), s, dex)
    assert r.status == "infeasible" and "eligible species" in r.reason


def test_total_bst_max_uses_fast_path(dex):
    s = season_with(limits={"total_bst_max": 1949})  # lowest six sum to 1950
    assert first_legal_team(candidates(s, dex), s, dex).status == "infeasible"


def test_type_limit_uses_backtracking(dex):
    # every fixture Pokémon is Normal-type, so at most 2 per type cannot fill 6 slots
    s = season_with(limits={"max_per_type": 2})
    r = first_legal_team(candidates(s, dex), s, dex)
    assert r.status == "infeasible" and r.method == "backtracking"
    s6 = season_with(limits={"max_per_type": 6})
    r6 = first_legal_team(candidates(s6, dex), s6, dex)
    assert r6.status == "ok" and r6.method == "backtracking" and validate(r6.team, s6, dex).legal


# ---------------------------------------------------------------- backtracking

def typed_dex(tmp_path, spec):
    """spec: [(name, bst, types)]"""
    tmp_path.mkdir(parents=True, exist_ok=True)
    return factory.build(tmp_path, [mon(n, b, t) for n, b, t in spec])


def test_backtracking_skips_lowest_bst_members_that_share_a_type(tmp_path):
    spec = [("a", 300, ("bug",)), ("b", 301, ("bug",)), ("c", 302, ("fire",)), ("d", 303, ("water",)),
            ("e", 304, ("grass",)), ("f", 305, ("ice",)), ("g", 306, ("rock",))]
    d = typed_dex(tmp_path, spec)
    s = season_with(limits={"max_per_type": 1})
    r = first_legal_team(candidates(s, d), s, d)
    assert r.status == "ok" and [c.name for c in r.members] == ["a", "c", "d", "e", "f", "g"]


def test_backtracking_proves_infeasible_by_type_room(tmp_path):
    # Only 5 distinct types among all candidates and 1 per type: 6 members cannot fit
    spec = [(f"m{i}", 300 + i, (t,)) for i, t in enumerate(["bug", "fire", "water", "grass", "ice"] * 3)]
    d = typed_dex(tmp_path, spec)
    s = season_with(limits={"max_per_type": 1})
    r = first_legal_team(candidates(s, d), s, d)
    assert r.status == "infeasible" and r.method == "backtracking" and "no legal team exists" in r.reason


def test_backtracking_combines_type_limit_with_caps_and_total(tmp_path):
    # Only two low-BST types (bug, steel), so four members must come from the >450 group,
    # which the S1 cap allows exactly (>450 max 4); the cheapest such team sums to 2530.
    spec = [("lo1", 300, ("bug",)), ("lo2", 310, ("bug",)), ("lo3", 320, ("bug",)), ("lo4", 330, ("steel",)),
            ("x1", 460, ("fire",)), ("x2", 470, ("water",)), ("x3", 480, ("grass",)),
            ("x4", 490, ("ice",)), ("x5", 560, ("rock",)), ("x6", 600, ("dragon",))]
    d = typed_dex(tmp_path, spec)
    s = season_with(limits={"max_per_type": 1})
    r = first_legal_team(candidates(s, d), s, d)
    assert r.status == "ok" and validate(r.team, s, d).legal
    assert sorted(c.name for c in r.members) == ["lo1", "lo4", "x1", "x2", "x3", "x4"]
    s2 = season_with(limits={"max_per_type": 1, "total_bst_max": 2529})
    assert first_legal_team(candidates(s2, d), s2, d).status == "infeasible"


def test_backtracking_agrees_with_brute_force(tmp_path):
    import itertools
    import random
    rng = random.Random(5)
    types = ["bug", "fire", "water", "grass", "ice", "rock", "dragon", "steel"]
    for trial in range(25):
        spec = [(f"t{trial}m{i}", rng.randrange(250, 620, 10),
                 tuple(rng.sample(types, rng.choice([1, 2])))) for i in range(11)]
        d = typed_dex(tmp_path / str(trial), spec)
        s = season_with(limits={"max_per_type": rng.choice([1, 2]),
                                "total_bst_max": rng.choice([None, 2400, 2700])})
        cands = candidates(s, d)
        brute = any(validate(to_team(s, list(combo)), s, d).legal
                    for combo in itertools.combinations(cands, 6))
        r = first_legal_team(cands, s, d)
        assert (r.status == "ok") == brute, (trial, r.status, r.reason)


def test_backtracking_reports_timeout_not_infeasible(tmp_path):
    from app.recommender.deadline import Deadline
    from app.recommender.feasibility import backtrack_team
    clock = iter(range(0, 10**6, 10)).__next__           # every reading is 10 s later
    spec = [(f"m{i}", 300 + i, (t,)) for i, t in enumerate(["bug", "fire", "water", "grass", "ice", "rock"] * 3)]
    d = typed_dex(tmp_path, spec)
    s = season_with(limits={"max_per_type": 1})
    r = backtrack_team(candidates(s, d), s, d, Deadline(total=5, clock=clock), check_every=1)
    assert r.status == "timeout_no_legal_team" and r.team is None


# ---------------------------------------------------------------- CLIs on the real snapshot

SNAPSHOT = db.DEFAULT_DB_PATH
needs_snapshot = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                    reason="snapshot not built")


@needs_snapshot
def test_export_then_validate_round_trip(tmp_path, capsys):
    out = tmp_path / "team.json"
    assert export_team.main(["--out", str(out), "--max-evals", "3"]) == 0
    data = json.loads(out.read_text())
    assert data["season"] == "S1" and [e["slot"] for e in data["team"]] == [1, 2, 3, 4, 5, 6]
    assert all(set(e) == {"slot", "pokemon", "ability", "moves"} for e in data["team"])
    assert validate_team.main([str(out)]) == 0


@needs_snapshot
def test_rehearsal_cap_zero_still_exports(tmp_path):
    """Review rehearsal: BST > 550 cap lowered to 0 -> still a legal team, nobody above 550."""
    raw = S1.model_dump(mode="json")
    raw["season"] = "S2"
    raw["limits"]["bst_caps"][0]["max"] = 0
    season_file = tmp_path / "s2-live.yaml"
    season_file.write_text(json.dumps(raw))  # JSON is valid YAML
    out = tmp_path / "season2-team.json"
    assert export_team.main(["--season", str(season_file), "--out", str(out), "--max-evals", "3"]) == 0
    assert validate_team.main([str(out), "--season", str(season_file)]) == 0


@needs_snapshot
def test_validate_cli_rejects_illegal_team(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"season": "S1", "team": [
        {"slot": 1, "pokemon": "mewtwo", "ability": "pressure", "moves": ["psychic"]}]}))
    assert validate_team.main([str(bad)]) == 1


@needs_snapshot
def test_export_rejects_bad_season_file(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("season: S9\nbans: {moves: [earthquak]}\nlimits: {}\n")
    assert export_team.main(["--season", str(bad), "--out", str(tmp_path / "x.json")]) == 2
    assert not (tmp_path / "x.json").exists()


# ---------------------------------------------------------------- Season 2 rehearsal files

@needs_snapshot
def test_s2_typecap_needs_and_gets_backtracking():
    from app.context import open_rules
    d, s = open_rules(db.REPO_ROOT / "seasons" / "s2-typecap.yaml")
    r = first_legal_team(candidates(s, d), s, d)
    assert r.status == "ok" and r.method == "backtracking" and validate(r.team, s, d).legal
    types = [t for c in r.members for t in c.mon.types]
    assert len(types) == len(set(types))


@needs_snapshot
def test_s2_infeasible_is_proven_infeasible():
    from app.context import open_rules
    d, s = open_rules(db.REPO_ROOT / "seasons" / "s2-infeasible.yaml")
    r = first_legal_team(candidates(s, d), s, d)
    assert r.status == "infeasible" and r.team is None
