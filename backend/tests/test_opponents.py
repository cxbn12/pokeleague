"""The proxy opponent pool: valid movesets, a fixed split with every style on both sides."""

import json

import pytest

from app import db
from app.context import open_rules
from app.rules.validator import Team, validate
from scripts import gen_opponents

SNAPSHOT = db.DEFAULT_DB_PATH
pytestmark = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                reason="snapshot not built")
OPP = db.REPO_ROOT / "opponents"


def files(half):
    return sorted((OPP / half).glob("*.json"))


def test_every_opponent_file_passes_the_check(capsys):
    assert gen_opponents.main(["--check"]) == 0
    assert "24 opponents (18 optimization, 6 holdout), 0 failed" in capsys.readouterr().out


def test_split_has_every_style_on_both_sides():
    styles = {h: {json.loads(f.read_text())["style"] for f in files(h)} for h in ("optimization", "holdout")}
    core = {"fast", "bulky", "balanced", "unrestricted", "s1-legal"}
    assert core <= styles["optimization"] and core <= styles["holdout"]
    assert "random" in styles["optimization"] and "random" not in styles["holdout"]


def test_no_team_is_in_both_halves():
    def key(f):
        return tuple(sorted(e["pokemon"] for e in json.loads(f.read_text())["team"]))
    assert not {key(f) for f in files("optimization")} & {key(f) for f in files("holdout")}


def test_generation_is_deterministic_and_matches_the_committed_files():
    dex, s1 = open_rules(db.REPO_ROOT / "seasons" / "s1.yaml")
    from app.recommender.candidates import candidates
    from app.recommender.scoring import score_candidates
    free = gen_opponents.free_season(s1)
    scored = score_candidates(candidates(free, dex), free, dex)
    a, b = gen_opponents.generate(free, scored), gen_opponents.generate(free, scored)
    assert a == b and len(a) == 20
    for name, data in a.items():
        committed = json.loads((OPP / data["split"] / f"{name}.json").read_text())
        assert committed["team"] == data["team"], name


def test_hand_written_s1_legal_teams_are_s1_legal():
    dex, s1 = open_rules(db.REPO_ROOT / "seasons" / "s1.yaml")
    for f in [OPP / "optimization" / "hand-s1-legal-1.json", OPP / "holdout" / "hand-s1-legal-2.json"]:
        team = Team.model_validate({"season": "S1", "team": json.loads(f.read_text())["team"]})
        assert validate(team, s1, dex).legal, f.name


def test_check_catches_an_unlearnable_move(tmp_path):
    dex, s1 = open_rules(db.REPO_ROOT / "seasons" / "s1.yaml")
    bad = tmp_path / "bad.json"
    team = json.loads((OPP / "holdout" / "hand-s1-legal-2.json").read_text())["team"]
    team[0]["moves"] = ["sucker-punch"]          # Tyranitar cannot learn it in Scarlet/Violet
    bad.write_text(json.dumps({"team": team}))
    assert any("ILLEGAL_MOVE" in e for e in gen_opponents.check_file(bad, s1, dex))
