"""The single team validator, shared by manual team building, the recommender and the export.

Returns every violation (not just the first) so the UI can show all problems at once, and always
reports the cap counts so the UI can show live "BST > 550: 1 / 1" counters.

Opponent teams are not bound by season rules (the brief: "Opponents do not follow these rules and
may include any Pokémon"). With role="opponent" only structure is checked: known Pokémon and moves,
team size and move count.
"""

from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.rules.config import Season
from app.rules.dex import Dex


class TeamMember(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot: int
    pokemon: str
    ability: str
    moves: list[str] = Field(default_factory=list)


class Team(BaseModel):
    """The submission format from the brief: {"season": "S1", "team": [{slot, pokemon, ability, moves}]}"""
    model_config = ConfigDict(extra="forbid")
    season: str
    team: list[TeamMember]


class Violation(BaseModel):
    code: str
    slot: int | None  # None for team-level violations
    message: str


class CapCount(BaseModel):
    gt: int
    max: int
    count: int
    members: list[str]
    ok: bool


class ValidationResult(BaseModel):
    legal: bool
    violations: list[Violation]
    cap_counts: list[CapCount]


def validate(team: Team, season: Season, dex: Dex,
             role: Literal["trainer", "opponent"] = "trainer") -> ValidationResult:
    v: list[Violation] = []

    def add(code: str, slot: int | None, message: str) -> None:
        v.append(Violation(code=code, slot=slot, message=message))

    members = sorted(team.team, key=lambda m: m.slot)
    size = season.team.size

    # ---- structure (applies to opponents too)
    if len(members) != size:
        add("TEAM_SIZE", None, f"team has {len(members)} members; this season requires {size}")
    slots = [m.slot for m in members]
    if slots != list(range(1, len(members) + 1)):
        add("INVALID_SLOTS", None, f"slots must be 1..{len(members)} with no gaps or repeats, got {slots}")
    if role == "trainer" and team.season != season.season:
        add("WRONG_SEASON", None, f"team is for season {team.season!r}, rules are for {season.season!r}")

    resolved = []
    for m in members:
        mon = dex.mon(m.pokemon)
        if mon is None:
            add("UNKNOWN_POKEMON", m.slot, f"unknown Pokémon '{m.pokemon}'")
            continue
        resolved.append((m, mon))
        if len(m.moves) > season.team.max_moves:
            add("TOO_MANY_MOVES", m.slot, f"{m.pokemon} has {len(m.moves)} moves; max {season.team.max_moves}")
        if len(set(m.moves)) != len(m.moves):
            add("DUPLICATE_MOVE", m.slot, f"{m.pokemon} lists a move twice")
        for move in m.moves:
            if move not in dex.moves:
                add("UNKNOWN_MOVE", m.slot, f"unknown move '{move}'")

    if role == "opponent":
        return ValidationResult(legal=not v, violations=v, cap_counts=[])

    # ---- per-member season rules
    bans = season.bans
    seen_species: dict[str, int] = {}
    for m, mon in resolved:
        s = m.slot
        if mon.species in seen_species:
            add("DUPLICATE", s, f"{m.pokemon} repeats species '{mon.species}' (slot {seen_species[mon.species]})")
        else:
            seen_species[mon.species] = s
        if season.team.default_form_only and not mon.is_default:
            add("NOT_DEFAULT_FORM", s, f"{m.pokemon} is not a default form")
        if mon.flags_unknown:
            add("UNKNOWN_CLASSIFICATION", s, f"{m.pokemon}: classification data is missing or disputed, "
                                             f"so it cannot be confirmed eligible")
        for cat in sorted(mon.categories & set(bans.categories)):
            add("BANNED_CATEGORY", s, f"{m.pokemon} is {cat.replace('_', ' ')}, which is banned")
        if m.pokemon in bans.pokemon or mon.species in bans.pokemon:
            add("BANNED_POKEMON", s, f"{m.pokemon} is banned this season")
        for t in mon.types:
            if t in bans.types:
                add("BANNED_TYPE", s, f"{m.pokemon} is {t}-type, which is banned")

        lim = season.limits.member_bst
        if lim.min is not None and mon.bst < lim.min:
            add("MEMBER_BST", s, f"{m.pokemon} BST {mon.bst} is below the minimum {lim.min}")
        if lim.max is not None and mon.bst > lim.max:
            add("MEMBER_BST", s, f"{m.pokemon} BST {mon.bst} is above the maximum {lim.max}")

        if m.ability not in mon.abilities:
            add("ILLEGAL_ABILITY", s, f"{m.pokemon} cannot have ability '{m.ability}'")
        elif m.ability in bans.abilities:
            add("BANNED_ABILITY", s, f"ability '{m.ability}' is banned")

        learnable = dex.learnable(mon, season.learnset)
        damaging = 0
        for move in m.moves:
            info = dex.moves.get(move)
            if info is None:
                continue  # already reported as UNKNOWN_MOVE
            if move not in learnable:
                add("ILLEGAL_MOVE", s, f"{m.pokemon} cannot learn '{move}' in {season.learnset.version_group}")
            elif move in bans.moves:
                add("BANNED_MOVE", s, f"move '{move}' is banned")
            elif info.is_damaging:
                damaging += 1
        if damaging < season.team.min_damaging_moves:
            add("NO_DAMAGING_MOVE", s, f"{m.pokemon} needs at least {season.team.min_damaging_moves} "
                                       f"legal damaging move(s), has {damaging}")

    # ---- team-level limits
    caps = []
    for cap in season.limits.bst_caps:
        over = [m.pokemon for m, mon in resolved if mon.bst > cap.gt]
        ok = len(over) <= cap.max
        caps.append(CapCount(gt=cap.gt, max=cap.max, count=len(over), members=over, ok=ok))
        if not ok:
            who = "1 member has" if len(over) == 1 else f"{len(over)} members have"
            add("BST_CAP", None, f"{who} BST over {cap.gt} (max {cap.max}): {', '.join(over)}")

    total_max = season.limits.total_bst_max
    if total_max is not None:
        total = sum(mon.bst for _, mon in resolved)
        if total > total_max:
            add("TOTAL_BST", None, f"team BST total {total} exceeds {total_max}")

    per_type = season.limits.max_per_type
    if per_type is not None:
        counts = Counter(t for _, mon in resolved for t in mon.types)
        for t, n in sorted(counts.items()):
            if n > per_type:
                add("TYPE_LIMIT", None, f"{n} members are {t}-type (max {per_type})")

    return ValidationResult(legal=not v, violations=v, cap_counts=caps)
