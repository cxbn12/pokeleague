"""Find a first legal team quickly, or prove there is none.

Fast path (lowest-BST six). When the only team-level rules are cumulative BST caps
("at most k members with BST > t") and an optional total-BST maximum, the six lowest-BST distinct
candidates minimise the count above every threshold and the total at the same time. If they
break a rule, no other choice of six can satisfy it, so the rules are proven infeasible.
This needs the candidates to be de-duplicated by species and each to have a legal moveset,
which candidates() guarantees.

Backtracking (any team-level rule, including max_per_type). Members are tried in ascending BST
order, as combinations (never the same set twice), and a branch is cut as soon as it cannot
lead to a legal team:
  - species already used, a BST cap or the type limit would be exceeded;
  - cap look-ahead: every later candidate has BST >= the next one, so if that BST is over a
    cap's threshold, all remaining slots would count against the cap;
  - total-BST look-ahead: the smallest possible BSTs for the remaining slots (prefix sums);
  - type look-ahead: each remaining member uses at least one type slot, so the spare room under
    max_per_type among types still available must cover the remaining slots;
  - not enough candidates left.
Exhausting the search proves the rules infeasible. The deadline is checked every 1,000 nodes (~1 ms);
if it expires first, the status is "timeout_no_legal_team" (never reported as infeasible).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.recommender.candidates import Candidate
from app.recommender.deadline import Deadline
from app.rules.config import Season
from app.rules.dex import Dex
from app.rules.validator import Team, ValidationResult, validate

Status = Literal["ok", "infeasible", "timeout_no_legal_team"]


@dataclass
class FeasibilityResult:
    status: Status
    team: Team | None = None
    validation: ValidationResult | None = None
    method: str = ""
    reason: str = ""
    members: list[Candidate] = field(default_factory=list)


def caps_only(season: Season) -> bool:
    """True when every team-level rule is monotone in BST (fast path is exact)."""
    return season.limits.max_per_type is None


def to_team(season: Season, members: list[Candidate]) -> Team:
    return Team.model_validate({"season": season.season,
                                "team": [c.as_entry(i + 1) for i, c in enumerate(members)]})


def lowest_bst_team(cands: list[Candidate], season: Season, dex: Dex) -> FeasibilityResult:
    by_species: dict[str, Candidate] = {}
    for c in sorted(cands, key=lambda c: (c.mon.bst, c.name)):
        by_species.setdefault(c.mon.species, c)
    pool = sorted(by_species.values(), key=lambda c: (c.mon.bst, c.name))
    size = season.team.size
    if len(pool) < size:
        return FeasibilityResult("infeasible", method="lowest-bst",
                                 reason=f"only {len(pool)} eligible species; the team needs {size}")
    members = pool[:size]
    team = to_team(season, members)
    result = validate(team, season, dex)
    if result.legal:
        return FeasibilityResult("ok", team, result, "lowest-bst", members=members)
    reasons = "; ".join(v.message for v in result.violations)
    return FeasibilityResult("infeasible", None, result, "lowest-bst",
                             reason=f"even the {size} lowest-BST eligible members break the rules: {reasons}")


class _Timeout(Exception):
    pass


def backtrack_team(cands: list[Candidate], season: Season, dex: Dex,
                   deadline: Deadline | None = None, check_every: int = 1000) -> FeasibilityResult:
    lim, size = season.limits, season.team.size
    pool = sorted(cands, key=lambda c: (c.mon.bst, c.name))
    n = len(pool)
    bst = [c.mon.bst for c in pool]
    prefix = [0]
    for b in bst:
        prefix.append(prefix[-1] + b)
    caps = list(lim.bst_caps)
    k = lim.max_per_type
    # types offered by candidates at index >= i (for the type look-ahead)
    types_from: list[frozenset[str]] = [frozenset()] * (n + 1)
    acc: set[str] = set()
    for i in range(n - 1, -1, -1):
        acc |= set(pool[i].mon.types)
        types_from[i] = frozenset(acc)

    team: list[int] = []
    species: set[str] = set()
    cap_count = [0] * len(caps)
    type_count: dict[str, int] = {}
    nodes = 0

    def promising(nxt: int, total: int) -> bool:
        if lim.total_bst_max is not None and total > lim.total_bst_max:
            return False
        r = size - len(team)
        if r == 0:
            return True
        if n - nxt < r:
            return False
        for ci, cap in enumerate(caps):
            if bst[nxt] > cap.gt and cap_count[ci] + r > cap.max:
                return False
        if lim.total_bst_max is not None and total + prefix[nxt + r] - prefix[nxt] > lim.total_bst_max:
            return False
        if k is not None and sum(k - type_count.get(t, 0) for t in types_from[nxt]) < r:
            return False
        return True

    def dfs(start: int, total: int) -> bool:
        nonlocal nodes
        if len(team) == size:
            return True
        for i in range(start, n):
            nodes += 1
            if deadline is not None and nodes % check_every == 0 and deadline.expired():
                raise _Timeout
            c = pool[i]
            if n - i < size - len(team):
                return False
            if c.mon.species in species:
                continue
            hits = [bst[i] > cap.gt for cap in caps]
            if any(h and cap_count[ci] + 1 > caps[ci].max for ci, h in enumerate(hits)):
                continue
            if k is not None and any(type_count.get(t, 0) + 1 > k for t in c.mon.types):
                continue
            # take c
            team.append(i)
            species.add(c.mon.species)
            for ci, h in enumerate(hits):
                cap_count[ci] += h
            for t in c.mon.types:
                type_count[t] = type_count.get(t, 0) + 1
            if promising(i + 1, total + bst[i]) and dfs(i + 1, total + bst[i]):
                return True
            # undo
            team.pop()
            species.discard(c.mon.species)
            for ci, h in enumerate(hits):
                cap_count[ci] -= h
            for t in c.mon.types:
                type_count[t] -= 1
        return False

    try:
        found = promising(0, 0) and dfs(0, 0)
    except _Timeout:
        return FeasibilityResult("timeout_no_legal_team", method="backtracking",
                                 reason=f"deadline reached after {nodes} search nodes without a legal team")
    if not found:
        how = (f"exhaustive search ({nodes} nodes) found none" if nodes
               else "ruled out before searching (not enough room under the type limit, BST caps or total)")
        return FeasibilityResult("infeasible", method="backtracking", reason=f"no legal team exists: {how}")
    members = [pool[i] for i in team]
    t = to_team(season, members)
    result = validate(t, season, dex)
    if not result.legal:  # the search and the validator disagree: a bug, never ship the team
        raise AssertionError(f"backtracking produced an illegal team: {result.violations}")
    return FeasibilityResult("ok", t, result, "backtracking", members=members)


def first_legal_team(cands: list[Candidate], season: Season, dex: Dex,
                     deadline: Deadline | None = None) -> FeasibilityResult:
    """Exact fast path when only BST rules apply, backtracking otherwise."""
    if caps_only(season):
        return lowest_bst_team(cands, season, dex)
    return backtrack_team(cands, season, dex, deadline)
