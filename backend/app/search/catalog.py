"""Browse the snapshot: search, detail, season eligibility and "like this one, but…" matches.

Everything reads the in-memory Dex (no PokeAPI call, no write). Season eligibility is computed
from the season file with the same member-level rules as the validator, and always comes with
its reasons, so the UI can say *why* a Pokémon is out ("banned: legendary", "no legal damaging
move in scarlet-violet").

Related Pokémon:
    similarity = 0.5 × type Jaccard + 0.5 × cosine(base-stat vectors)
Only default forms of other species are candidates. `but` modifiers filter relative to the
source Pokémon (faster = higher Speed, bulkier = higher HP × (Def + SpD), stronger = higher best
attacking stat, lower_bst, different_type = no shared type, eligible = eligible this season).
Each match carries a short reason built from the same numbers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Literal

from app.rules.config import Season
from app.rules.dex import Dex, Mon

STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")
STAT_LABELS = {"hp": "HP", "atk": "Attack", "def": "Defense", "spa": "Sp. Atk", "spd": "Sp. Def", "spe": "Speed"}
Modifier = Literal["faster", "bulkier", "stronger", "lower_bst", "different_type", "eligible"]
MODIFIERS: tuple[str, ...] = Modifier.__args__
SortKey = Literal["relevance", "name", "bst", "speed"]
BST_GAP = 80   # a BST difference this large is named in the reason (same shape, much weaker)


def stats_dict(mon: Mon) -> dict[str, int]:
    return dict(zip(STAT_KEYS, mon.stats))


def bulk(mon: Mon) -> int:
    hp, _, df, _, sd, _ = mon.stats
    return hp * (df + sd)


def power(mon: Mon) -> int:
    return max(mon.stats[1], mon.stats[3])


def type_jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 0.0


def cosine(a: Iterable[float], b: Iterable[float]) -> float:
    a, b = list(a), list(b)
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


@dataclass(frozen=True)
class Eligibility:
    eligible: bool
    reasons: tuple[str, ...]   # empty when eligible


class Catalog:
    def __init__(self, dex: Dex):
        self.dex = dex
        self._elig: dict[str, dict[str, Eligibility]] = {}   # rules_hash -> name -> result
        self._hidden: dict[int, set[str]] = {}
        for r in dex.conn.execute("SELECT pokemon_id, ability FROM pokemon_ability WHERE is_hidden = 1"):
            self._hidden.setdefault(r[0], set()).add(r[1])

    # ------------------------------------------------------------------ eligibility
    def eligibility(self, mon: Mon, season: Season) -> Eligibility:
        cache = self._elig.setdefault(season.rules_hash, {})
        if mon.name not in cache:
            cache[mon.name] = self._eligibility(mon, season)
        return cache[mon.name]

    def _eligibility(self, mon: Mon, season: Season) -> Eligibility:
        """Member-level rules only (team-level caps depend on the rest of the team)."""
        b, lim = season.bans, season.limits.member_bst
        why: list[str] = []
        if season.team.default_form_only and not mon.is_default:
            why.append("not a default form")
        if mon.flags_unknown:
            why.append("classification data missing or disputed")
        why += [f"banned: {c.replace('_', ' ')}" for c in sorted(mon.categories & set(b.categories))]
        if mon.name in b.pokemon or mon.species in b.pokemon:
            why.append("banned this season")
        why += [f"banned type: {t}" for t in mon.types if t in b.types]
        if lim.min is not None and mon.bst < lim.min:
            why.append(f"BST {mon.bst} below the minimum {lim.min}")
        if lim.max is not None and mon.bst > lim.max:
            why.append(f"BST {mon.bst} above the maximum {lim.max}")
        if not any(a not in b.abilities for a in mon.abilities):
            why.append("every ability it can have is banned")
        learnable = self.dex.learnable(mon, season.learnset)
        damaging = sum(1 for n in learnable if n not in b.moves and self.dex.moves[n].is_damaging)
        if damaging < max(season.team.min_damaging_moves, 1):
            why.append(f"no legal damaging move in {season.learnset.version_group}")
        return Eligibility(not why, tuple(why))

    # ------------------------------------------------------------------ search
    def summary(self, mon: Mon, season: Season | None) -> dict:
        out = {"name": mon.name, "id": mon.id, "species": mon.species, "is_default": mon.is_default,
               "types": list(mon.types), "stats": stats_dict(mon), "bst": mon.bst}
        if season is not None:
            e = self.eligibility(mon, season)
            out["eligible"] = e.eligible
            out["ineligible_reasons"] = list(e.reasons)
        return out

    def search(self, season: Season, *, q: str = "", types: Iterable[str] = (), min_speed: int | None = None,
               bst_min: int | None = None, bst_max: int | None = None, eligible: bool | None = None,
               move: str | None = None, ability: str | None = None, forms: bool = False,
               sort: SortKey = "relevance", limit: int = 50, offset: int = 0) -> dict:
        """Filters combine with AND; `types` must all be on the Pokémon (one or two types).
        `move` = learnable under the season's learnset rules. Relevance: name prefix matches,
        then substring matches, each by BST descending."""
        q = q.strip().lower().replace(" ", "-")
        want = {t.lower() for t in types if t}
        hits = []
        for mon in self.dex.mons.values():
            if not forms and not mon.is_default:
                continue
            if q and q not in mon.name:
                continue
            if want and not want <= set(mon.types):
                continue
            spe, bst = mon.stats[5], mon.bst
            if (min_speed is not None and spe < min_speed) or (bst_min is not None and bst < bst_min) \
                    or (bst_max is not None and bst > bst_max):
                continue
            if ability and ability not in mon.abilities:
                continue
            if move and move not in self.dex.learnable(mon, season.learnset):
                continue
            if eligible is not None and self.eligibility(mon, season).eligible != eligible:
                continue
            hits.append(mon)
        keys = {
            "relevance": lambda m: (not (q and m.name.startswith(q)), -m.bst, m.name),
            "name": lambda m: m.name,
            "bst": lambda m: (-m.bst, m.name),
            "speed": lambda m: (-m.stats[5], m.name),
        }
        hits.sort(key=keys[sort])
        page = hits[offset:offset + limit]
        return {"total": len(hits), "offset": offset, "limit": limit,
                "items": [self.summary(m, season) for m in page]}

    # ------------------------------------------------------------------ detail
    def defense_profile(self, mon: Mon) -> dict[str, float]:
        """Damage multiplier taken from each attacking type (types alone, no abilities)."""
        out = {}
        for atk, row in sorted(self.dex.type_chart.items()):
            mult = 1.0
            for t in mon.types:
                mult *= row.get(t, 1.0)
            out[atk] = mult
        return out

    def detail(self, mon: Mon, season: Season) -> dict:
        learnable = self.dex.learnable(mon, season.learnset)
        moves = sorted((self.dex.moves[n] for n in learnable),
                       key=lambda m: (not m.is_damaging, -(m.power or 0), m.name))
        hidden = self._hidden.get(mon.id, set())
        forms = sorted(m.name for m in self.dex.mons.values() if m.species == mon.species and m.name != mon.name)
        prof = self.defense_profile(mon)
        return {
            **self.summary(mon, season),
            "season": season.season,
            "abilities": [{"name": a, "hidden": a in hidden, "banned": a in season.bans.abilities}
                          for a in mon.ability_order],
            "learnset_version": season.learnset.version_group,
            "moves": [{"name": m.name, "type": m.type, "power": m.power, "accuracy": m.accuracy,
                       "priority": m.priority, "damage_class": m.damage_class,
                       "banned": m.name in season.bans.moves} for m in moves],
            "weaknesses": {t: x for t, x in prof.items() if x > 1},
            "resistances": {t: x for t, x in prof.items() if x < 1},
            "other_forms": forms,
        }

    # ------------------------------------------------------------------ related
    def related(self, mon: Mon, season: Season, but: Iterable[str] = (), limit: int = 10) -> list[dict]:
        but = set(but)
        unknown = but - set(MODIFIERS)
        if unknown:
            raise ValueError(f"unknown modifier(s) {sorted(unknown)}; use {', '.join(MODIFIERS)}")
        out = []
        for other in self.dex.mons.values():
            if not other.is_default or other.species == mon.species:
                continue
            if "faster" in but and other.stats[5] <= mon.stats[5]:
                continue
            if "bulkier" in but and bulk(other) <= bulk(mon):
                continue
            if "stronger" in but and power(other) <= power(mon):
                continue
            if "lower_bst" in but and other.bst >= mon.bst:
                continue
            if "different_type" in but and set(other.types) & set(mon.types):
                continue
            if "eligible" in but and not self.eligibility(other, season).eligible:
                continue
            tj, cs = type_jaccard(mon.types, other.types), cosine(mon.stats, other.stats)
            out.append((0.5 * tj + 0.5 * cs, other, tj, cs))
        out.sort(key=lambda x: (-x[0], x[1].name))
        return [{**self.summary(o, season), "score": round(s, 4), "type_similarity": round(tj, 4),
                 "stat_similarity": round(cs, 4), "reason": self.reason(mon, o, cs, but)}
                for s, o, tj, cs in out[:limit]]

    @staticmethod
    def reason(src: Mon, other: Mon, cs: float, but: set[str]) -> str:
        """'shares Ground; similar stat shape; +25 Speed'. The deltas shown follow the modifiers,
        or the largest stat difference when none is given."""
        parts = []
        shared = [t.capitalize() for t in other.types if t in src.types]
        parts.append(f"shares {' and '.join(shared)}" if shared else
                     f"different type ({'/'.join(t.capitalize() for t in other.types)})")
        parts.append("similar stat shape" if cs >= 0.97 else "somewhat similar stats" if cs >= 0.9
                     else "different stat shape")
        a, b = stats_dict(src), stats_dict(other)
        deltas = []
        if "faster" in but:
            deltas.append(("spe", b["spe"] - a["spe"]))
        if "bulkier" in but:
            parts.append(f"bulk +{(bulk(other) - bulk(src)) * 100 // max(bulk(src), 1)}%")
        if "stronger" in but:
            k = "atk" if b["atk"] >= b["spa"] else "spa"
            deltas.append((k, b[k] - a[k]))
        if "lower_bst" in but or abs(other.bst - src.bst) >= BST_GAP:
            parts.append(f"BST {other.bst} ({other.bst - src.bst:+d})")
        if not deltas and not but & {"bulkier", "lower_bst"}:
            k = max(STAT_KEYS, key=lambda s: abs(b[s] - a[s]))
            if b[k] != a[k]:
                deltas.append((k, b[k] - a[k]))
        parts += [f"{d:+d} {STAT_LABELS[k]}" for k, d in deltas]
        return "; ".join(parts)
