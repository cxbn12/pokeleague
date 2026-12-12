"""Response models: they document /openapi.json, from which the frontend's TypeScript types are
generated (frontend: npm run gen:api). FastAPI also checks every response against them."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.rules.config import Season
from app.rules.validator import CapCount, Team, ValidationResult, Violation


class Stats(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    hp: int
    atk: int
    def_: int = Field(alias="def")   # "def" is a Python keyword; FastAPI responds by alias
    spa: int
    spd: int
    spe: int


class PokemonSummary(BaseModel):
    name: str
    id: int
    species: str
    is_default: bool
    types: list[str]
    stats: Stats
    bst: int
    eligible: bool
    ineligible_reasons: list[str]


class SearchResponse(BaseModel):
    season_id: str
    total: int
    offset: int
    limit: int
    items: list[PokemonSummary]


class AbilityInfo(BaseModel):
    name: str
    hidden: bool
    banned: bool


class MoveInfo(BaseModel):
    name: str
    type: str
    power: int | None
    accuracy: int | None
    priority: int
    damage_class: str
    banned: bool


class PokemonDetail(PokemonSummary):
    season_id: str
    season: str
    abilities: list[AbilityInfo]
    learnset_version: str
    moves: list[MoveInfo]
    weaknesses: dict[str, float]
    resistances: dict[str, float]
    other_forms: list[str]


class RelatedPokemon(PokemonSummary):
    score: float
    type_similarity: float
    stat_similarity: float
    reason: str


class RelatedResponse(BaseModel):
    season_id: str
    source: str
    but: list[str]
    items: list[RelatedPokemon]


class DefaultSet(BaseModel):
    """A starting ability and moves for a team slot, chosen the way the recommender chooses them."""
    season_id: str
    pokemon: str
    ability: str
    moves: list[str]


class ValidateResponse(BaseModel):
    season_id: str
    rules_hash: str
    legal: bool
    violations: list[Violation]
    cap_counts: list[CapCount]


class SeasonInfo(BaseModel):
    """A season file (id = file stem); `error` instead of the rules when the file is invalid."""
    id: str
    season: str | None = None
    rules_hash: str | None = None
    rules: Season | None = None
    error: str | None = None


class SeasonsResponse(BaseModel):
    current: str
    seasons: list[SeasonInfo]


class Health(BaseModel):
    status: str
    engine_version: str
    snapshot_version: str
    current_season: str
    seasons: list[str]
    league_runs: dict[str, int]


class RecommendEvaluation(BaseModel):
    win_rate: float
    fitness: float
    games: int
    start_fitness: float | None
    per_opponent: dict[str, float]


class RecommendResponse(BaseModel):
    status: Literal["ok", "infeasible", "timeout_no_legal_team"]
    source: Literal["precomputed", "cache", "search"]
    season_id: str
    season: str
    rules_hash: str
    engine_version: str
    snapshot_version: str
    method: str
    reason: str
    team: Team | None
    validation: ValidationResult | None
    timings: dict
    evaluation: RecommendEvaluation | None
    evals: int
    battles: int
    accepted: list[dict]
    runtime_s: float
