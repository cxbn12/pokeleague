"""Damage formula: worked examples with Showdown's rounding, plus type and ability immunities."""

import random

import pytest

from app import db
from app.battle.damage import Side, base_damage, calc, damage_range, effectiveness, expected_damage, roll_damage
from app.battle.stats import Stats, battle_stats
from app.rules.config import BattleFormat
from app.rules.dex import Dex, Move

CHART = {
    "ground": {"electric": 2.0, "steel": 2.0, "flying": 0.0, "grass": 0.5, "bug": 0.5},
    "fire": {"grass": 2.0, "steel": 2.0, "water": 0.5, "fire": 0.5},
    "normal": {"steel": 0.5, "ghost": 0.0},
}

EQ = Move(1, "earthquake", "ground", 100, 100, 0, "physical", 10)
FLAMETHROWER = Move(2, "flamethrower", "fire", 90, 100, 0, "special", 15)
TACKLE = Move(3, "tackle", "normal", 40, 100, 0, "physical", 35)
GROWL = Move(4, "growl", "normal", None, 100, 0, "status", 40)
STONE_EDGE = Move(5, "stone-edge", "rock", 100, 80, 0, "physical", 5)

GARCHOMP_STATS = Stats(183, 150, 115, 100, 105, 122)
GARCHOMP = Side(("dragon", "ground"), GARCHOMP_STATS)
NEUTRAL = Side(("dragon", "ground"), GARCHOMP_STATS)


def test_base_damage_worked_example():
    # floor(floor(22 * 100 * 150 / 115) / 50) + 2 = floor(2869 / 50) + 2 = 59
    assert base_damage(50, 100, 150, 115) == 59


def test_stab_and_roll_rounding():
    # max roll: 59, STAB 88.5 rounds half down to 88; min roll: floor(59*0.85)=50, x1.5 = 75
    assert damage_range(EQ, GARCHOMP, NEUTRAL, 50, CHART) == (75, 88)


def test_no_stab_without_matching_type():
    r = calc(FLAMETHROWER, GARCHOMP, Side(("dragon",), GARCHOMP_STATS), 50, CHART)
    assert not r.stab and r.effectiveness == 1.0


def test_special_moves_use_special_stats():
    weak_spa = Side(("dragon",), Stats(183, 150, 115, 50, 105, 122))
    strong_spd = Side(("dragon",), Stats(183, 150, 115, 100, 200, 122))
    base = calc(FLAMETHROWER, GARCHOMP, NEUTRAL, 50, CHART).damage
    assert calc(FLAMETHROWER, weak_spa, NEUTRAL, 50, CHART).damage < base
    assert calc(FLAMETHROWER, GARCHOMP, strong_spd, 50, CHART).damage < base


def test_effectiveness_multiplies_across_types():
    assert effectiveness("ground", ("electric", "steel"), CHART) == 4.0
    assert effectiveness("ground", ("grass", "bug"), CHART) == 0.25
    assert effectiveness("ground", ("steel", "flying"), CHART) == 0.0
    assert effectiveness("dragon", ("fairy",), CHART) == 1.0   # pair absent from chart -> 1


def test_super_effective_doubles_per_type_and_resists_truncate():
    target = Side(("dragon",), GARCHOMP_STATS)
    neutral = calc(EQ, GARCHOMP, target, 50, CHART).damage
    se = calc(EQ, GARCHOMP, Side(("electric", "steel"), GARCHOMP_STATS), 50, CHART)
    resist = calc(EQ, GARCHOMP, Side(("grass", "bug"), GARCHOMP_STATS), 50, CHART)
    assert se.damage == neutral * 4 and se.effectiveness == 4
    assert resist.damage == neutral // 2 // 2


def test_type_immunity_deals_zero():
    r = calc(EQ, GARCHOMP, Side(("flying",), GARCHOMP_STATS), 50, CHART)
    assert r.damage == 0 and r.effectiveness == 0 and not r.immune_by_ability


