"""Abilities the engine simulates. Everything not listed here is legal but has no effect.

Type immunities (Levitate, Flash Fire, ...) live in damage.ABILITY_IMMUNITIES. Intimidate is
here: on entry (the leads at turn 0, replacements at end of turn) it lowers the opposing active
Pokémon's Attack by one stage, as in Gen 9:
  - blocked by Clear Body, Hyper Cutter, White Smoke, Full Metal Body, Inner Focus, Oblivious,
    Own Tempo, Scrappy;
  - Mirror Armor reflects the drop onto the Intimidate user;
  - Guard Dog raises Attack by one stage instead;
  - after the drop, Defiant raises Attack by 2, Competitive Sp. Atk by 2, Rattled Speed by 1.
Showdown resolves simultaneous entries fastest first; so does the engine (ties: p1 first).
"""

from __future__ import annotations

from app.battle.damage import ABILITY_IMMUNITIES

INTIMIDATE = "intimidate"
INTIMIDATE_BLOCKERS = frozenset({"clear-body", "hyper-cutter", "white-smoke", "full-metal-body",
                                 "inner-focus", "oblivious", "own-tempo", "scrappy"})
INTIMIDATE_REFLECT = "mirror-armor"
INTIMIDATE_INVERT = "guard-dog"
AFTER_DROP = {"defiant": ("atk", 2), "competitive": ("spa", 2), "rattled": ("spe", 1)}

SIMULATED_ABILITIES = (frozenset(ABILITY_IMMUNITIES) | {INTIMIDATE, INTIMIDATE_REFLECT, INTIMIDATE_INVERT}
                       | INTIMIDATE_BLOCKERS | set(AFTER_DROP))


def simulated(ability: str | None) -> bool:
    return ability in SIMULATED_ABILITIES
