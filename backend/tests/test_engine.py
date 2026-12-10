"""Turn engine: ordering, accuracy, immunities, KO and replacement, turn cap, reproducibility."""

import pytest

from app import db
from app.battle.engine import Battle, build_team, first_attack, simulate
from app.rules.config import BattleFormat
from app.rules.dex import Dex

SNAPSHOT = db.DEFAULT_DB_PATH
pytestmark = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                reason="snapshot not built")
FMT = BattleFormat()


@pytest.fixture(scope="module")
def dex():
    return Dex(db.connect(SNAPSHOT))


def m(name, *moves, ability=None, slot=None):
    return {"slot": slot, "pokemon": name, "ability": ability, "moves": list(moves)}


def team(*members):
    return [{**e, "slot": i} for i, e in enumerate(members, start=1)]


TEAM_A = team(m("garchomp", "earthquake", "outrage"), m("dragonite", "extreme-speed", "outrage"),
              m("azumarill", "aqua-jet", "play-rough"), m("lucario", "close-combat"),
              m("gengar", "shadow-ball", "sludge-bomb"), m("snorlax", "body-slam"))
TEAM_B = team(m("weavile", "ice-shard", "night-slash"), m("tyranitar", "stone-edge", "crunch"),
              m("rotom-wash", "hydro-pump", ability="levitate"), m("corviknight", "brave-bird"),
              m("clefable", "moonblast"), m("blissey", "seismic-toss", "tackle"))


def moves_in_turn(result, turn):
    return [e for e in result.events if e.turn == turn and e.kind == "MOVE"]


def test_full_battle_ends_with_one_side_wiped(dex):
    r = simulate(TEAM_A, TEAM_B, dex, FMT, seed=1)
    assert r.events[-1].kind == "WIN" and r.winner in ("p1", "p2")
    loser = "p2" if r.winner == "p1" else "p1"
    assert len([e for e in r.events if e.kind == "FAINT" and e.side == loser]) == 6
    assert r.turns < 300


def test_same_seed_same_events_and_seeds_matter(dex):
    a = simulate(TEAM_A, TEAM_B, dex, FMT, seed=42).to_dict()
    b = simulate(TEAM_A, TEAM_B, dex, FMT, seed=42).to_dict()
    assert a == b
    others = {str(simulate(TEAM_A, TEAM_B, dex, FMT, seed=s).to_dict()["events"]) for s in range(10)}
    assert len(others) > 1


def test_faster_pokemon_moves_first(dex):
    r = simulate(team(m("snorlax", "body-slam")), team(m("garchomp", "earthquake")), dex, FMT, seed=0)
    assert moves_in_turn(r, 1)[0].actor == "garchomp"


def test_priority_beats_speed(dex):
    # Azumarill (Speed 55) uses Aqua Jet (+1) before Garchomp (Speed 122)
    r = simulate(team(m("azumarill", "aqua-jet")), team(m("garchomp", "earthquake")), dex, FMT, seed=0)
    assert moves_in_turn(r, 1)[0].actor == "azumarill"


def test_speed_tie_is_a_seeded_coin_flip(dex):
    firsts = {moves_in_turn(simulate(team(m("garchomp", "earthquake")), team(m("garchomp", "earthquake")),
                                     dex, FMT, seed=s), 1)[0].side for s in range(20)}
    assert firsts == {"p1", "p2"}


def test_type_and_ability_immunity(dex):
    r = simulate(team(m("garchomp", "earthquake")), team(m("corviknight", "brave-bird")), dex, FMT, seed=0,
                 turn_cap=1)
    imm = [e for e in r.events if e.kind == "IMMUNE"]
    assert imm and imm[0].detail == "type:flying" and imm[0].effectiveness == 0
    r = simulate(team(m("garchomp", "earthquake")), team(m("rotom-wash", "hydro-pump", ability="levitate")),
                 dex, FMT, seed=0, turn_cap=1)
    assert [e.detail for e in r.events if e.kind == "IMMUNE"] == ["ability:levitate"]


