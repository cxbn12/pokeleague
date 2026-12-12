"""HTTP API: every route through FastAPI's TestClient, against the real snapshot."""

import json
import os
import shutil
import time
from concurrent.futures import Future, ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import db
from app.api.main import create_app
from app.api.state import AppState
from app.jobs import Busy, LeagueRuns, _init_worker
from app.rules.validator import Team, validate

SNAPSHOT = db.DEFAULT_DB_PATH
pytestmark = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                reason="snapshot not built")
S1_TEAM = json.loads((db.REPO_ROOT / "season1-team.json").read_text())


def thread_runs(**kw) -> LeagueRuns:
    """Same job logic, but a thread pool, so tests do not spawn processes."""
    pool = ThreadPoolExecutor(2, initializer=_init_worker, initargs=(str(SNAPSHOT),))
    return LeagueRuns(SNAPSHOT, executor=pool, **kw)


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(runs=thread_runs())) as c:
        yield c


def wait_done(client, job_id, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/league-runs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("league run did not finish")


# ---------------------------------------------------------------- browse
def test_health(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["current_season"] == "s1" and "s2-cap0" in h["seasons"]


def test_search_faster_eligible_ground_type(client):
    r = client.get("/api/pokemon", params={"type": "ground", "min_speed": 90, "eligible": "true", "sort": "speed"})
    body = r.json()
    assert r.status_code == 200 and body["total"] > 0
    for p in body["items"]:
        assert "ground" in p["types"] and p["stats"]["spe"] >= 90 and p["eligible"]
    speeds = [p["stats"]["spe"] for p in body["items"]]
    assert speeds == sorted(speeds, reverse=True)


def test_search_name_prefix_and_learnset(client):
    assert client.get("/api/pokemon", params={"q": "gar"}).json()["items"][0]["name"] == "garchomp"
    eq = client.get("/api/pokemon", params={"move": "earthquake", "q": "garchomp"}).json()
    assert [p["name"] for p in eq["items"]] == ["garchomp"]
    assert client.get("/api/pokemon", params={"move": "earthquake", "q": "pikachu"}).json()["total"] == 0


def test_search_ineligible_filter_explains(client):
    out = client.get("/api/pokemon", params={"eligible": "false", "q": "koraidon"}).json()["items"]
    assert out and not out[0]["eligible"] and "banned: legendary" in out[0]["ineligible_reasons"]


def test_detail(client):
    d = client.get("/api/pokemon/garchomp").json()
    assert d["bst"] == 600 and d["types"] == ["dragon", "ground"] and d["eligible"]
    assert {"name": "rough-skin", "hidden": True, "banned": False} in d["abilities"]
    assert any(m["name"] == "earthquake" for m in d["moves"]) and d["weaknesses"]["ice"] == 4
    assert client.get("/api/pokemon/not-a-pokemon").status_code == 404


def test_related_like_garchomp_but_faster(client):
    body = client.get("/api/pokemon/garchomp/related", params={"but": ["faster", "eligible"]}).json()
    assert body["items"]
    for p in body["items"]:
        assert p["stats"]["spe"] > 102 and p["eligible"] and p["name"] != "garchomp"
        assert "Speed" in p["reason"]
    scores = [p["score"] for p in body["items"]]
    assert scores == sorted(scores, reverse=True)
    assert client.get("/api/pokemon/garchomp/related", params={"but": "taller"}).status_code == 422


def test_default_set_is_legal_for_the_slot(client):
    st = client.app.state.pl
    for name in ("garchomp", "dugtrio", "pawmot"):
        d = client.get(f"/api/pokemon/{name}/default-set").json()
        mon = st.dex.mon(name)
        assert d["ability"] in mon.abilities and 1 <= len(d["moves"]) <= 4
        assert set(d["moves"]) <= st.dex.learnable(mon, st.seasons.get("s1").learnset)
    nod = client.get("/api/pokemon/garchomp/default-set", params={"season": "s2-nodragon"}).json()
    assert "earthquake" not in nod["moves"]          # banned move in that season


# ---------------------------------------------------------------- rules
def test_validate_matches_the_validator(client):
    st = client.app.state.pl
    for sid, team in (("s1", S1_TEAM), ("s2-cap0", {**S1_TEAM, "season": "S2"})):
        api = client.post("/api/teams/validate", json={"team": team, "season_id": sid}).json()
        direct = validate(Team.model_validate(team), st.seasons.get(sid), st.dex).model_dump()
        assert {k: api[k] for k in direct} == direct
    cap0 = client.post("/api/teams/validate", json={"team": {**S1_TEAM, "season": "S2"}, "season_id": "s2-cap0"}).json()
    assert not cap0["legal"] and [v["code"] for v in cap0["violations"]] == ["BST_CAP"]


def test_validate_partial_team_reports_caps(client):
    two = {"season": "S1", "team": S1_TEAM["team"][:2]}
    r = client.post("/api/teams/validate", json={"team": two}).json()
    assert not r["legal"] and r["violations"][0]["code"] == "TEAM_SIZE" and len(r["cap_counts"]) == 3


def test_unknown_season(client):
    assert client.post("/api/teams/validate", json={"team": S1_TEAM, "season_id": "s9"}).status_code == 404
    assert client.get("/api/seasons/s9").status_code == 404
    assert client.get("/api/seasons").json()["current"] == "s1"


def test_season_file_edits_apply_without_restart(tmp_path):
    shutil.copy(db.REPO_ROOT / "seasons" / "s1.yaml", tmp_path / "s1.yaml")
    with TestClient(create_app(AppState(seasons_dir=tmp_path), thread_runs())) as c:
        assert c.post("/api/teams/validate", json={"team": S1_TEAM}).json()["legal"]
        path = tmp_path / "s1.yaml"
        path.write_text(path.read_text().replace("{gt: 550, max: 1}", "{gt: 550, max: 0}"))
        stat = path.stat()
        os.utime(path, (stat.st_atime, stat.st_mtime + 5))   # make sure the mtime moves
        r = c.post("/api/teams/validate", json={"team": S1_TEAM}).json()
        assert not r["legal"] and r["violations"][0]["code"] == "BST_CAP"


def test_seasons_fall_back_to_a_second_folder(tmp_path, monkeypatch):
    """Compose mounts the repo's seasons/ over a live folder; if the host folder cannot be
    mounted it is empty, and the copy in the image must still serve every season."""
    live, builtin = tmp_path / "live", db.REPO_ROOT / "seasons"
    live.mkdir()
    monkeypatch.setenv("POKELEAGUE_SEASONS_DIR", f"{live}{os.pathsep}{builtin}")
    st = AppState()
    assert "s1" in st.seasons.ids() and st.seasons.get("s1").season == "S1"
    (live / "s1.yaml").write_text((builtin / "s1.yaml").read_text().replace("{gt: 550, max: 1}", "{gt: 550, max: 0}"))
    (live / "s2-live.yaml").write_text((builtin / "s2-cap0.yaml").read_text())
    assert st.seasons.get("s1").limits.bst_caps[0].max == 0      # the live folder wins
    assert "s2-live" in st.seasons.ids()


def test_species_name_finds_the_default_form(client):
    """/pokemon/mimikyu used to 404: the default form is named mimikyu-disguised."""
    r = client.get("/api/pokemon/mimikyu")
    assert r.status_code == 200 and r.json()["name"] == "mimikyu-disguised"
    assert client.get("/api/pokemon/Aegislash").json()["name"] == "aegislash-shield"
    assert client.get("/api/pokemon/mimikyu/related").status_code == 200
    assert client.get("/api/pokemon/mimikyu/default-set").json()["pokemon"] == "mimikyu-disguised"
    # an exact form name still wins, and unknown names still 404
    assert client.get("/api/pokemon/mimikyu-busted").json()["name"] == "mimikyu-busted"
    assert client.get("/api/pokemon/notamon").status_code == 404


# ---------------------------------------------------------------- recommend
def test_recommend_serves_the_precomputed_export(client):
    r = client.post("/api/recommend", json={}).json()
    assert r["source"] == "precomputed" and r["team"] == S1_TEAM and r["validation"]["legal"]


def test_recommend_under_new_rules(client):
    body = {"season_id": "s2-cap0", "budget_s": 3, "max_evals": 3}
    r = client.post("/api/recommend", json=body).json()
    assert r["status"] == "ok" and r["source"] == "search" and r["validation"]["legal"]
    assert r["validation"]["cap_counts"][0] == {**r["validation"]["cap_counts"][0], "gt": 550, "count": 0}
    assert len(r["team"]["team"]) == 6 and r["runtime_s"] < 10
    assert client.post("/api/recommend", json=body).json()["source"] == "cache"


def test_recommend_infeasible_and_busy(client):
    r = client.post("/api/recommend", json={"season_id": "s2-infeasible", "budget_s": 2}).json()
    assert r["status"] == "infeasible" and r["team"] is None
    lock = client.app.state.rec_lock
    lock.acquire()
    try:
        assert client.post("/api/recommend", json={"season_id": "s2-tight", "fresh": True}).status_code == 429
    finally:
        lock.release()


# ---------------------------------------------------------------- battle
def test_battle_is_reproducible_and_explained(client):
    body = {"team": S1_TEAM, "opponent_id": "holdout/gen-bulky-2", "seed": 3}
    a, b = client.post("/api/battles", json=body).json(), client.post("/api/battles", json=body).json()
    assert a == b and a["winner"] in ("p1", "p2", None) and a["validation"]["legal"]
    assert a["summary"] and a["events"][-1]["kind"] == "WIN"
    for line in a["summary"]:
        assert set(line) >= {"kind", "text", "turns"}


def test_battle_opponents_may_break_the_rules(client):
    legends = [("koraidon", "orichalcum-pulse", "collision-course"), ("miraidon", "hadron-engine", "electro-drift"),
               ("mewtwo", "pressure", "psychic"), ("great-tusk", "protosynthesis", "headlong-rush"),
               ("iron-valiant", "quark-drive", "moonblast"), ("kartana", "beast-boost", "leaf-blade")]
    banned = {"name": "legends", "team": [{"slot": i, "pokemon": p, "ability": a, "moves": [m]}
                                          for i, (p, a, m) in enumerate(legends, 1)]}
    r = client.post("/api/battles", json={"team": S1_TEAM, "opponent": banned})
    assert r.status_code == 200, r.text
    assert r.json()["opponent"]["name"] == "legends" and r.json()["team_sizes"] == {"p1": 6, "p2": 6}
    bad = {"team": [{"slot": 1, "pokemon": "missingno", "ability": "x", "moves": []}]}
    assert client.post("/api/battles", json={"team": S1_TEAM, "opponent": bad}).status_code == 422
    assert client.post("/api/battles", json={"team": S1_TEAM, "opponent_id": "nope/x"}).status_code == 404


def test_battle_with_an_illegal_team_still_plays_and_says_so(client):
    illegal = {**S1_TEAM, "season": "S2"}
    r = client.post("/api/battles", json={"team": illegal, "season_id": "s2-cap0",
                                          "opponent_id": "sample/sample-balanced"}).json()
    assert not r["validation"]["legal"] and r["events"]


def test_opponents_list(client):
    opps = client.get("/api/opponents").json()
    pools = {o["pool"] for o in opps}
    assert {"holdout", "optimization", "sample"} <= pools and all(o["team"] for o in opps)


# ---------------------------------------------------------------- league runs
def test_league_run_goes_to_done_and_is_cached(client):
    r = client.post("/api/league-runs", json={"team": S1_TEAM, "games": 4})
    assert r.status_code == 202 and r.json()["status"] in ("queued", "running", "done")
    job = wait_done(client, r.json()["job_id"])
    assert job["status"] == "done", job["error"]
    res = job["result"]
    assert res["games"] == 24 and len(res["per_opponent"]) == 6 and 0 <= res["ci95"][0] <= res["win_rate"]
    again = client.post("/api/league-runs", json={"team": S1_TEAM, "games": 4}).json()
    assert again["status"] == "done" and again["cached"] and again["result"] == res


def test_league_run_rejects_illegal_teams_and_unknown_jobs(client):
    r = client.post("/api/league-runs", json={"team": {**S1_TEAM, "season": "S2"}, "season_id": "s2-cap0"})
    assert r.status_code == 422 and r.json()["detail"]["violations"][0]["code"] == "BST_CAP"
    assert client.get("/api/league-runs/nope").status_code == 404


class NeverRuns:
    """An executor whose jobs stay queued: lets the test fill the backlog."""

    def submit(self, *a, **kw):
        return Future()

    def shutdown(self, **kw):
        pass


def test_full_queue_returns_429():
    runs = LeagueRuns(SNAPSHOT, executor=NeverRuns(), max_pending=2, per_client=1)
    with TestClient(create_app(runs=runs)) as c:
        statuses = [c.post("/api/league-runs", json={"team": S1_TEAM, "games": g}).status_code for g in (1, 2)]
        assert statuses == [202, 429]          # per-client limit
        st = c.app.state.pl
        season = st.seasons.get("s1")
        runs.submit("someone-else", [], season, [], "holdout", 9, "v")
        with pytest.raises(Busy):              # overall backlog limit
            runs.submit("third", [], season, [], "holdout", 10, "v")
        assert c.get("/api/health").json()["league_runs"]["queued"] == 2


def test_committed_openapi_schema_is_current():
    """frontend/openapi.json feeds the generated TypeScript types; regenerate it when routes change."""
    from scripts.export_openapi import DEFAULT_OUT, schema_text
    assert DEFAULT_OUT.exists(), "run: python -m scripts.export_openapi"
    assert DEFAULT_OUT.read_text() == schema_text(), "stale: run python -m scripts.export_openapi && npm run gen:api"


def test_stats_use_the_def_key(client):
    p = client.get("/api/pokemon/garchomp").json()
    assert set(p["stats"]) == {"hp", "atk", "def", "spa", "spd", "spe"}
