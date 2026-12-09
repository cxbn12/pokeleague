"""Candidates (member filters, ability, moves), lowest-BST feasibility, and the export / validate CLIs."""

import json

import pytest

from app import db
from app.rules.config import load_season, parse_season
from app.recommender.candidates import candidates, pick_moves, usable_attacks
from app.recommender.feasibility import first_legal_team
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
    assert moves[0] == "outrage"                       # 120 power dragon STAB
    assert "earthquake" in moves                       # ground STAB
    assert len({dex.moves[m].type for m in moves}) == 4  # one per type first
    assert "swords-dance" not in moves and "protect" not in moves


def test_unmodelled_and_banned_moves_skipped(dex):
    m = dex.mon("dragon")
    attacks = {a.name for a in usable_attacks(m, season_with(bans={"moves": ["outrage"]}), dex)}
    assert "outrage" not in attacks and "earthquake" in attacks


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


def test_type_limit_needs_backtracking(dex):
    s = season_with(limits={"max_per_type": 2})
    with pytest.raises(NotImplementedError):
        first_legal_team(candidates(s, dex), s, dex)


# ---------------------------------------------------------------- CLIs on the real snapshot

SNAPSHOT = db.DEFAULT_DB_PATH
needs_snapshot = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                    reason="snapshot not built")


@needs_snapshot
def test_export_then_validate_round_trip(tmp_path, capsys):
    out = tmp_path / "team.json"
    assert export_team.main(["--out", str(out)]) == 0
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
    assert export_team.main(["--season", str(season_file), "--out", str(out)]) == 0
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
