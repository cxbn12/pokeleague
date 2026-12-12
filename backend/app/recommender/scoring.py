"""Cheap scoring: rank candidates and teams without running battles.

Member score (each feature is a percentile within the season's candidate pool, so the weights
mean the same thing whatever the season's bans do to the pool):
  offense   best expected damage of its moveset against a neutral reference target
            (real damage formula: attack stat, power, accuracy, STAB)
  speed     level-adjusted Speed: who moves first decides most knockouts in our engine
  bulk      HP x average of Defense and Sp. Def
  coverage  how many of the 18 types its moves hit super-effectively

Team score = mean member score
           + coverage bonus  (share of the 18 types at least one member hits super-effectively)
           - weakness penalty (for each attacking type, members weak to it beyond 2)
           + attack mix bonus (physical and special attackers both present)

Shortlist: top K per (primary type, speed tier, BST tier). The BST tier is how many of the
season's caps the member counts against, so the shortlist keeps strong low-BST members to fill
capped slots, not only similar high-BST picks.

greedy_team() builds the best-scoring team that the season's team limits allow; the search
(task 3.4) starts from it and the validator stays the final authority.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from app.battle.damage import ABILITY_IMMUNITIES, Side, effectiveness, expected_damage
from app.battle.stats import Stats, battle_stats, hp_stat, other_stat
from app.recommender.candidates import Candidate
from app.rules.config import Season
from app.rules.dex import Dex

BATTLE_TYPES = ("normal", "fire", "water", "electric", "grass", "ice", "fighting", "poison", "ground",
                "flying", "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy")

MEMBER_WEIGHTS = {"offense": 0.40, "speed": 0.25, "bulk": 0.25, "coverage": 0.10}
TEAM_COVERAGE_W = 0.30
TEAM_WEAKNESS_W = 0.10      # per member beyond SHARED_WEAKNESS_OK weak to the same type
SHARED_WEAKNESS_OK = 2
TEAM_MIX_W = 0.05
REFERENCE_BASE = 80         # reference target: base 80 in every stat, no type


@dataclass(frozen=True)
class Scored:
    cand: Candidate
    stats: Stats
    offense: float              # expected damage vs the reference target
    se_types: frozenset[str]    # types its moves hit super-effectively
    weak_to: frozenset[str]     # attacking types that hit it super-effectively
    attack_class: str           # "physical" or "special": the class of its best move
    caps_hit: int               # how many BST caps it counts against
    score: float = 0.0          # member score, 0..1

    @property
    def name(self) -> str:
        return self.cand.name


def _percentiles(values: list[float]) -> list[float]:
    """Rank-based percentile in 0..1; ties share the average rank."""
    n = len(values)
    if n == 1:
        return [1.0]
    order = sorted(range(n), key=lambda i: values[i])
    pct = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        p = ((i + j) / 2) / (n - 1)
        for k in range(i, j + 1):
            pct[order[k]] = p
        i = j + 1
    return pct


def _reference(season: Season) -> Side:
    b, f = REFERENCE_BASE, season.format
    o = other_stat(b, f)
    return Side((), Stats(hp_stat(b, f), o, o, o, o, o))


def score_candidates(cands: list[Candidate], season: Season, dex: Dex) -> list[Scored]:
    chart, fmt = dex.type_chart, season.format
    ref = _reference(season)
    caps = season.limits.bst_caps
    raw = []
    for c in cands:
        st = battle_stats(c.mon, fmt)
        me = Side(c.mon.types, st, c.ability)
        moves = [dex.moves[m] for m in c.moves if dex.moves[m].is_damaging and dex.moves[m].power]
        best = max(moves, key=lambda m: expected_damage(m, me, ref, fmt.level, chart))
        offense = expected_damage(best, me, ref, fmt.level, chart)
        se = frozenset(d for d in BATTLE_TYPES for m in moves if chart.get(m.type, {}).get(d, 1.0) > 1)
        immune = ABILITY_IMMUNITIES.get(c.ability or "")
        weak = frozenset(a for a in BATTLE_TYPES
                         if a != immune and effectiveness(a, c.mon.types, chart) > 1)
        raw.append(Scored(c, st, offense, se, weak, best.damage_class,
                          sum(c.mon.bst > cap.gt for cap in caps)))

    feats = {
        "offense": _percentiles([s.offense for s in raw]),
        "speed": _percentiles([s.stats.spe for s in raw]),
        "bulk": _percentiles([s.stats.hp * (s.stats.def_ + s.stats.spd) / 2 for s in raw]),
        "coverage": _percentiles([len(s.se_types) for s in raw]),
    }
    out = []
    for i, s in enumerate(raw):
        score = sum(w * feats[k][i] for k, w in MEMBER_WEIGHTS.items())
        out.append(Scored(**{**s.__dict__, "score": round(score, 6)}))
    return sorted(out, key=lambda s: (-s.score, s.name))


def team_score(members: list[Scored]) -> float:
    if not members:
        return 0.0
    base = sum(m.score for m in members) / len(members)
    covered = set().union(*(m.se_types for m in members))
    weak = defaultdict(int)
    for m in members:
        for t in m.weak_to:
            weak[t] += 1
    penalty = sum(max(0, n - SHARED_WEAKNESS_OK) for n in weak.values())
    classes = {m.attack_class for m in members}
    return (base + TEAM_COVERAGE_W * len(covered) / len(BATTLE_TYPES)
            - TEAM_WEAKNESS_W * penalty + (TEAM_MIX_W if len(classes) == 2 else 0.0))


def speed_tier(spe: int, cut_lo: int, cut_hi: int) -> str:
    return "slow" if spe < cut_lo else "fast" if spe >= cut_hi else "mid"


def shortlist(scored: list[Scored], k: int = 3) -> list[Scored]:
    """Top k per (primary type, speed tier, BST tier); `scored` must be sorted best first."""
    speeds = sorted(s.stats.spe for s in scored)
    lo, hi = speeds[len(speeds) // 3], speeds[2 * len(speeds) // 3]
    kept, count = [], defaultdict(int)
    for s in scored:
        key = (s.cand.mon.types[0], speed_tier(s.stats.spe, lo, hi), s.caps_hit)
        if count[key] < k:
            count[key] += 1
            kept.append(s)
    return kept


# ---------------------------------------------------------------- team limits, incrementally

def fits(members: list[Scored], new: Scored, season: Season) -> bool:
    """Can `new` join without breaking a team-level limit? (Member-level rules were applied
    when the candidates were built.)"""
    lim = season.limits
    if any(m.cand.mon.species == new.cand.mon.species for m in members):
        return False
    team = members + [new]
    for cap in lim.bst_caps:
        if sum(m.cand.mon.bst > cap.gt for m in team) > cap.max:
            return False
    if lim.total_bst_max is not None and sum(m.cand.mon.bst for m in team) > lim.total_bst_max:
        return False
    if lim.max_per_type is not None:
        for t in new.cand.mon.types:
            if sum(t in m.cand.mon.types for m in team) > lim.max_per_type:
                return False
    return True


def can_complete(members: list[Scored], by_bst: list[Scored], season: Season) -> bool:
    """Greedy lowest-BST fill of the remaining slots. Exact for BST caps and totals (the
    lowest-BST argument in feasibility.py); a heuristic once max_per_type is involved."""
    team = list(members)
    for s in by_bst:
        if len(team) >= season.team.size:
            break
        if s not in team and fits(team, s, season):
            team.append(s)
    return len(team) >= season.team.size


def greedy_team(pool: list[Scored], season: Season, fill: list[Scored] | None = None) -> list[Scored] | None:
    """Add, one at a time, the member that raises the team score most while the rest of the
    team can still be completed legally. `fill` (default: pool) supplies low-BST members for
    the completion check. Returns members best-first, or None if no legal team was found."""
    size = season.team.size
    by_bst = sorted(fill or pool, key=lambda s: (s.cand.mon.bst, s.name))
    team: list[Scored] = []
    while len(team) < size:
        best, best_val = None, None
        for s in pool:
            if s in team or not fits(team, s, season):
                continue
            val = team_score(team + [s])
            if (best_val is None or val > best_val) and can_complete(team + [s], by_bst, season):
                best, best_val = s, val
        if best is None:
            return None
        team.append(best)
    return team
