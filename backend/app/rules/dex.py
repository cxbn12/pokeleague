"""In-memory view of the snapshot used by the validator and the recommender.

Loads the small tables once (about 1,400 Pokémon, 850 moves) and resolves learnsets lazily per
(Pokémon, learnset rules), so validating thousands of candidate teams stays cheap.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from functools import lru_cache

from app.rules.config import LearnsetRules


@dataclass(frozen=True)
class Mon:
    id: int
    name: str
    species: str
    is_default: bool
    bst: int
    stats: tuple[int, int, int, int, int, int]  # hp, atk, def, spa, spd, spe
    types: tuple[str, ...]
    abilities: frozenset[str]
    ability_order: tuple[str, ...]             # regular abilities by slot, then hidden
    categories: frozenset[str]                  # legendary / mythical / paradox / ultra_beast
    flags_unknown: bool


@dataclass(frozen=True)
class Move:
    id: int
    name: str
    type: str
    power: int | None
    accuracy: int | None
    priority: int
    damage_class: str  # physical / special / status
    pp: int | None

    @property
    def is_damaging(self) -> bool:
        return self.damage_class in ("physical", "special")


class Dex:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        # The API shares one Dex, and so one connection, across its request threads. sqlite3
        # connections must not run two queries at once, and learnsets are cached for the life
        # of the process, so every query after start-up goes through this lock.
        self.lock = threading.RLock()
        self._default_of: dict[str, str] | None = None
        abilities: dict[int, list[str]] = {}
        for r in conn.execute(
            "SELECT pokemon_id, ability FROM pokemon_ability ORDER BY pokemon_id, is_hidden, slot"
        ):
            abilities.setdefault(r[0], []).append(r[1])

        self.mons: dict[str, Mon] = {}
        for r in conn.execute(
            """SELECT p.*, f.is_legendary, f.is_mythical, f.is_paradox, f.is_ultra_beast, f.flags_unknown
               FROM pokemon p JOIN pokemon_flags f ON f.id = p.id"""
        ):
            cats = {c for c, on in (("legendary", r["is_legendary"]), ("mythical", r["is_mythical"]),
                                    ("paradox", r["is_paradox"]), ("ultra_beast", r["is_ultra_beast"])) if on}
            self.mons[r["name"]] = Mon(
                id=r["id"], name=r["name"], species=r["species"], is_default=bool(r["is_default"]),
                bst=r["bst"], stats=(r["hp"], r["atk"], r["def"], r["spa"], r["spd"], r["spe"]),
                types=tuple(t for t in (r["type1"], r["type2"]) if t),
                abilities=frozenset(abilities.get(r["id"], ())),
                ability_order=tuple(abilities.get(r["id"], ())),
                categories=frozenset(cats), flags_unknown=bool(r["flags_unknown"]),
            )

        self.moves: dict[str, Move] = {
            r["name"]: Move(r["id"], r["name"], r["type"], r["power"], r["accuracy"], r["priority"],
                            r["damage_class"], r["pp"])
            for r in conn.execute("SELECT * FROM move")
        }
        self._move_by_id = {m.id: m for m in self.moves.values()}
        self.vg_order = {r["name"]: r["ord"] for r in conn.execute("SELECT name, ord FROM version_group")}
        # attacking type -> defending type -> multiplier (0, 0.5, 1 or 2); missing pairs mean 1
        self.type_chart: dict[str, dict[str, float]] = {}
        for r in conn.execute("SELECT attacking, defending, multiplier FROM type_chart"):
            self.type_chart.setdefault(r[0], {})[r[1]] = r[2]

    def mon(self, name: str) -> Mon | None:
        return self.mons.get(name)

    def lookup(self, name: str) -> Mon | None:
        """A Pokémon by its exact name, else a species name resolved to its default form, so
        "mimikyu" finds "mimikyu-disguised". For browsing only: teams use exact names."""
        name = name.strip().lower()
        if name in self.mons:
            return self.mons[name]
        if self._default_of is None:
            self._default_of = {m.species: m.name for m in self.mons.values() if m.is_default}
        return self.mons.get(self._default_of.get(name, ""))

    def learnable(self, mon: Mon, rules: LearnsetRules) -> frozenset[str]:
        """Move names the Pokémon may use under the season's learnset rules."""
        return self._learnable(mon.id, rules.version_group, rules.policy)

    @lru_cache(maxsize=None)
    def _learnable(self, pokemon_id: int, version_group: str, policy: str) -> frozenset[str]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT DISTINCT move_id, version_group FROM learnset WHERE pokemon_id = ?", (pokemon_id,)
            ).fetchall()
        by_vg: dict[str, set[int]] = {}
        for move_id, vg in rows:
            by_vg.setdefault(vg, set()).add(move_id)
        chosen = by_vg.get(version_group)
        if chosen is None and policy == "fallback" and by_vg:
            latest = max(by_vg, key=lambda vg: self.vg_order.get(vg, -1))
            chosen = by_vg[latest]
        return frozenset(self._move_by_id[m].name for m in (chosen or ()) if m in self._move_by_id)