def test_ability_immunity():
    r = calc(EQ, GARCHOMP, Side(("electric",), GARCHOMP_STATS, ability="levitate"), 50, CHART)
    assert r.damage == 0 and r.immune_by_ability
    assert calc(EQ, GARCHOMP, Side(("electric",), GARCHOMP_STATS, ability="static"), 50, CHART).damage > 0


def test_minimum_one_damage_and_status_moves_deal_none():
    weak = Side(("normal",), Stats(100, 10, 10, 10, 10, 10))
    wall = Side(("steel",), Stats(300, 10, 300, 10, 300, 10))
    assert calc(TACKLE, weak, wall, 50, CHART).damage == 1
    assert calc(GROWL, GARCHOMP, NEUTRAL, 50, CHART).damage == 0


def test_crit_is_one_and_a_half_times():
    no = calc(EQ, GARCHOMP, NEUTRAL, 50, CHART, roll=100).damage
    yes = calc(EQ, GARCHOMP, NEUTRAL, 50, CHART, roll=100, crit=True).damage
    assert yes == (int(59 * 1.5) * 6144 + 2047) // 4096 and yes > no


def test_seeded_rolls_are_reproducible_and_in_range():
    a = [roll_damage(EQ, GARCHOMP, NEUTRAL, 50, CHART, random.Random(7)).damage for _ in range(1)]
    b = [roll_damage(EQ, GARCHOMP, NEUTRAL, 50, CHART, random.Random(7)).damage for _ in range(1)]
    assert a == b
    rng = random.Random(1)
    hits = [roll_damage(EQ, GARCHOMP, NEUTRAL, 50, CHART, rng, crit_chance=0) for _ in range(500)]
    assert {h.damage for h in hits} <= set(range(75, 89)) and {h.roll for h in hits} == set(range(85, 101))


def test_expected_damage_accounts_for_accuracy():
    assert expected_damage(STONE_EDGE, GARCHOMP, NEUTRAL, 50, CHART) == pytest.approx(
        sum(damage_range(STONE_EDGE, GARCHOMP, NEUTRAL, 50, CHART)) / 2 * 0.8)


SNAPSHOT = db.DEFAULT_DB_PATH


@pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0, reason="snapshot not built")
def test_real_chart_and_moves():
    dex = Dex(db.connect(SNAPSHOT))
    fmt = BattleFormat()
    assert effectiveness("ground", ("flying",), dex.type_chart) == 0
    assert effectiveness("ice", ("dragon", "ground"), dex.type_chart) == 4
    chomp = dex.mon("garchomp")
    side = Side(chomp.types, battle_stats(chomp, fmt))
    # Garchomp's Earthquake on itself: the same 75-88 worked out above, now from the snapshot.
    assert damage_range(dex.moves["earthquake"], side, side, fmt.level, dex.type_chart) == (75, 88)


# Reference ranges from Showdown's damage calculator (@smogon/calc, Gen 9, L50, IV31, EV0, Hardy).
SHOWDOWN_CASES = [
    ("garchomp", "rough-skin", "garchomp", "rough-skin", "earthquake", (75, 88)),
    ("garchomp", "rough-skin", "heatran", "flash-fire", "earthquake", (268, 324)),       # 4x
    ("charizard", "blaze", "ferrothorn", "iron-barbs", "flamethrower", (196, 232)),     # 4x, special
    ("garchomp", "rough-skin", "ferrothorn", "iron-barbs", "earthquake", (57, 67)),     # 2x and 0.5x cancel
    ("weavile", "pressure", "garchomp", "rough-skin", "ice-shard", (112, 136)),         # 4x, STAB
]


@pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0, reason="snapshot not built")
@pytest.mark.parametrize("atk,atk_ability,dfn,dfn_ability,move,expected", SHOWDOWN_CASES)
def test_matches_showdown_calc(atk, atk_ability, dfn, dfn_ability, move, expected):
    dex = Dex(db.connect(SNAPSHOT))
    fmt = BattleFormat()

    def side(name, ability):
        m = dex.mon(name)
        return Side(m.types, battle_stats(m, fmt), ability)

    got = damage_range(dex.moves[move], side(atk, atk_ability), side(dfn, dfn_ability), fmt.level, dex.type_chart)
    assert got == expected
