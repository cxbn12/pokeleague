"""Greedy move policy: type effectiveness, immunities, accuracy, certain KOs with priority."""

import random

import pytest

from app import db
from app.battle.engine import BattleContext, build_team, first_attack, simulate
from app.battle.policy import greedy, random_attack
from app.rules.config import BattleFormat
from app.rules.dex import Dex

SNAPSHOT = db.DEFAULT_DB_PATH
pytestmark = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                reason="snapshot not built")
FMT = BattleFormat()


@pytest.fixture(scope="module")
def dex():
    return Dex(db.connect(SNAPSHOT))


def battler(dex, name, *moves, ability=None, side="p1"):
    return build_team(side, [{"slot": 1, "pokemon": name, "ability": ability, "moves": list(moves)}], dex, FMT)[0]


def pick(dex, me, foe):
    return greedy(me, foe, BattleContext(FMT.level, dex.type_chart, 1), random.Random(0)).name


def test_prefers_super_effective_over_raw_power(dex):
    assert pick(dex, battler(dex, "garchomp", "outrage", "earthquake"), battler(dex, "heatran", "flamethrower")) \
        == "earthquake"


def test_avoids_type_and_ability_immunity(dex):
    chomp = battler(dex, "garchomp", "earthquake", "stone-edge")
    assert pick(dex, chomp, battler(dex, "corviknight", "brave-bird")) == "stone-edge"
    assert pick(dex, chomp, battler(dex, "rotom-wash", "hydro-pump", ability="levitate")) == "stone-edge"


def test_weighs_accuracy(dex):
    # Hydro Pump 110 x 80% = 88 expected power < Surf 90 x 100%
    assert pick(dex, battler(dex, "rotom-wash", "hydro-pump", "surf"), battler(dex, "snorlax", "body-slam")) == "surf"


def test_certain_ko_prefers_priority(dex):
    me = battler(dex, "dragonite", "outrage", "extreme-speed")
    foe = battler(dex, "garchomp", "earthquake", side="p2")
    assert pick(dex, me, foe) == "outrage"          # super-effective Outrage while the foe is healthy
    foe.hp = 5
    assert pick(dex, me, foe) == "extreme-speed"    # both KO; take the one that moves first


def test_overkill_is_worth_nothing(dex):
    # Against 1 HP, a sure 100%-accurate hit beats a stronger move that can miss
    me = battler(dex, "tyranitar", "stone-edge", "crunch")
    foe = battler(dex, "gengar", "shadow-ball", side="p2")
    foe.hp = 1
    assert pick(dex, me, foe) == "crunch"


def test_ties_follow_listed_order(dex):
    foe = battler(dex, "snorlax", "body-slam", side="p2")
    assert pick(dex, battler(dex, "snorlax", "ice-beam", "thunderbolt"), foe) == "ice-beam"
    assert pick(dex, battler(dex, "snorlax", "thunderbolt", "ice-beam"), foe) == "thunderbolt"


def test_random_attack_only_picks_attacks(dex):
    me = battler(dex, "garchomp", "swords-dance", "earthquake", "outrage")
    foe = battler(dex, "snorlax", "body-slam", side="p2")
    ctx, rng = BattleContext(FMT.level, dex.type_chart, 1), random.Random(1)
    assert {random_attack(me, foe, ctx, rng).name for _ in range(50)} == {"earthquake", "outrage"}


def test_greedy_beats_naive_with_the_same_team(dex):
    # First-listed moves are deliberately poor; greedy finds the good ones.
    team = [{"slot": i, "pokemon": p, "ability": None, "moves": mv} for i, (p, mv) in enumerate([
        ("garchomp", ["tackle", "earthquake", "outrage"]), ("gengar", ["tackle", "shadow-ball", "sludge-bomb"]),
        ("lucario", ["tackle", "close-combat", "flash-cannon"]), ("azumarill", ["tackle", "play-rough", "liquidation"]),
        ("tyranitar", ["tackle", "stone-edge", "crunch"]), ("snorlax", ["tackle", "body-slam"])], start=1)]
    wins = sum(simulate(team, team, dex, FMT, seed=s, policies=(greedy, first_attack)).winner == "p1"
               for s in range(40))
    assert wins >= 36
