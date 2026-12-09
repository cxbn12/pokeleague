"""Find a first legal team quickly, or prove there is none.

Fast path (lowest-BST six). When the only team-level rules are cumulative BST caps
("at most k members with BST > t") and an optional total-BST maximum, the six lowest-BST distinct
candidates minimise the count above every threshold and the total at the same time. If they
break a rule, no other choice of six can satisfy it, so the rules are proven infeasible.
This needs the candidates to be de-duplicated by species and each to have a legal moveset,
which candidates() guarantees.

Other team-level rules (e.g. max_per_type) break that argument; they use backtracking (task 3.3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.recommender.candidates import Candidate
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


def first_legal_team(cands: list[Candidate], season: Season, dex: Dex) -> FeasibilityResult:
    if caps_only(season):
        return lowest_bst_team(cands, season, dex)
    raise NotImplementedError("team-composition rules (max_per_type) need backtracking: task 3.3")
