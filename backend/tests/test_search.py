"""The recommender end to end: always legal, deadline-bound, reproducible, and it improves."""

import json
import time
from pathlib import Path

import pytest

from app import db
from app.context import open_rules
from app.recommender.deadline import Deadline
from app.recommender.search import Opponent, evaluate, load_opponents, recommend
from app.rules.config import parse_season
from app.rules.validator import validate

SNAPSHOT = db.DEFAULT_DB_PATH
pytestmark = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                reason="snapshot not built")
SEASONS = db.REPO_ROOT / "seasons"


@pytest.fixture(scope="module")
def s1():
    return open_rules(SEASONS / "s1.yaml")


def opp(name, *members):
    return Opponent(name, [{"slot": i, "pokemon": p, "ability": a, "moves": mv}
                           for i, (p, a, mv) in enumerate(members, start=1)])


SAMPLE = load_opponents([db.REPO_ROOT / "opponents" / "sample.json"])[0]
BULKY = opp("bulky", ("blissey", "natural-cure", ["seismic-toss", "hyper-voice"]),
            ("corviknight", "pressure", ["brave-bird", "iron-head"]),
            ("toxapex", "regenerator", ["liquidation", "poison-jab"]),
            ("garganacl", "purifying-salt", ["stone-edge", "earthquake"]),
            ("skeledirge", "unaware", ["torch-song", "shadow-ball"]),
            ("dondozo", "unaware", ["wave-crash", "body-slam"]))
OPPONENTS = [SAMPLE, BULKY]


def test_opponent_files_load(tmp_path):
    (tmp_path / "b.json").write_text(json.dumps({"name": "bee", "style": "fast", "team": SAMPLE.team}))
    (tmp_path / "a.json").write_text(json.dumps({"team": SAMPLE.team}))
    loaded = load_opponents([tmp_path])
    assert [o.name for o in loaded] == ["a", "bee"] and loaded[1].style == "fast"   # sorted by file


def test_evaluation_uses_common_seeds(s1):
    dex, season = s1
    rec = recommend(season, dex, [], Deadline(30))
    a = evaluate(rec.members, OPPONENTS, season, dex, m=4)
    b = evaluate(rec.members, OPPONENTS, season, dex, m=4)
    assert a == b and a.games == 8 and set(a.per_opponent) == {"sample-balanced", "bulky"}


def test_recommendation_is_legal_and_improves(s1):
    dex, season = s1
    rec = recommend(season, dex, OPPONENTS, Deadline(60), max_evals=40)
    assert rec.status == "ok" and rec.validation.legal and validate(rec.team, season, dex).legal
    assert rec.evaluation.fitness >= rec.start_fitness
    assert rec.evals <= 41 and rec.battles > 0
    assert set(rec.timings["stages"]) >= {"candidates", "feasibility", "scoring", "search", "final_check"}


def test_same_seed_same_team(s1):
    dex, season = s1
    a = recommend(season, dex, OPPONENTS, Deadline(60), max_evals=25, seed=3)
    b = recommend(season, dex, OPPONENTS, Deadline(60), max_evals=25, seed=3)
    assert [c.name for c in a.members] == [c.name for c in b.members] and a.accepted == b.accepted


def test_deadline_3s_returns_a_legal_team_within_4s(s1):
    dex, season = s1
    t = time.perf_counter()
    rec = recommend(season, dex, OPPONENTS, Deadline(3))
    assert time.perf_counter() - t < 4
    assert rec.status == "ok" and validate(rec.team, season, dex).legal


def test_without_opponents_returns_the_scored_team(s1):
    dex, season = s1
    rec = recommend(season, dex, [], Deadline(30))
    assert rec.status == "ok" and rec.method == "greedy" and rec.evaluation is None
    assert "no opponents" in rec.reason


@pytest.mark.parametrize("name", ["s2-typecap", "s2-infeasible"])
def test_rehearsal_seasons(name):
    dex, season = open_rules(SEASONS / f"{name}.yaml")
    rec = recommend(season, dex, OPPONENTS, Deadline(20), max_evals=20)
    if name == "s2-infeasible":
        assert rec.status == "infeasible" and rec.team is None
    else:
        assert rec.status == "ok" and validate(rec.team, season, dex).legal
        types = [t for c in rec.members for t in c.mon.types]
        assert len(types) == len(set(types))                  # the search kept the type limit


def test_cap_zero_rehearsal_keeps_everyone_at_or_below_550(s1):
    dex, s1_season = s1
    raw = s1_season.model_dump(mode="json")
    raw["season"] = "S2"
    raw["limits"]["bst_caps"][0]["max"] = 0
    season = parse_season(raw, "cap0")
    rec = recommend(season, dex, OPPONENTS, Deadline(20), max_evals=20)
    assert rec.status == "ok" and all(c.mon.bst <= 550 for c in rec.members)
    assert validate(rec.team, season, dex).legal


def test_export_to_stdout_keeps_stdout_pure_json(capsys):
    """`--out -` (used from the container): only the team JSON on stdout, progress on stderr."""
    from scripts import export_team
    assert export_team.main(["--budget", "0", "--out", "-"]) == 0
    out, err = capsys.readouterr()
    team = json.loads(out)
    assert team["season"] == "S1" and len(team["team"]) == 6
    assert "legal team via" in err
