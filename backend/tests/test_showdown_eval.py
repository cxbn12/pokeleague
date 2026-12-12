"""Showdown comparison: runs only where Node and eval/node_modules are installed."""

import json
import shutil

import pytest

from app import db
from scripts import showdown_eval

SNAPSHOT = db.DEFAULT_DB_PATH
ready = (shutil.which("node") is not None and (showdown_eval.EVAL_DIR / "node_modules" / "@pkmn" / "sim").exists()
         and SNAPSHOT.exists() and SNAPSHOT.stat().st_size > 0)
pytestmark = pytest.mark.skipif(not ready, reason="needs Node, `npm ci` in eval/, and the snapshot")


def test_report_compares_both_engines(tmp_path, capsys):
    out = tmp_path / "sd.json"
    assert showdown_eval.main(["--games", "2", "--out", str(out)]) == 0
    r = json.loads(out.read_text())
    assert r["unknown_names"] == [] and r["showdown_sim"].startswith("@pkmn/sim ")
    for team in ("ours", "greedy", "lowest-bst"):
        for pool, n in (("holdout", 6), ("optimization", 18)):
            cell = r["results"][team][pool]
            assert cell["showdown"]["games"] == 2 * n and len(cell["per_opponent"]) == n
            assert cell["gap"] == pytest.approx(cell["showdown"]["win_rate"] - cell["ours"]["win_rate"], abs=1e-3)


def test_showdown_stats_match_ours_at_level_50():
    """The format settings carry over: Garchomp's L50 stats are the same in both engines."""
    import subprocess
    js = ("import {Battle, Teams} from '@pkmn/sim';"
          "const s={hp:0,atk:0,def:0,spa:0,spd:0,spe:0}, i={hp:31,atk:31,def:31,spa:31,spd:31,spe:31};"
          "const t=Teams.pack([{name:'Garchomp',species:'Garchomp',ability:'Rough Skin',moves:['Earthquake'],"
          "level:50,nature:'Hardy',evs:s,ivs:i,item:'',gender:''}]);"
          "const b=new Battle({formatid:'gen9customgame',seed:[1,2,3,4]});"
          "b.setPlayer('p1',{team:t});b.setPlayer('p2',{team:t});b.choose('p1','team 1');b.choose('p2','team 1');"
          "const p=b.p1.active[0];console.log([p.maxhp,...['atk','def','spa','spd','spe'].map(x=>p.getStat(x,true,true))].join(','));")
    out = subprocess.run(["node", "--input-type=module", "-e", js], cwd=showdown_eval.EVAL_DIR,
                         capture_output=True, text=True, check=True).stdout.strip()
    assert out == "183,150,115,100,105,122"
