"""League runs: a team plays a whole opponent pool in the background.

The local stand-in for the production queue (README: Redis + worker pool):
- a ProcessPoolExecutor with MAX_WORKERS processes, so CPU-bound battles never block the
  browse API (threads would hold the GIL); each worker opens the snapshot once;
- a bounded backlog: at most MAX_PENDING jobs queued or running, else Busy (HTTP 429);
- at most PER_CLIENT pending jobs per client, else Busy;
- results cached by (team, season rules, pool, games, engine, snapshot): a repeat run is
  answered at once as a done job with cached=True;
- a per-job timeout: a job running longer than JOB_TIMEOUT_S is reported as failed. A process
  pool cannot cancel a running call, so the worker finishes and its result is dropped.

States: queued -> running -> done | failed. Job ids are random; finished jobs are kept for the
last KEEP_FINISHED jobs.
"""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import Executor, Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app import db
from app.battle.engine import ENGINE_VERSION
from app.recommender.candidates import Candidate
from app.recommender.search import Opponent, evaluate
from app.recommender.uncertainty import EVAL_SEED_BASE, rate_cell
from app.rules.config import Season
from app.rules.dex import Dex

MAX_WORKERS = 2
MAX_PENDING = 8
PER_CLIENT = 2
JOB_TIMEOUT_S = 60.0
KEEP_FINISHED = 500

JobStatus = Literal["queued", "running", "done", "failed"]


class Busy(Exception):
    """Too many pending jobs, overall or for this client."""


# ---------------------------------------------------------------- worker side
_dex: Dex | None = None


def _init_worker(snapshot: str) -> None:
    global _dex
    _dex = Dex(db.connect(snapshot))


def run_league(entries: list[dict], season: Season, opponents: list[Opponent], games: int,
               dex: Dex | None = None) -> dict:
    """Play every opponent `games` times on the report seeds; win rates with 95% intervals."""
    dex = dex or _dex
    started = time.time()
    members = [Candidate(dex.mon(e["pokemon"]), e["ability"], tuple(e["moves"]))
               for e in sorted(entries, key=lambda e: e["slot"])]
    ev = evaluate(members, opponents, season, dex, games, seed_base=EVAL_SEED_BASE)
    return {**rate_cell(ev.win_rate, ev.games),
            "per_opponent": [{"opponent": o.name, "style": o.style, **rate_cell(ev.per_opponent[o.name], games)}
                             for o in opponents],
            "engine_version": ENGINE_VERSION, "seed_base": EVAL_SEED_BASE,
            "worker_s": round(time.time() - started, 3)}


# ---------------------------------------------------------------- API side
@dataclass
class Job:
    id: str
    client: str
    key: str
    created: float
    future: Future | None = None
    result: dict | None = None
    error: str | None = None
    cached: bool = False
    first_seen_running: float | None = None
    finished: float | None = None
    meta: dict = field(default_factory=dict)

    def status(self) -> JobStatus:
        if self.error:
            return "failed"
        if self.result is not None:
            return "done"
        return "running" if self.first_seen_running is not None else "queued"


class LeagueRuns:
    def __init__(self, snapshot: str | Path, executor: Executor | None = None, *, max_pending: int = MAX_PENDING,
                 per_client: int = PER_CLIENT, timeout_s: float = JOB_TIMEOUT_S):
        self.snapshot = str(snapshot)
        self._executor = executor
        self.max_pending, self.per_client, self.timeout_s = max_pending, per_client, timeout_s
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self.cache: dict[str, dict] = {}
        self._lock = threading.Lock()

    @property
    def executor(self) -> Executor:
        if self._executor is None:   # started on first use, so importing the app spawns nothing
            # spawn on every OS: the same behaviour on macOS and Linux, and no fork of a threaded server
            self._executor = ProcessPoolExecutor(MAX_WORKERS, mp_context=multiprocessing.get_context("spawn"),
                                                 initializer=_init_worker, initargs=(self.snapshot,))
        return self._executor

    def _submit(self, *args) -> Future:
        """Submit to the pool; if a worker died and broke the pool, start a new pool once."""
        try:
            return self.executor.submit(run_league, *args)
        except BrokenProcessPool:
            self._executor = None
            return self.executor.submit(run_league, *args)

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def cache_key(entries: list[dict], season: Season, pool: str, games: int, snapshot_version: str) -> str:
        payload = json.dumps([entries, season.rules_hash, pool, games, ENGINE_VERSION, snapshot_version],
                             sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()[:20]

    def _refresh(self, job: Job) -> None:
        """Update a job from its future (called with the lock held)."""
        f = job.future
        if f is None or job.status() in ("done", "failed"):
            return
        if f.done():
            try:
                job.result = f.result()
                self.cache[job.key] = job.result
            except Exception as e:  # noqa: BLE001 - reported to the client as a failed job
                job.error = f"{type(e).__name__}: {e}"
            job.finished = time.time()
        elif f.running() or job.first_seen_running is not None:
            job.first_seen_running = job.first_seen_running or time.time()
            if time.time() - job.first_seen_running > self.timeout_s:
                job.error, job.finished = f"timed out after {self.timeout_s:g} s", time.time()

    def counts(self) -> dict[str, int]:
        with self._lock:
            for j in self.jobs.values():
                self._refresh(j)
            out = {"queued": 0, "running": 0, "done": 0, "failed": 0}
            for j in self.jobs.values():
                out[j.status()] += 1
            return out

    def submit(self, client: str, entries: list[dict], season: Season, opponents: list[Opponent],
               pool: str, games: int, snapshot_version: str, meta: dict | None = None) -> Job:
        key = self.cache_key(entries, season, pool, games, snapshot_version)
        now = time.time()
        with self._lock:
            job = Job(uuid.uuid4().hex[:12], client, key, now, meta=meta or {})
            if key in self.cache:
                job.result, job.cached, job.finished = self.cache[key], True, now
            else:
                for j in self.jobs.values():
                    self._refresh(j)
                pending = [j for j in self.jobs.values() if j.status() in ("queued", "running")]
                if len(pending) >= self.max_pending:
                    raise Busy(f"{len(pending)} league runs are already waiting; try again shortly")
                if sum(j.client == client for j in pending) >= self.per_client:
                    raise Busy(f"you already have {self.per_client} league runs pending")
                job.future = self._submit(entries, season, opponents, games)
            self.jobs[job.id] = job
            while len(self.jobs) > KEEP_FINISHED:
                oldest = next(iter(self.jobs.values()))
                if oldest.status() in ("queued", "running"):
                    break
                self.jobs.popitem(last=False)
            return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self.jobs.get(job_id)
            if job:
                self._refresh(job)
            return job

    @staticmethod
    def to_dict(job: Job) -> dict:
        now = job.finished or time.time()
        return {"job_id": job.id, "status": job.status(), "cached": job.cached, **job.meta,
                "queued_s": round((job.first_seen_running or now) - job.created, 3),
                "result": job.result, "error": job.error}
