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


# ---------------------------------------------------------------- 0.3.0: recoil and self stat drops

def test_stage_multipliers():
    from app.battle.stats import Stats, apply_stages, stage_multiplier
    assert [stage_multiplier(n) for n in (-6, -2, -1, 0, 1, 2, 6)] == [0.25, 0.5, 2 / 3, 1, 1.5, 2, 4]
    assert stage_multiplier(-9) == 0.25
    s = Stats(100, 151, 100, 100, 100, 100)
    assert apply_stages(s, {"atk": -1}).atk == 100 and apply_stages(s, {}) is s


def test_recoil_is_a_share_of_damage_dealt(dex):
    r = simulate(team(m("staraptor", "brave-bird")), team(m("snorlax", "body-slam")), dex, FMT, seed=0,
                 turn_cap=1, crit_chance=0)
    hit = next(e for e in r.events if e.kind == "DAMAGE" and e.actor == "staraptor" and e.detail != "recoil")
    recoil = next(e for e in r.events if e.detail == "recoil")
    assert recoil.target == "staraptor" and recoil.damage == max(1, int(hit.damage / 3 + 0.5))


def test_recoil_counts_only_damage_actually_dealt(dex):
    p1 = build_team("p1", team(m("staraptor", "brave-bird")), dex, FMT)
    p2 = build_team("p2", team(m("snorlax", "body-slam")), dex, FMT)
    p2[0].hp = 3
    r = Battle(p1, p2, dex, FMT, seed=0, crit_chance=0).run()
    assert next(e for e in r.events if e.detail == "recoil").damage == 1     # round(3 / 3)


def test_self_drop_lowers_the_next_hit(dex):
    r = simulate(team(m("hydreigon", "draco-meteor")), team(m("blissey", "tackle")), dex, FMT, seed=0,
                 turn_cap=3, crit_chance=0)
    stats = [e.detail for e in r.events if e.kind == "STAT"]
    assert stats[:2] == ["spa:-2 -> -2", "spa:-2 -> -4"]
    hits = [e.damage for e in r.events if e.kind == "DAMAGE" and e.actor == "hydreigon"]
    assert hits[1] < hits[0] * 0.6 and hits[2] < hits[1]                 # 1/2, then 1/3 of Sp. Atk


def test_speed_drop_changes_turn_order(dex):
    # Hammer Arm lowers the user's Speed by 1: Lucario 110 -> 73, so Primarina (80) overtakes it.
    r2 = simulate(team(m("lucario", "hammer-arm")), team(m("primarina", "moonblast")), dex, FMT, seed=0,
                  turn_cap=3, crit_chance=0)
    firsts = [moves_in_turn(r2, t)[0].actor for t in (1, 2) if moves_in_turn(r2, t)]
    assert firsts == ["lucario", "primarina"]                            # 110 > 80, then 73 < 80


def test_no_drop_or_recoil_when_the_move_has_no_effect(dex):
    # Normal and Fighting moves can't touch a Ghost: no recoil, no stat drop
    r = simulate(team(m("staraptor", "double-edge")), team(m("gengar", "sludge-bomb")), dex, FMT, seed=0,
                 turn_cap=1)
    r2 = simulate(team(m("lucario", "close-combat")), team(m("gengar", "shadow-ball")), dex, FMT, seed=0,
                  turn_cap=1)
    assert any(e.kind == "IMMUNE" for e in r.events) and not any(e.detail == "recoil" for e in r.events)
    assert any(e.kind == "IMMUNE" for e in r2.events) and not any(e.kind == "STAT" for e in r2.events)


# --------------------------------------------------------------------------- Intimidate (0.4.0)
def stats_at(r, turn):
    return [e for e in r.events if e.kind == "STAT" and e.turn == turn]


def test_intimidate_lead_lowers_foe_attack_at_turn_0(dex):
    r = simulate(team(m("garchomp", "earthquake")), team(m("arcanine", "flare-blitz", ability="intimidate")),
                 dex, FMT, seed=0)
    [e] = stats_at(r, 0)
    assert (e.side, e.actor, e.target, e.detail) == ("p1", "garchomp", "arcanine", "atk:-1 -> -1; ability:intimidate")


def test_intimidate_cuts_physical_damage_by_a_third(dex):
    # same seed, same rolls: the only change is the opponent's ability
    def first_hit(ability):
        r = simulate(team(m("garchomp", "earthquake")), team(m("arcanine", "flare-blitz", ability=ability)),
                     dex, FMT, seed=3, crit_chance=0)
        return next(e.damage for e in r.events if e.kind == "DAMAGE" and e.side == "p1")
    plain, cut = first_hit("flash-fire"), first_hit("intimidate")
    assert 0.6 < cut / plain < 0.8  # Attack x2/3; the formula's +2 and rounding keep it above 2/3


def test_intimidate_on_replacement_hits_the_current_foe(dex):
    r = simulate(team(m("garchomp", "earthquake")),
                 team(m("magikarp", "tackle"), m("gyarados", "waterfall", ability="intimidate")),
                 dex, FMT, seed=0)
    ko = next(e.turn for e in r.events if e.kind == "FAINT" and e.actor == "magikarp")
    [e] = stats_at(r, ko)
    assert (e.actor, e.target, e.detail) == ("garchomp", "gyarados", "atk:-1 -> -1; ability:intimidate")


@pytest.mark.parametrize("ability, expected", [
    ("clear-body", [("metagross", "atk:blocked; ability:clear-body")]),
    ("defiant", [("metagross", "atk:-1 -> -1; ability:intimidate"), ("metagross", "atk:+2 -> +1; ability:defiant")]),
    ("competitive", [("metagross", "atk:-1 -> -1; ability:intimidate"), ("metagross", "spa:+2 -> +2; ability:competitive")]),
    ("guard-dog", [("metagross", "atk:+1 -> +1; ability:guard-dog")]),
    ("mirror-armor", [("arcanine", "atk:-1 -> -1; ability:mirror-armor")]),
])
def test_abilities_that_answer_intimidate(dex, ability, expected):
    r = simulate(team(m("metagross", "meteor-mash", ability=ability)),
                 team(m("arcanine", "flare-blitz", ability="intimidate")), dex, FMT, seed=0)
    assert [(e.actor, e.detail) for e in stats_at(r, 0)] == expected


def test_both_leads_intimidate_fastest_first(dex):
    r = simulate(team(m("gyarados", "waterfall", ability="intimidate")),
                 team(m("arcanine", "flare-blitz", ability="intimidate")), dex, FMT, seed=0)
    assert [e.actor for e in stats_at(r, 0)] == ["gyarados", "arcanine"]  # Arcanine (95) is faster: Gyarados drops first
