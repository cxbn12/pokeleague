"""Battle stats: checked against values the games (and Showdown) show at level 50."""

import pytest

from app import db
from app.battle.stats import battle_stats, hp_stat, other_stat
from app.rules.config import BattleFormat
from app.rules.dex import Dex, Mon

S1 = BattleFormat(level=50, ivs=31, evs=0, nature="neutral")


def make(name, stats):
    return Mon(id=1, name=name, species=name, is_default=True, bst=sum(stats), stats=stats,
               types=("normal",), abilities=frozenset(), ability_order=(), categories=frozenset(),
               flags_unknown=False)


GARCHOMP = make("garchomp", (108, 130, 95, 80, 85, 102))


def test_garchomp_level_50():
    assert battle_stats(GARCHOMP, S1).as_tuple() == (183, 150, 115, 100, 105, 122)


def test_odd_intermediate_values_round_down():
    # def: (190 + 31) * 50 / 100 = 110.5 -> 110, + 5 = 115
    assert other_stat(95, S1) == 115


def test_highest_and_lowest_hp():
    assert hp_stat(255, S1) == 330      # Blissey
    assert hp_stat(1, S1) == 76


def test_shedinja_always_has_1_hp():
    assert battle_stats(make("shedinja", (1, 90, 45, 30, 30, 40)), S1).hp == 1


def test_format_comes_from_config():
    # Level 100, 252 EVs: Garchomp's well-known 359 Attack and 420 HP
    fmt = BattleFormat(level=100, ivs=31, evs=252)
    s = battle_stats(GARCHOMP, fmt)
    assert (s.hp, s.atk) == (420, 359)
    assert battle_stats(GARCHOMP, BattleFormat(level=50, ivs=0)).atk == 135


SNAPSHOT = db.DEFAULT_DB_PATH


@pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0, reason="snapshot not built")
def test_every_snapshot_pokemon_has_sane_stats():
    dex = Dex(db.connect(SNAPSHOT))
    for m in dex.mons.values():
        s = battle_stats(m, S1)
        assert 1 <= s.hp <= 330 and all(5 < v < 300 for v in s.as_tuple()[1:]), m.name
    assert battle_stats(dex.mon("garchomp"), S1).as_tuple() == (183, 150, 115, 100, 105, 122)
