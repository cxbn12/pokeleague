"""Cooperative time budget for the recommender, plus per-stage timings.

The Season 2 run must return a legal team within 120 s on 2 vCPU / 4 GB. We run in one process
and every loop checks the deadline itself (no threads to kill, no signals): the search keeps the
best legal team found so far and returns it as soon as `expired()` is true.

    dl = Deadline(total=110)
    with dl.stage("candidates"):
        ...
    with dl.stage("search", budget=60) as st:      # at most 60 s, never past the overall deadline
        while not st.expired():
            ...
    dl.report()  # {"total_s": .., "budget_s": 110, "stages": {"candidates": .., "search": ..}}

A stage's `budget` caps that stage only; the overall deadline always wins. The clock is
injectable so tests can run "110 seconds" instantly.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Callable, Iterator

DEFAULT_TOTAL_S = 110.0   # 10 s of headroom under the 120 s limit for start-up, export and I/O


class Deadline:
    def __init__(self, total: float = DEFAULT_TOTAL_S, clock: Callable[[], float] = time.monotonic,
                 _end: float | None = None):
        if total <= 0:
            raise ValueError("total must be positive")
        self.clock = clock
        self.total = total
        self.start = clock()
        self.end = self.start + total if _end is None else min(_end, self.start + total)
        self.timings: dict[str, float] = {}

    def elapsed(self) -> float:
        return self.clock() - self.start

    def remaining(self) -> float:
        return max(0.0, self.end - self.clock())

    def expired(self) -> bool:
        return self.clock() >= self.end

    def sub(self, budget: float) -> "Deadline":
        """A child deadline: `budget` seconds from now, but never later than this one."""
        child = Deadline(max(budget, 1e-9), self.clock, _end=self.end)
        child.timings = self.timings   # stages started on the child are reported by the parent
        return child

    @contextmanager
    def stage(self, name: str, budget: float | None = None) -> Iterator["Deadline"]:
        """Time a named stage; yields a deadline for it (a child if `budget` is given).
        Repeated stage names add up."""
        dl = self.sub(budget) if budget is not None else self
        t0 = self.clock()
        try:
            yield dl
        finally:
            self.timings[name] = round(self.timings.get(name, 0.0) + self.clock() - t0, 4)

    def report(self) -> dict:
        return {"total_s": round(self.elapsed(), 4), "budget_s": self.total,
                "expired": self.expired(), "stages": dict(self.timings)}
