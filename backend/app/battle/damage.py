"""Damage formula and type effectiveness.

Follows the main-series formula (Gen V onwards) with Showdown's integer rounding, so our numbers
match the evaluators' engine for the mechanics we model:

    base = floor(floor(floor(2*L/5 + 2) * power * A / D) / 50) + 2
    then, in order: critical hit (x1.5), random roll (85..100 %), STAB (x1.5, rounded half down),
    type effectiveness (net stages: x2 or halved per stage), at least 1 damage unless immune.
Checked against Showdown's damage calculator in tests/test_damage.py.

Physical moves use Attack against Defense; special moves use Sp. Atk against Sp. Def.

Modelled from abilities: only type immunities (Levitate, Flash Fire, Water Absorb, ...), because
they turn a "best move" into a wasted turn and would otherwise mislead the recommender. Other
ability effects, items, weather, terrain, stat stages, burns and spread moves are not modelled
(listed in the README). Accuracy is checked by the engine, not here.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from app.battle.stats import Stats
from app.rules.dex import Move

TypeChart = dict[str, dict[str, float]]

# Ability -> move type it makes the holder immune to.
ABILITY_IMMUNITIES: dict[str, str] = {
    "levitate": "ground",
    "earth-eater": "ground",
    "flash-fire": "fire",
    "well-baked-body": "fire",
    "water-absorb": "water",
    "storm-drain": "water",
    "dry-skin": "water",
    "volt-absorb": "electric",
    "lightning-rod": "electric",
    "motor-drive": "electric",
    "sap-sipper": "grass",
}

CRIT_MULTIPLIER = 1.5
STAB = 1.5
MIN_ROLL, MAX_ROLL = 85, 100


@dataclass(frozen=True)
class Side:
    """What the damage formula needs to know about one battler."""
    types: tuple[str, ...]
    stats: Stats
    ability: str | None = None


@dataclass(frozen=True)
class DamageResult:
    damage: int
    effectiveness: float      # 0, 0.25, 0.5, 1, 2 or 4
    stab: bool
    crit: bool
    roll: int                 # 85..100
    immune_by_ability: bool = False


def _pokeround(value: int, modifier: float) -> int:
    """Showdown's fixed-point multiply: 4096ths, rounded half down."""
    m = round(modifier * 4096)
    return (value * m + 2048 - 1) // 4096


def effectiveness(move_type: str, defender_types: tuple[str, ...], chart: TypeChart) -> float:
    mult = 1.0
    row = chart.get(move_type, {})
    for t in defender_types:
        mult *= row.get(t, 1.0)
    return mult


def is_immune(move: Move, defender: Side, chart: TypeChart) -> tuple[bool, bool]:
    """(immune, because_of_ability)."""
    if defender.ability and ABILITY_IMMUNITIES.get(defender.ability) == move.type:
        return True, True
    return effectiveness(move.type, defender.types, chart) == 0, False


def base_damage(level: int, power: int, attack: int, defense: int) -> int:
    return (2 * level // 5 + 2) * power * attack // defense // 50 + 2


def calc(move: Move, attacker: Side, defender: Side, level: int, chart: TypeChart, *,
         roll: int = MAX_ROLL, crit: bool = False) -> DamageResult:
    """Deterministic damage for a given roll. Status moves and moves without power deal 0."""
    if not move.is_damaging or not move.power:
        return DamageResult(0, 1.0, False, crit, roll)
    stab = move.type in attacker.types
    eff = effectiveness(move.type, defender.types, chart)
    immune, by_ability = is_immune(move, defender, chart)
    if immune:
        return DamageResult(0, 0.0 if not by_ability else eff, stab, crit, roll, by_ability)

    if move.damage_class == "physical":
        atk, dfn = attacker.stats.atk, defender.stats.def_
    else:
        atk, dfn = attacker.stats.spa, defender.stats.spd

    dmg = base_damage(level, move.power, atk, dfn)
    if crit:
        dmg = int(dmg * CRIT_MULTIPLIER)
    dmg = dmg * roll // 100
    if stab:
        dmg = _pokeround(dmg, STAB)
    # Like Showdown: sum the stages first (super effective +1, resisted -1), then double or halve
    # (truncating) once per net stage. A 2x and a 0.5x cancel exactly, with no rounding loss.
    stages = sum((m == 2) - (m == 0.5) for m in (chart.get(move.type, {}).get(t, 1.0) for t in defender.types))
    for _ in range(abs(stages)):
        dmg = dmg * 2 if stages > 0 else dmg // 2
    return DamageResult(max(dmg, 1), eff, stab, crit, roll)


def roll_damage(move: Move, attacker: Side, defender: Side, level: int, chart: TypeChart,
                rng: random.Random, crit_chance: float = 1 / 24) -> DamageResult:
    """One random hit: draws the critical hit first, then the 85..100 roll."""
    crit = crit_chance > 0 and rng.random() < crit_chance
    return calc(move, attacker, defender, level, chart, roll=rng.randint(MIN_ROLL, MAX_ROLL), crit=crit)


def damage_range(move: Move, attacker: Side, defender: Side, level: int,
                 chart: TypeChart) -> tuple[int, int]:
    """Min and max non-critical damage: what move policies and the recommender reason with."""
    lo = calc(move, attacker, defender, level, chart, roll=MIN_ROLL).damage
    hi = calc(move, attacker, defender, level, chart, roll=MAX_ROLL).damage
    return lo, hi


def expected_damage(move: Move, attacker: Side, defender: Side, level: int, chart: TypeChart) -> float:
    """Average non-critical damage weighted by accuracy (moves that never miss count as 100)."""
    lo, hi = damage_range(move, attacker, defender, level, chart)
    acc = (move.accuracy or 100) / 100
    return (lo + hi) / 2 * acc
