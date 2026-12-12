"""Deadline helper, driven by a fake clock so no test actually waits."""

import time

import pytest

from app.recommender.deadline import Deadline


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def tick(self, s):
        self.now += s


def test_remaining_and_expiry():
    c = FakeClock()
    dl = Deadline(total=110, clock=c)
    assert dl.remaining() == 110 and not dl.expired()
    c.tick(109.5)
    assert dl.remaining() == pytest.approx(0.5) and not dl.expired()
    c.tick(0.5)
    assert dl.expired() and dl.remaining() == 0
    c.tick(10)
    assert dl.remaining() == 0 and dl.elapsed() == pytest.approx(120)


def test_stage_budget_never_outlives_the_overall_deadline():
    c = FakeClock()
    dl = Deadline(total=10, clock=c)
    with dl.stage("search", budget=60) as st:
        assert st.remaining() == pytest.approx(10)     # capped by the parent
        c.tick(10)
        assert st.expired() and dl.expired()
    c2 = FakeClock()
    dl2 = Deadline(total=100, clock=c2)
    with dl2.stage("shortlist", budget=5) as st:
        c2.tick(6)
        assert st.expired() and not dl2.expired()     # the stage ends, the run goes on


def test_stage_timings_add_up_and_are_reported():
    c = FakeClock()
    dl = Deadline(total=110, clock=c)
    with dl.stage("candidates"):
        c.tick(0.25)
    for _ in range(3):
        with dl.stage("simulate"):
            c.tick(1.0)
    with dl.stage("search", budget=50) as st:
        with st.stage("inner"):                      # stages on a child show up in the parent
            c.tick(2)
    rep = dl.report()
    assert rep["stages"] == {"candidates": 0.25, "simulate": 3.0, "inner": 2.0, "search": 2.0}
    assert rep["total_s"] == pytest.approx(5.25) and rep["budget_s"] == 110 and not rep["expired"]


def test_stage_is_timed_even_when_it_raises():
    c = FakeClock()
    dl = Deadline(total=5, clock=c)
    with pytest.raises(RuntimeError):
        with dl.stage("boom"):
            c.tick(1)
            raise RuntimeError
    assert dl.timings["boom"] == 1


def test_rejects_non_positive_total():
    with pytest.raises(ValueError):
        Deadline(total=0)


def test_real_clock_short_deadline():
    dl = Deadline(total=0.05)
    spins = 0
    while not dl.expired():
        spins += 1
    assert spins > 0 and 0.05 <= dl.elapsed() < 0.5
    assert time.monotonic() >= dl.end
