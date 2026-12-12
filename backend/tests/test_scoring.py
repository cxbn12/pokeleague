"""Cheap scoring, shortlist and greedy team: on tiny factory snapshots and on the real one."""

import pytest

from app import db
from app.context import open_rules
from app.recommender.candidates import candidates, pick_ability
from app.recommender.feasibility import to_team
from app.recommender.scoring import (_percentiles, can_complete, fits, greedy_team, score_candidates,
                                     shortlist, team_score)
from app.rules.config import parse_season
from app.rules.validator import validate

SNAPSHOT = db.DEFAULT_DB_PATH
needs_snapshot = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                    reason="snapshot not built")


def test_percentiles_rank_and_share_ties():
    assert _percentiles([10, 30, 20]) == [0.0, 1.0, 0.5]
    assert _percentiles([5, 5, 9]) == [0.25, 0.25, 1.0]
    assert _percentiles([7]) == [1.0]


@pytest.fixture(scope="module")
def s1():
    return open_rules(db.REPO_ROOT / "seasons" / "s1.yaml")


@pytest.fixture(scope="module")
def scored(s1):
    dex, season = s1
    return score_candidates(candidates(season, dex), season, dex)


@needs_snapshot
def test_scores_are_sorted_and_bounded(scored):
    assert all(0 <= s.score <= 1 for s in scored)
    assert [s.score for s in scored] == sorted((s.score for s in scored), reverse=True)


@needs_snapshot
def test_features_match_the_pokemon(scored):
    by = {s.name: s for s in scored}
    chomp = by["garchomp"]
    assert chomp.stats.spe == 122 and "ice" in chomp.weak_to and "electric" not in chomp.weak_to
    assert "ground" not in by["hydreigon"].weak_to          # Levitate removes the Ground weakness
    assert "fairy" in by["hydreigon"].weak_to
    assert by["garchomp"].caps_hit == 3 and by["dugtrio"].caps_hit == 0


@needs_snapshot
def test_harmful_abilities_are_never_picked(s1, scored):
    dex, season = s1
    names = {s.name for s in scored}
    assert "slaking" not in names and "archeops" not in names     # Truant / Defeatist only
    assert pick_ability(dex.mon("archeops"), season) is None       # Defeatist is its only ability
    assert pick_ability(dex.mon("durant"), season) == "swarm"      # Truant is skipped, others kept
    assert all(s.cand.ability not in {"truant", "slow-start", "defeatist", "stall", "normalize"} for s in scored)


@needs_snapshot
def test_wrong_stat_moves_are_never_picked(scored):
    assert not any({"body-press", "foul-play", "outrage"} & set(s.cand.moves) for s in scored)


@needs_snapshot
def test_shortlist_keeps_variety_and_low_bst_options(scored):
    sl = shortlist(scored, k=3)
    assert len(sl) < len(scored)
    assert sum(s.caps_hit == 0 for s in sl) >= 6                  # enough members to fill capped slots
    assert len({s.cand.mon.types[0] for s in sl}) == 18
    assert scored[0] in sl                                        # the best member is always kept


@needs_snapshot
def test_greedy_team_is_legal_under_s1(s1, scored):
    dex, season = s1
    team = greedy_team(shortlist(scored), season, fill=scored)
    assert team is not None and len(team) == 6
    result = validate(to_team(season, [m.cand for m in team]), season, dex)
    assert result.legal, result.violations
    assert [c.count for c in result.cap_counts] == [1, 2, 4]       # uses every capped slot


@needs_snapshot
def test_greedy_team_respects_tighter_rules(s1, scored):
    dex, _ = s1
    raw = {"season": "S2", "bans": {}, "limits": {"bst_caps": [{"gt": 550, "max": 0}, {"gt": 450, "max": 2}],
                                                   "max_per_type": 1}}
    season = parse_season(raw, "test")
    team = greedy_team(shortlist(scored), season, fill=scored)
    assert team is not None
    assert all(m.cand.mon.bst <= 550 for m in team) and sum(m.cand.mon.bst > 450 for m in team) <= 2
    types = [t for m in team for t in m.cand.mon.types]
    assert len(types) == len(set(types))


@needs_snapshot
def test_team_score_penalises_shared_weaknesses(scored):
    by = {s.name: s for s in scored}
    # three Ice-weak Pokémon vs a mixed trio of similar member scores
    weak = [by["garchomp"], by["flygon"], by["dragonite"] if "dragonite" in by else by["salamence"]]
    assert all("ice" in m.weak_to for m in weak)
    spread = [by["garchomp"], by["gholdengo"], by["primarina"]]
    assert team_score(spread) > team_score(weak)


@needs_snapshot
def test_fits_and_can_complete(s1, scored):
    _, season = s1
    by = {s.name: s for s in scored}
    big = [by["hydreigon"]]
    assert not fits(big, by["baxcalibur"], season)                # second member over 550
    assert not fits(big, by["hydreigon"], season)                 # same species
    by_bst = sorted(scored, key=lambda s: s.cand.mon.bst)
    assert can_complete(big, by_bst, season)
