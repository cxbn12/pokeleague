"""Rehearsal seasons and the bench script (short budget, so it runs in seconds)."""

import json

import pytest

from app import db
from app.context import open_rules
from scripts import bench_season

SNAPSHOT = db.DEFAULT_DB_PATH
pytestmark = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                reason="snapshot not built")


@pytest.mark.parametrize("name", bench_season.DEFAULT_SEASONS)
def test_rehearsal_seasons_load(name):
    dex, season = open_rules(bench_season.SEASONS_DIR / f"{name}.yaml")
    assert season.season in ("S1", "S2")


def test_live_change_rejects_the_s1_team_only_for_the_cap():
    live = bench_season.live_change_check(bench_season.SEASONS_DIR / "s2-cap0.yaml")
    assert not live["legal"]
    assert [v.split(":")[0] for v in live["violations"]] == ["BST_CAP"]


def test_bench_reports_each_season(tmp_path):
    seasons = [bench_season.SEASONS_DIR / f"{s}.yaml" for s in ("s2-cap0", "s2-infeasible")]
    out, raw = tmp_path / "bench.md", tmp_path / "bench.json"
    code = bench_season.main(["--seasons", *map(str, seasons), "--budget", "0",
                              "--out", str(out), "--json", str(raw)])
    assert code == 0
    rows = {r["season"]: r for r in json.loads(raw.read_text())["rows"]}
    assert rows["s2-cap0"]["status"] == "ok" and rows["s2-cap0"]["legal"]
    assert rows["s2-infeasible"]["status"] == "infeasible" and rows["s2-infeasible"]["as_expected"]
    text = out.read_text()
    assert "| s2-cap0 | legal" in text and "Live-change rehearsal" in text
