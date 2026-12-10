"""Block 2 end to end: the battle demo CLI (Checkpoint 2: `battle_demo --seed 7` is reproducible).

The detailed mechanics are tested in test_stats, test_damage, test_engine, test_policy,
test_events and test_explain; this file checks the pieces work together from the files on disk.
"""

import json

import pytest

from app import db
from app.rules.validator import Team, validate
from app.context import open_rules
from scripts import battle_demo

SNAPSHOT = db.DEFAULT_DB_PATH
pytestmark = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                reason="snapshot not built")
SAMPLE = db.REPO_ROOT / "opponents" / "sample.json"


def run(capsys, *args):
    code = battle_demo.main(list(args))
    return code, capsys.readouterr()


def test_seed_7_is_reproducible(capsys):
    code1, out1 = run(capsys, "--seed", "7", "--log", "full")
    code2, out2 = run(capsys, "--seed", "7", "--log", "full")
    assert code1 == code2 == 0 and out1.out == out2.out
    assert "seed 7" in out1.out and "Summary" in out1.out and "winner:" in out1.out


def test_json_output_is_a_complete_result(capsys):
    code, out = run(capsys, "--seed", "7", "--json")
    data = json.loads(out.out)
    assert code == 0 and data["seed"] == 7 and data["winner"] in ("p1", "p2", None)
    assert data["summary"][0]["kind"] == "outcome" and data["events"][-1]["kind"] == "WIN"
    loser = {"p1": "p2", "p2": "p1"}.get(data["winner"])
    if loser and not any(e["kind"] == "TURN_CAP" for e in data["events"]):
        assert sum(e["kind"] == "FAINT" and e["side"] == loser for e in data["events"]) == 6


def test_sample_opponent_mirror_and_unsimulated_abilities_listed(capsys, tmp_path):
    # The sample opponent as our team too (it is not S1-legal: Garchomp etc. break BST caps)
    team = tmp_path / "team.json"
    team.write_text(json.dumps({"season": "S1", "team": json.loads(SAMPLE.read_text())["team"]}))
    code, out = run(capsys, "--team", str(team), "--seed", "3", "--log", "none")
    assert code == 0
    warning = next(l for l in out.out.splitlines() if l.startswith("warning:"))
    assert "not legal in S1" in warning and "BST_CAP" in warning and warning.endswith("playing anyway")
    assert "huge-power (Azumarill)" in out.out and "levitate" not in out.out.split("abilities not simulated")[1].split("\n")[0]


def test_sample_opponent_is_learnset_legal():
    # Opponents may break roster rules, but the sample should still be a real moveset.
    dex, season = open_rules(db.REPO_ROOT / "seasons" / "s1.yaml")
    team = Team.model_validate({"season": "S1", "team": json.loads(SAMPLE.read_text())["team"]})
    codes = {v.code for v in validate(team, season, dex).violations}
    assert codes <= {"BST_CAP", "NOT_DEFAULT_FORM"}, codes   # Rotom-Wash is a form


def test_bad_inputs_exit_2(capsys, tmp_path):
    assert run(capsys, "--team", str(tmp_path / "missing.json"))[0] == 2
    bad = tmp_path / "opp.json"
    bad.write_text(json.dumps({"team": [{"slot": 1, "pokemon": "missingno", "ability": None, "moves": ["tackle"]}]}))
    code, out = run(capsys, "--opponent", str(bad))
    assert code == 2 and "unknown Pokémon" in out.err
