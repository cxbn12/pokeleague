"""Battle stats from base stats and the season's `format` (level, IVs, EVs, nature).

Uses the main-series formula (Gen III onwards), the same one the evaluators' engine applies:

    HP    = floor((2*B + IV + floor(EV/4)) * L / 100) + L + 10
    other = floor((floor((2*B + IV + floor(EV/4)) * L / 100) + 5) * nature)

Season 1 is level 50, IV 31, EV 0, neutral nature (multiplier 1.0 on every stat). The format
comes from the season file, so a season that changes level or EVs needs no code change.
Shedinja is the one exception the games make: its HP is always 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from app.rules.config import BattleFormat
from app.rules.dex import Mon

FIXED_HP = {"shedinja": 1}

# Only "neutral" is allowed by BattleFormat today; the table is here so adding natures later is
# a config change plus one entry, not a formula change.
NATURE_MULTIPLIERS: dict[str, tuple[float, float, float, float, float]] = {
    "neutral": (1.0, 1.0, 1.0, 1.0, 1.0),  # atk, def, spa, spd, spe
}


@dataclass(frozen=True)
class Stats:
    hp: int
    atk: int
    def_: int
    spa: int
    spd: int
    spe: int

    def as_tuple(self) -> tuple[int, int, int, int, int, int]:
        return (self.hp, self.atk, self.def_, self.spa, self.spd, self.spe)


def _core(base: int, fmt: BattleFormat) -> int:
    return (2 * base + fmt.ivs + fmt.evs // 4) * fmt.level // 100


def hp_stat(base: int, fmt: BattleFormat) -> int:
    return _core(base, fmt) + fmt.level + 10


def other_stat(base: int, fmt: BattleFormat, nature: float = 1.0) -> int:
    return int((_core(base, fmt) + 5) * nature)


@lru_cache(maxsize=8192)
def battle_stats(mon: Mon, fmt: BattleFormat) -> Stats:
    """Level-adjusted stats for one Pokémon under one battle format. Cached: Mon and
    BattleFormat are both frozen, and the optimiser asks for the same pairs many times."""
    b_hp, b_atk, b_def, b_spa, b_spd, b_spe = mon.stats
    n_atk, n_def, n_spa, n_spd, n_spe = NATURE_MULTIPLIERS[fmt.nature]
    hp = FIXED_HP.get(mon.name, hp_stat(b_hp, fmt))
    return Stats(
        hp=hp,
        atk=other_stat(b_atk, fmt, n_atk),
        def_=other_stat(b_def, fmt, n_def),
        spa=other_stat(b_spa, fmt, n_spa),
        spd=other_stat(b_spd, fmt, n_spd),
        spe=other_stat(b_spe, fmt, n_spe),
    )