def test_moves_can_miss(dex):
    kinds = {e.kind for s in range(30) for e in
             simulate(team(m("tyranitar", "stone-edge")), team(m("blissey", "tackle")), dex, FMT, seed=s,
                      turn_cap=3).events}
    assert "MISS" in kinds


def test_fainted_pokemon_does_not_act_and_next_slot_comes_in(dex):
    r = simulate(TEAM_A, TEAM_B, dex, FMT, seed=3)
    for f in (e for e in r.events if e.kind == "FAINT"):
        later_same_turn = [e for e in r.events if e.turn == f.turn and e.kind == "MOVE" and e.actor == f.actor
                           and r.events.index(e) > r.events.index(f)]
        assert not later_same_turn
    sent = [int(e.detail.split()[1]) for e in r.events if e.kind == "SEND_OUT" and e.side == "p1"]
    assert sent == sorted(sent) and sent[0] == 1


def test_damage_never_exceeds_remaining_hp(dex):
    r = simulate(TEAM_A, TEAM_B, dex, FMT, seed=5)
    for e in r.events:
        if e.kind == "DAMAGE":
            assert e.hp_after >= 0 and e.damage >= 1


def test_no_damaging_move_uses_struggle_with_recoil(dex):
    r = simulate(team(m("snorlax", "rest")), team(m("blissey", "tackle")), dex, FMT, seed=0, turn_cap=2)
    assert {e.move for e in r.events if e.side == "p1" and e.kind == "MOVE"} == {"struggle"}
    assert any(e.detail == "recoil" for e in r.events)


def test_turn_cap_draw(dex):
    # Both sides deal identical damage every turn; with no crits and turn_cap 1 nobody faints
    r = simulate(team(m("blissey", "tackle")), team(m("blissey", "tackle")), dex, FMT, seed=0, turn_cap=1,
                 crit_chance=0)
    assert r.turns == 1 and [e.kind for e in r.events[-2:]] == ["TURN_CAP", "WIN"]
    assert r.events[-2].detail.startswith("turn cap")


def test_stalemate_ends_at_once(dex):
    # Normal can't hit Ghost and Ghost can't hit Normal: decided by HP share without playing 300 turns
    r = simulate(team(m("snorlax", "body-slam")), team(m("gengar", "shadow-ball")), dex, FMT, seed=0)
    assert r.turns == 0 and r.events[-2].detail.startswith("stalemate") and r.winner is None
    # Once someone takes damage, the HP share decides it
    r = simulate(team(m("garchomp", "earthquake"), m("snorlax", "body-slam")),
                 team(m("blissey", "tackle"), m("gengar", "shadow-ball")), dex, FMT, seed=0)
    assert r.events[-2].kind != "TURN_CAP" or r.winner is not None


def test_turn_cap_winner_has_more_hp_left(dex):
    r = simulate(team(m("garchomp", "earthquake")), team(m("blissey", "tackle")), dex, FMT, seed=0, turn_cap=1)
    assert r.winner == "p1"


def test_opponents_may_use_banned_pokemon_but_names_must_exist(dex):
    simulate(TEAM_A, team(m("mewtwo", "psystrike")), dex, FMT, seed=0)
    with pytest.raises(ValueError, match="unknown Pokémon"):
        build_team("p2", team(m("missingno", "tackle")), dex, FMT)
    with pytest.raises(ValueError, match="unknown move"):
        build_team("p2", team(m("pikachu", "thunder-blast")), dex, FMT)


def test_policy_must_pick_one_of_its_attacks(dex):
    p1 = build_team("p1", team(m("garchomp", "earthquake")), dex, FMT)
    p2 = build_team("p2", team(m("blissey", "tackle")), dex, FMT)
    cheat = lambda me, foe, ctx, rng: dex.moves["v-create"]  # noqa: E731
    with pytest.raises(ValueError, match="not an attack"):
        Battle(p1, p2, dex, FMT, seed=0, policies=(cheat, first_attack)).run()
