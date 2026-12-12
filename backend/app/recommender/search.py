"""The recommender: legal team first, then simulation-guided improvement under a deadline.

    rec = recommend(season, dex, opponents, Deadline(110))

Stages (each timed in rec.timings):
  1. candidates    eligible Pokémon with a legal ability and moveset
  2. feasibility   a first legal team, or proof that none exists (feasibility.py);
                   from here on there is always a legal team to return
  3. scoring       member/team scores, shortlist, greedy start team (scoring.py)
  4. search        hill-climb: propose a neighbour (swap one member for a shortlist candidate,
                   or swap two slots, which changes the lead and the order), check the team
                   limits, play it against every optimisation opponent on the SAME seeds as the
                   current team (common random numbers: differences come from the team, not
                   from luck), keep it only if it does strictly better.
                   M (games per opponent) starts small and doubles after a run of proposals
                   without improvement, re-scoring the current team, so the remaining time buys
                   precision instead of more noisy comparisons.
  5. final check   the validator re-checks the exact team returned.

Stops at the deadline or after max_evals team evaluations (max_evals makes an export
reproducible across machines; the deadline protects the live 2-minute run).
Fitness = win rate (draw = half a win) + 0.001 x mean knockout margin (a tie-breaker).
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Sequence

from app.battle.engine import ENGINE_VERSION, simulate
from app.recommender.candidates import Candidate, candidates
from app.recommender.deadline import Deadline
from app.recommender.feasibility import first_legal_team, to_team
from app.recommender.scoring import Scored, fits, greedy_team, score_candidates, shortlist
from app.rules.config import Season
from app.rules.dex import Dex
from app.rules.validator import Team, ValidationResult, validate

Status = Literal["ok", "infeasible", "timeout_no_legal_team"]

M_START = 4               # games per opponent at the start
M_MAX = 64
STALE_TO_GROW = 60        # proposals without improvement before M doubles
SWAP_SHARE = 0.75         # share of proposals that swap a member (the rest reorder)
FINAL_RESERVE_S = 1.0     # time kept back for the final validation and export


@dataclass(frozen=True)
class Opponent:
    name: str
    team: list[dict]
    style: str = ""


def load_opponents(paths: Sequence[Path]) -> list[Opponent]:
    """Opponent files: {"name", "style"?, "team": [{slot, pokemon, ability, moves}]}.
    Directories are expanded to their *.json files, sorted by name (stable seeds)."""
    files: list[Path] = []
    for p in paths:
        files += sorted(p.glob("*.json")) if p.is_dir() else [p]
    out = []
    for f in files:
        data = json.loads(f.read_text())
        out.append(Opponent(data.get("name", f.stem), data["team"], data.get("style", "")))
    return out


@dataclass
class Evaluation:
    fitness: float
    win_rate: float
    games: int
    per_opponent: dict[str, float]


@dataclass
class Recommendation:
    status: Status
    season: str
    team: Team | None = None
    validation: ValidationResult | None = None
    members: list[Candidate] = field(default_factory=list)
    method: str = ""                 # how the returned team was obtained
    reason: str = ""
    start_fitness: float | None = None
    evaluation: Evaluation | None = None
    evals: int = 0
    battles: int = 0
    games_per_opponent: int = 0
    accepted: list[dict] = field(default_factory=list)   # [{eval, change, fitness}]
    timings: dict = field(default_factory=dict)
    engine_version: str = ENGINE_VERSION


def evaluate(members: Sequence[Candidate], opponents: Sequence[Opponent], season: Season, dex: Dex,
             m: int, seed_base: int = 0) -> Evaluation:
    """Play every opponent m times. Seeds depend only on (seed_base, opponent index, game index),
    so every team is compared on exactly the same games. The search uses seed_base 0; reports
    use a different base so they are measured on games the search never saw."""
    entries = [c.as_entry(i + 1) for i, c in enumerate(members)]
    wins = 0.0
    margin = 0
    per: dict[str, float] = {}
    for j, opp in enumerate(opponents):
        w = 0.0
        for g in range(m):
            r = simulate(entries, opp.team, dex, season.format, seed=seed_base + 1000 * j + g)
            w += 1.0 if r.winner == "p1" else 0.5 if r.winner is None else 0.0
            fainted = {"p1": 0, "p2": 0}
            for e in r.events:
                if e.kind == "FAINT":
                    fainted[e.side] += 1
            margin += fainted["p2"] - fainted["p1"]
        per[opp.name] = w / m
        wins += w
    games = m * len(opponents)
    return Evaluation(wins / games + 0.001 * margin / games, wins / games, games, per)


def _describe(before: list[Scored], after: list[Scored]) -> str:
    if {s.name for s in before} == {s.name for s in after}:
        return "order: " + " > ".join(s.name for s in after)
    out = next(s.name for s in before if s not in after)
    inn = next(s.name for s in after if s not in before)
    return f"swap {out} -> {inn}"


def _propose(team: list[Scored], pool: list[Scored], season: Season, rng: random.Random) -> list[Scored] | None:
    n = len(team)
    if rng.random() < SWAP_SHARE:
        i = rng.randrange(n)
        rest = team[:i] + team[i + 1:]
        options = [s for s in pool if s not in team and fits(rest, s, season)]
        if not options:
            return None
        new = list(team)
        new[i] = rng.choice(options)
        return new
    if n < 2:
        return None
    i, j = rng.sample(range(n), 2)
    new = list(team)
    new[i], new[j] = new[j], new[i]
    return new


def recommend(season: Season, dex: Dex, opponents: Sequence[Opponent], deadline: Deadline | None = None,
              *, max_evals: int | None = None, seed: int = 0, shortlist_k: int = 3) -> Recommendation:
    dl = deadline or Deadline()
    rec = Recommendation(status="timeout_no_legal_team", season=season.season)

    def finish(members: list[Candidate], method: str) -> Recommendation:
        with dl.stage("final_check"):
            team = to_team(season, members)
            check = validate(Team.model_validate(team.model_dump(mode="json")), season, dex)
        if not check.legal:   # never return an illegal team: the search and validator disagree
            raise AssertionError(f"recommender produced an illegal team: {check.violations}")
        rec.status, rec.team, rec.validation, rec.members, rec.method = "ok", team, check, members, method
        rec.timings = dl.report()
        return rec

    with dl.stage("candidates"):
        cands = candidates(season, dex)
    with dl.stage("feasibility"):
        first = first_legal_team(cands, season, dex, dl)
    if first.status != "ok":
        rec.status, rec.reason, rec.timings = first.status, first.reason, dl.report()
        return rec
    fallback = list(first.members)

    with dl.stage("scoring"):
        scored = score_candidates(cands, season, dex)
        by_name = {s.name: s for s in scored}
        pool = shortlist(scored, k=shortlist_k)
        start = greedy_team(pool, season, fill=scored)
        method = "greedy"
        if start is None or not validate(to_team(season, [s.cand for s in start]), season, dex).legal:
            start, method = [by_name[c.name] for c in fallback], first.method
    if not opponents or dl.remaining() <= FINAL_RESERVE_S:
        rec.reason = "no opponents to simulate against" if not opponents else "no time left to simulate"
        return finish([s.cand for s in start], method)

    rng = random.Random(seed)
    m = M_START
    with dl.stage("search"):
        current = start
        cur_eval = evaluate([s.cand for s in current], opponents, season, dex, m)
        rec.start_fitness = round(cur_eval.fitness, 4)
        rec.evals, rec.battles = 1, cur_eval.games
        stale = 0
        while dl.remaining() > FINAL_RESERVE_S and (max_evals is None or rec.evals < max_evals):
            cand = _propose(current, pool, season, rng)
            if cand is None:
                stale += 1
                continue
            ev = evaluate([s.cand for s in cand], opponents, season, dex, m)
            rec.evals += 1
            rec.battles += ev.games
            if ev.fitness > cur_eval.fitness:
                rec.accepted.append({"eval": rec.evals, "change": _describe(current, cand),
                                     "fitness": round(ev.fitness, 4), "games_per_opponent": m})
                current, cur_eval, stale = cand, ev, 0
                method = "hill-climb"
            else:
                stale += 1
            if stale >= STALE_TO_GROW and m < M_MAX:
                m *= 2
                cur_eval = evaluate([s.cand for s in current], opponents, season, dex, m)
                rec.evals += 1
                rec.battles += cur_eval.games
                stale = 0
    rec.evaluation, rec.games_per_opponent = cur_eval, m
    return finish([s.cand for s in current], method)
