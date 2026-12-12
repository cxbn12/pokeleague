"""Win rates with uncertainty, shared by the evaluation script and the API's league runs."""

from __future__ import annotations

import math

EVAL_SEED_BASE = 1_000_000   # report seeds: a range the search (seeds 0..~64,000) never uses
Z95 = 1.959964


def wilson(wins: float, n: int, z: float = Z95) -> tuple[float, float]:
    """95% Wilson score interval for a win rate (draws counted as half a win)."""
    if n == 0:
        return (0.0, 1.0)
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def rate_cell(rate: float, n: int) -> dict:
    """{"win_rate", "ci95", "games"}, rounded for reports."""
    lo, hi = wilson(rate * n, n)
    return {"win_rate": round(rate, 4), "ci95": [round(lo, 4), round(hi, 4)], "games": n}
