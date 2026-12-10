"""Move-choice policies. Deterministic given the battle state, so seeded battles replay exactly.

`greedy` (the default for both sides) picks, against the current opponent:
  1. a move that is certain to knock it out (minimum roll >= its HP, never misses), preferring
     higher priority so it lands before the opponent acts;
  2. otherwise the move with the highest expected damage: the average of the min and max roll,
     capped at the opponent's HP (overkill is worth nothing), times accuracy;
  ties go to higher priority, then to the order the moves are listed in.
It does not plan ahead, predict the opponent or care about its own HP: a one-turn greedy
attacker, close to the simple bots used to evaluate teams.

`random_attack` picks uniformly among damaging moves; useful as a weak baseline opponent.
"""

from __future__ import annotations

import random

from app.battle.damage import damage_range
from app.battle.engine import Battler, BattleContext
from app.rules.dex import Move


def _accuracy(move: Move) -> float:
    return 1.0 if move.accuracy is None else move.accuracy / 100


def score(move: Move, me: Battler, foe: Battler, ctx: BattleContext) -> tuple[bool, float]:
    """(certain KO, expected damage capped at the foe's HP)."""
    lo, hi = damage_range(move, me.view, foe.view, ctx.level, ctx.chart)
    acc = _accuracy(move)
    return lo >= foe.hp and acc >= 1.0, min((lo + hi) / 2, foe.hp) * acc


def greedy(me: Battler, foe: Battler, ctx: BattleContext, rng: random.Random) -> Move:
    best, best_key = None, None
    for i, move in enumerate(me.attacks):
        sure_ko, expected = score(move, me, foe, ctx)
        key = (sure_ko, move.priority if sure_ko else 0, expected, move.priority, -i)
        if best_key is None or key > best_key:
            best, best_key = move, key
    return best


def random_attack(me: Battler, foe: Battler, ctx: BattleContext, rng: random.Random) -> Move:
    return rng.choice(me.attacks)


POLICIES = {"greedy": greedy, "random": random_attack}
