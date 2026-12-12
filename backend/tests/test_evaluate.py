"""Evaluation report: Wilson intervals, fresh seeds, baselines, illegal teams refused."""

import json

import pytest

from app import db
from scripts import evaluate

SNAPSHOT = db.DEFAULT_DB_PATH
needs_snapshot = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                    reason="snapshot not built")


def test_wilson_interval():
    lo, hi = evaluate.wilson(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-4) and hi == pytest.approx(0.5962, abs=1e-4)
    assert evaluate.wilson(0, 100)[0] == 0 and evaluate.wilson(0, 100)[1] == pytest.approx(0.0370, abs=1e-4)
    assert evaluate.wilson(100, 100)[1] == 1 and evaluate.wilson(0, 0) == (0.0, 1.0)


def test_evaluation_seeds_are_outside_the_search_range():
    assert evaluate.EVAL_SEED_BASE >= 1000 * 100     # search seeds are 1000 x opponent + game < 64


@needs_snapshot
def test_cli_writes_a_report(tmp_path, capsys):
    out = tmp_path / "eval.json"
    assert evaluate.main(["--games", "2", "--out", str(out)]) == 0
    r = json.loads(out.read_text())
    assert set(r["results"]) == {"ours", "greedy", "lowest-bst"}
    assert len(r["pools"]["holdout"]) == 6 and len(r["pools"]["optimization"]) == 18
    h = r["results"]["ours"]["holdout"]
    assert h["games"] == 12 and h["ci95"][0] <= h["win_rate"] <= h["ci95"][1]
    assert set(h["per_opponent"]) == set(r["pools"]["holdout"])


@needs_snapshot
def test_cli_refuses_an_illegal_team(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"season": "S1", "team": [
        {"slot": i, "pokemon": p, "ability": "pressure", "moves": ["tackle"]}
        for i, p in enumerate(["mewtwo", "garchomp", "dragonite", "tyranitar", "salamence", "metagross"], 1)]}))
    assert evaluate.main(["--team", str(bad), "--games", "1", "--out", str(tmp_path / "x.json")]) == 1
    assert not (tmp_path / "x.json").exists()
