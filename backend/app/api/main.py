"""PokéLeague HTTP API.

    uvicorn app.api.main:app --reload            # from backend/; docs at /docs

Browse     GET  /api/pokemon, /api/pokemon/{name}, /api/pokemon/{name}/related, /api/types
Rules      GET  /api/seasons, /api/seasons/{id};  POST /api/teams/validate
Recommend  POST /api/recommend
Battle     GET  /api/opponents;  POST /api/battles (one game, synchronous)
League     POST /api/league-runs -> 202 {job_id};  GET /api/league-runs/{job_id}
Ops        GET  /api/health

Every rules check goes through app.rules.validator.validate, the same function the export and
the recommender use, so the UI, the API and season1-team.json can never disagree.
Browse requests only read the in-memory snapshot. Recommendations run one at a time (a second
request gets 429) and are cached per (rules, snapshot, engine, settings); the current season's
committed export is served as the precomputed default. League runs go to a bounded process
pool (app/jobs.py).
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError

from app import db
from app.api.schemas import (BattleResponse, DefaultSet, Health, LeagueRunJob, OpponentInfo, PokemonDetail,
                             RecommendResponse, RelatedResponse, SearchResponse, SeasonInfo, SeasonsResponse,
                             ValidateResponse)
from app.api.state import AppState
from app.battle.abilities import simulated
from app.battle.engine import ENGINE_VERSION, simulate
from app.battle.explain import summarize
from app.jobs import Busy, LeagueRuns
from app.recommender.candidates import pick_ability, pick_moves, usable_attacks
from app.recommender.deadline import DEFAULT_TOTAL_S, Deadline
from app.recommender.search import recommend
from app.rules.config import ConfigError, Season
from app.rules.validator import Team, TeamMember, ValidationResult, validate
from app.search.catalog import MODIFIERS, SortKey

RECOMMEND_DEFAULT_S = 20.0


# ---------------------------------------------------------------- request bodies
class ValidateRequest(BaseModel):
    team: Team
    season_id: str | None = Field(None, description="season file id (default: from team.season)")


class RecommendRequest(BaseModel):
    season_id: str | None = None
    budget_s: float = Field(RECOMMEND_DEFAULT_S, gt=0, le=DEFAULT_TOTAL_S)
    seed: int = 0
    max_evals: int | None = Field(None, ge=1)
    fresh: bool = Field(False, description="skip the precomputed export and the cache")


class OpponentTeam(BaseModel):
    name: str = "custom"
    team: list[TeamMember]


class BattleRequest(BaseModel):
    team: Team
    season_id: str | None = None
    opponent_id: str | None = Field(None, description="from GET /api/opponents")
    opponent: OpponentTeam | None = Field(None, description="or a custom opponent (any Pokémon)")
    seed: int = 7


class LeagueRunRequest(BaseModel):
    team: Team
    season_id: str | None = None
    pool: Literal["holdout", "optimization", "sample"] = "holdout"
    games: int = Field(50, ge=1, le=200)


# ---------------------------------------------------------------- app
def create_app(state: AppState | None = None, runs: LeagueRuns | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.pl = state or AppState()
        app.state.runs = runs or LeagueRuns(app.state.pl.db_path)
        app.state.rec_lock = threading.Lock()
        app.state.rec_cache = {}
        yield
        app.state.runs.shutdown()

    app = FastAPI(title="PokéLeague API", version=ENGINE_VERSION, lifespan=lifespan)
    origins = [o for o in os.environ.get("POKELEAGUE_CORS", "http://localhost:5173").split(",") if o]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])

    def st(request: Request) -> AppState:
        return request.app.state.pl

    def season_or_error(s: AppState, season_id: str | None) -> tuple[str, Season]:
        sid = (season_id or s.current_season).lower()
        try:
            return sid, s.seasons.get(sid)
        except KeyError:
            raise HTTPException(404, f"unknown season '{sid}'; known: {', '.join(s.seasons.ids())}") from None
        except ConfigError as e:
            raise HTTPException(422, f"season file is invalid: {e}") from None

    def team_season(s: AppState, team: Team, season_id: str | None) -> tuple[str, Season]:
        return season_or_error(s, season_id or team.season)

    def mon_or_404(s: AppState, name: str):
        mon = s.dex.lookup(name)       # also accepts a species name, e.g. mimikyu -> mimikyu-disguised
        if mon is None:
            raise HTTPException(404, f"unknown Pokémon '{name}'")
        return mon

    # ------------------------------------------------------------ ops
    @app.get("/api/health", response_model=Health)
    def health(request: Request):
        s = st(request)
        return {"status": "ok", "engine_version": ENGINE_VERSION, "snapshot_version": s.snapshot_version,
                "current_season": s.current_season, "seasons": s.seasons.ids(),
                "league_runs": request.app.state.runs.counts()}

    # ------------------------------------------------------------ browse
    @app.get("/api/types", response_model=list[str])
    def types(request: Request):
        return sorted(t for t in st(request).dex.type_chart if t not in ("stellar", "unknown", "shadow"))

    @app.get("/api/pokemon", response_model=SearchResponse)
    def search(request: Request,
               q: str = "",
               type: Annotated[list[str], Query(description="one or two types; all must match")] = [],  # noqa: A002, B006
               min_speed: Annotated[int | None, Query(ge=0)] = None,
               bst_min: Annotated[int | None, Query(ge=0)] = None,
               bst_max: Annotated[int | None, Query(ge=0)] = None,
               season: str | None = None,
               eligible: bool | None = Query(None, description="true: only Pokémon eligible this season"),
               move: str | None = None, ability: str | None = None,
               forms: bool = Query(False, description="include non-default forms"),
               sort: SortKey = "relevance",
               limit: Annotated[int, Query(ge=1, le=200)] = 50,
               offset: Annotated[int, Query(ge=0)] = 0):
        s = st(request)
        sid, rules = season_or_error(s, season)
        out = s.catalog.search(rules, q=q, types=type, min_speed=min_speed, bst_min=bst_min, bst_max=bst_max,
                               eligible=eligible, move=move, ability=ability, forms=forms, sort=sort,
                               limit=limit, offset=offset)
        return {"season_id": sid, **out}

    @app.get("/api/pokemon/{name}", response_model=PokemonDetail)
    def detail(name: str, request: Request, season: str | None = None):
        s = st(request)
        sid, rules = season_or_error(s, season)
        return {"season_id": sid, **s.catalog.detail(mon_or_404(s, name), rules)}

    @app.get("/api/pokemon/{name}/default-set", response_model=DefaultSet)
    def default_set(name: str, request: Request, season: str | None = None):
        """Ability and moves for a new team slot: the recommender's picks (best STAB and coverage
        moves, an ability our engine handles), falling back to the first ability when every
        ability is banned or harmful, so the validator can then explain what is wrong."""
        s = st(request)
        sid, rules = season_or_error(s, season)
        mon = mon_or_404(s, name)
        ability = pick_ability(mon, rules) or (mon.ability_order[0] if mon.ability_order else "")
        moves = pick_moves(mon, usable_attacks(mon, rules, s.dex), rules.team.max_moves)
        return {"season_id": sid, "pokemon": mon.name, "ability": ability, "moves": list(moves)}

    @app.get("/api/pokemon/{name}/related", response_model=RelatedResponse)
    def related(name: str, request: Request,
                but: Annotated[list[str], Query(description=f"any of: {', '.join(MODIFIERS)}")] = [],  # noqa: B006
                season: str | None = None,
                limit: Annotated[int, Query(ge=1, le=50)] = 10):
        s = st(request)
        sid, rules = season_or_error(s, season)
        mon = mon_or_404(s, name)
        try:
            items = s.catalog.related(mon, rules, but, limit)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return {"season_id": sid, "source": mon.name, "but": but, "items": items}

    # ------------------------------------------------------------ rules
    @app.get("/api/seasons", response_model=SeasonsResponse)
    def seasons(request: Request):
        s = st(request)
        return {"current": s.current_season, "seasons": [s.seasons.describe(i) for i in s.seasons.ids()]}

    @app.get("/api/seasons/{season_id}", response_model=SeasonInfo)
    def season_detail(season_id: str, request: Request):
        s = st(request)
        season_or_error(s, season_id)
        return s.seasons.describe(season_id.lower())

    @app.post("/api/teams/validate", response_model=ValidateResponse)
    def validate_team(body: ValidateRequest, request: Request):
        s = st(request)
        sid, rules = team_season(s, body.team, body.season_id)
        result: ValidationResult = validate(body.team, rules, s.dex)
        return {"season_id": sid, "rules_hash": rules.rules_hash, **result.model_dump()}

    # ------------------------------------------------------------ recommend
    def precomputed(s: AppState, sid: str, rules: Season) -> dict | None:
        """The committed export for the current season, if it is still legal under its rules."""
        if sid != s.current_season:
            return None
        digits = "".join(ch for ch in rules.season if ch.isdigit())
        path = db.REPO_ROOT / f"season{digits}-team.json"
        try:
            team = Team.model_validate(json.loads(path.read_text()))
        except (OSError, json.JSONDecodeError, ValidationError):
            return None
        check = validate(team, rules, s.dex)
        if not check.legal:
            return None
        return {"status": "ok", "method": "precomputed", "reason": f"committed export {path.name}",
                "team": team.model_dump(mode="json"), "validation": check.model_dump(), "timings": {},
                "evaluation": None, "evals": 0, "battles": 0, "accepted": []}

    @app.post("/api/recommend", response_model=RecommendResponse)
    def recommend_team(body: RecommendRequest, request: Request):
        s = st(request)
        sid, rules = season_or_error(s, body.season_id)
        key = (rules.rules_hash, s.snapshot_version, ENGINE_VERSION, body.budget_s, body.seed, body.max_evals)
        base = {"season_id": sid, "season": rules.season, "rules_hash": rules.rules_hash,
                "engine_version": ENGINE_VERSION, "snapshot_version": s.snapshot_version}
        if not body.fresh:
            pre = precomputed(s, sid, rules)
            if pre:
                return {**base, **pre, "source": "precomputed", "runtime_s": 0.0}
            hit = request.app.state.rec_cache.get(key)
            if hit:
                return {**base, **hit, "source": "cache"}
        lock: threading.Lock = request.app.state.rec_lock
        if not lock.acquire(blocking=False):
            raise HTTPException(429, "a recommendation is already running; try again when it finishes")
        try:
            t0 = time.perf_counter()
            rec = recommend(rules, s.dex, s.pool("optimization"), Deadline(body.budget_s),
                            max_evals=body.max_evals, seed=body.seed)
            ev = rec.evaluation
            out = {"status": rec.status, "method": rec.method, "reason": rec.reason,
                   "team": rec.team.model_dump(mode="json") if rec.team else None,
                   "validation": rec.validation.model_dump() if rec.validation else None,
                   "timings": rec.timings,
                   "evaluation": {"win_rate": ev.win_rate, "fitness": ev.fitness, "games": ev.games,
                                  "start_fitness": rec.start_fitness, "per_opponent": ev.per_opponent}
                   if ev else None,
                   "evals": rec.evals, "battles": rec.battles, "accepted": rec.accepted,
                   "runtime_s": round(time.perf_counter() - t0, 3)}
        finally:
            lock.release()
        if rec.status == "ok":
            request.app.state.rec_cache[key] = out
        return {**base, **out, "source": "search"}

    # ------------------------------------------------------------ battle
    @app.get("/api/opponents", response_model=list[OpponentInfo])
    def opponents(request: Request):
        return [{"id": e.id, "pool": e.pool, "name": e.opponent.name, "style": e.opponent.style,
                 "team": e.opponent.team} for e in st(request).opponents.values()]

    @app.post("/api/battles", response_model=BattleResponse)
    def battle(body: BattleRequest, request: Request):
        s = st(request)
        sid, rules = team_season(s, body.team, body.season_id)
        if body.opponent is not None:
            opp_name, opp_team = body.opponent.name, [m.model_dump() for m in body.opponent.team]
            opp_check = validate(Team(season=rules.season, team=body.opponent.team), rules, s.dex, role="opponent")
            if not opp_check.legal:  # opponents may use any Pokémon, but the names must exist
                raise HTTPException(422, {"message": "opponent team is not playable",
                                          "violations": [v.model_dump() for v in opp_check.violations]})
        elif body.opponent_id in s.opponents:
            o = s.opponents[body.opponent_id].opponent
            opp_name, opp_team = o.name, o.team
        else:
            raise HTTPException(404 if body.opponent_id else 422,
                                f"unknown opponent '{body.opponent_id}'" if body.opponent_id
                                else "give opponent_id or opponent")
        check = validate(body.team, rules, s.dex)
        entries = [m.model_dump() for m in body.team.team]
        try:
            result = simulate(entries, opp_team, s.dex, rules.format, seed=body.seed)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        summarize(result)
        ignored = sorted({e["ability"] for e in entries + list(opp_team)
                          if e.get("ability") and not simulated(e["ability"])})
        return {"season_id": sid, "opponent": {"id": body.opponent_id, "name": opp_name, "team": opp_team},
                "validation": check.model_dump(), "abilities_not_simulated": ignored, **result.to_dict()}

    # ------------------------------------------------------------ league runs
    @app.post("/api/league-runs", status_code=202, response_model=LeagueRunJob)
    def start_league_run(body: LeagueRunRequest, request: Request):
        s = st(request)
        sid, rules = team_season(s, body.team, body.season_id)
        check = validate(body.team, rules, s.dex)
        if not check.legal:
            raise HTTPException(422, {"message": f"team is not legal in {sid}",
                                      "violations": [v.model_dump() for v in check.violations]})
        opps = s.pool(body.pool)
        if not opps:
            raise HTTPException(404, f"opponent pool '{body.pool}' is empty")
        entries = [m.model_dump() for m in sorted(body.team.team, key=lambda m: m.slot)]
        runs: LeagueRuns = request.app.state.runs
        try:
            job = runs.submit(request.client.host if request.client else "local", entries, rules, opps,
                              body.pool, body.games, s.snapshot_version,
                              meta={"season_id": sid, "pool": body.pool, "games": body.games,
                                    "opponents": len(opps)})
        except Busy as e:
            raise HTTPException(429, str(e)) from None
        return runs.to_dict(job)

    @app.get("/api/league-runs/{job_id}", response_model=LeagueRunJob)
    def league_run(job_id: str, request: Request):
        runs: LeagueRuns = request.app.state.runs
        job = runs.get(job_id)
        if job is None:
            raise HTTPException(404, f"unknown job '{job_id}'")
        return runs.to_dict(job)

    @app.exception_handler(ConfigError)
    async def config_error(request: Request, exc: ConfigError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    return app


app = create_app()
