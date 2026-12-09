"""Season rules as configuration (seasons/*.yaml).

The brief: the team builder must take the rules as configuration, "at least bans and tier caps,
plus anything else you think a league is likely to change". Everything a season can change lives
here; nothing season-specific is hard-coded elsewhere.

Fail loudly, never silently:
- unknown keys are rejected (extra="forbid"), so a misspelt rule cannot be ignored;
- `bans` and `limits` are required, so a new season file cannot forget them;
- check_references() verifies every name the config mentions exists in the snapshot, so a typo
  in a ban list cannot silently ban nothing.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Category = Literal["legendary", "mythical", "paradox", "ultra_beast"]


class ConfigError(ValueError):
    """The season file is invalid. The message names the file and the offending key."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BattleFormat(_Strict):
    level: int = Field(50, ge=1, le=100)
    ivs: int = Field(31, ge=0, le=31)
    evs: int = Field(0, ge=0, le=252)
    nature: Literal["neutral"] = "neutral"


class TeamRules(_Strict):
    size: int = Field(6, ge=1, le=6)
    max_moves: int = Field(4, ge=1, le=4)
    min_damaging_moves: int = Field(1, ge=0, le=4)
    default_form_only: bool = True

    @model_validator(mode="after")
    def _damaging_fits(self) -> "TeamRules":
        if self.min_damaging_moves > self.max_moves:
            raise ValueError("min_damaging_moves cannot exceed max_moves")
        return self


class Bans(_Strict):
    categories: tuple[Category, ...] = ()
    pokemon: tuple[str, ...] = ()      # variety or species names
    moves: tuple[str, ...] = ()
    abilities: tuple[str, ...] = ()
    types: tuple[str, ...] = ()


class BstCap(_Strict):
    gt: int = Field(ge=0)              # counts members with BST strictly greater than gt
    max: int = Field(ge=0)


class BstRange(_Strict):
    min: int | None = Field(None, ge=0)
    max: int | None = Field(None, ge=0)


class Limits(_Strict):
    bst_caps: tuple[BstCap, ...] = ()  # cumulative: each cap is checked independently
    member_bst: BstRange = BstRange()
    total_bst_max: int | None = Field(None, ge=0)
    max_per_type: int | None = Field(None, ge=1)


class LearnsetRules(_Strict):
    version_group: str = "scarlet-violet"
    policy: Literal["strict", "fallback"] = "strict"


class Season(_Strict):
    season: str
    format: BattleFormat = BattleFormat()
    team: TeamRules = TeamRules()
    bans: Bans
    limits: Limits
    learnset: LearnsetRules = LearnsetRules()

    @property
    def rules_hash(self) -> str:
        """Stable hash of the normalised rules; used as a cache key for recommendations."""
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


def parse_season(raw: dict, source: str = "<season>") -> Season:
    try:
        return Season.model_validate(raw)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors())
        raise ConfigError(f"{source}: {problems}") from None


def load_season(path: str | Path, conn: sqlite3.Connection | None = None) -> Season:
    """Load a season file. With a snapshot connection, also verify every referenced name."""
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: not valid YAML ({e})") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: expected a mapping at the top level")
    season = parse_season(raw, str(path))
    if conn is not None:
        problems = check_references(season, conn)
        if problems:
            raise ConfigError(f"{path}: " + "; ".join(problems))
    return season


def check_references(season: Season, conn: sqlite3.Connection) -> list[str]:
    """Names in the config that do not exist in the snapshot (typos would otherwise ban nothing)."""

    def missing(sql: str, names: tuple[str, ...]) -> list[str]:
        known = {r[0] for r in conn.execute(sql)}
        return [n for n in names if n not in known]

    problems = []
    b = season.bans
    checks = [
        ("bans.pokemon", "SELECT name FROM pokemon UNION SELECT name FROM species", b.pokemon),
        ("bans.moves", "SELECT name FROM move", b.moves),
        ("bans.abilities", "SELECT DISTINCT ability FROM pokemon_ability", b.abilities),
        ("bans.types", "SELECT DISTINCT attacking FROM type_chart", b.types),
        ("learnset.version_group", "SELECT name FROM version_group", (season.learnset.version_group,)),
    ]
    for key, sql, names in checks:
        unknown = missing(sql, names)
        if unknown:
            problems.append(f"{key}: unknown name(s) {unknown}")
    return problems
