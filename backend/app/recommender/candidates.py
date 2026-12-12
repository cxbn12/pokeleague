"""Eligible candidates for a season: each with a legal ability and a starting moveset.

Member-level rules are applied here, once, so later search stages only combine candidates.
Team-level rules (BST caps, totals, per-type limits) are left to feasibility and the validator.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.battle.moves import HARMFUL_ABILITIES, UNMODELED_MOVES
from app.rules.config import Season
from app.rules.dex import Dex, Mon, Move

STAB = 1.5


@dataclass(frozen=True)
class Candidate:
    mon: Mon
    ability: str
    moves: tuple[str, ...]

    @property
    def name(self) -> str:
        return self.mon.name

    def as_entry(self, slot: int) -> dict:
        return {"slot": slot, "pokemon": self.mon.name, "ability": self.ability, "moves": list(self.moves)}


def member_allowed(mon: Mon, season: Season) -> bool:
    """Member-level rules, mirroring the validator (which stays the final authority)."""
    b, lim = season.bans, season.limits.member_bst
    return not (
        (season.team.default_form_only and not mon.is_default)
        or mon.flags_unknown
        or mon.categories & set(b.categories)
        or mon.name in b.pokemon or mon.species in b.pokemon
        or set(mon.types) & set(b.types)
        or (lim.min is not None and mon.bst < lim.min)
        or (lim.max is not None and mon.bst > lim.max)
    )


def move_score(mon: Mon, move: Move) -> float:
    """Expected damage proxy: power × accuracy × STAB × the attacking stat this move uses."""
    attack = mon.stats[1] if move.damage_class == "physical" else mon.stats[3]
    accuracy = (move.accuracy or 100) / 100
    stab = STAB if move.type in mon.types else 1.0
    return move.power * accuracy * stab * attack


def usable_attacks(mon: Mon, season: Season, dex: Dex) -> list[Move]:
    """Legal, unbanned damaging moves with a fixed power that our simulator models faithfully."""
    learnable = dex.learnable(mon, season.learnset)
    return [
        dex.moves[n] for n in learnable
        if n not in season.bans.moves and n not in UNMODELED_MOVES
        and dex.moves[n].is_damaging and dex.moves[n].power
    ]


def pick_moves(mon: Mon, attacks: list[Move], k: int) -> tuple[str, ...]:
    """Best k by score, one per type first (coverage), then the next best of any type."""
    ranked = sorted(attacks, key=lambda m: (-move_score(mon, m), m.name))
    chosen, types = [], set()
    for m in ranked:
        if len(chosen) < k and m.type not in types:
            chosen.append(m)
            types.add(m.type)
    for m in ranked:
        if len(chosen) < k and m not in chosen:
            chosen.append(m)
    return tuple(m.name for m in chosen)


def pick_ability(mon: Mon, season: Season) -> str | None:
    """First regular ability by slot, then hidden; skipping banned ones and ones that only hurt
    the holder in ways our engine does not simulate (Truant, Slow Start, ...)."""
    return next((a for a in mon.ability_order
                 if a not in season.bans.abilities and a not in HARMFUL_ABILITIES), None)


def candidates(season: Season, dex: Dex) -> list[Candidate]:
    out = []
    for mon in dex.mons.values():
        if not member_allowed(mon, season):
            continue
        ability = pick_ability(mon, season)
        attacks = usable_attacks(mon, season, dex)
        if ability is None or len(attacks) < max(season.team.min_damaging_moves, 1):
            continue
        out.append(Candidate(mon, ability, pick_moves(mon, attacks, season.team.max_moves)))
    return sorted(out, key=lambda c: c.name)
