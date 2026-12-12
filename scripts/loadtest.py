#!/usr/bin/env python3
"""Small load test of a running stack, for the launch plan and cost estimate.

    docker compose up -d && python3 scripts/loadtest.py            (default http://localhost:8080)
    python3 scripts/loadtest.py --base http://localhost:8080 --seconds 10 --out reports/loadtest

Standard library only, so it runs from any machine with Python 3.9+. Three phases:

1. Browse: a mix of search, detail, related and type requests at rising concurrency,
   giving requests per second and p50/p95/p99 latency.
2. League-run cost: one uncached league run (6 held-out opponents x N games), giving the
   worker time per battle. This is the number the worker pool is sized from.
3. Mixed: browse load while many simulated trainers keep the league-run queue full. This
   checks the launch-plan assumption that queue wait rises first and browsing stays fast,
   because browsing reads the in-memory snapshot and battles run in separate processes.

Each simulated trainer sends its own X-Forwarded-For address, so the per-client limit
applies per trainer as it would behind the real load balancer.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TYPES = ["normal", "fire", "water", "grass", "electric", "ice", "fighting", "poison", "ground", "flying",
         "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy"]
NAMES = ["garchomp", "dugtrio", "dragapult", "tauros", "pikachu", "charizard", "gengar", "lucario",
         "snorlax", "excadrill", "hydreigon", "rillaboom", "mimikyu-disguised", "pawmot", "metang", "staraptor"]


def browse_url(rng: random.Random) -> str:
    """One request from the browse mix: mostly search, then detail, related and types."""
    r = rng.random()
    if r < 0.45:
        q = rng.choice(["", "gar", "chomp", "dug", "drag", "a"])
        t = rng.choice(TYPES)
        speed = rng.choice([0, 60, 90, 110])
        return f"/api/pokemon?q={q}&type={t}&min_speed={speed}&eligible={rng.choice(['true', 'false'])}&limit=24"
    if r < 0.75:
        return f"/api/pokemon/{rng.choice(NAMES)}"
    if r < 0.95:
        but = rng.choice(["faster", "bulkier", "stronger", "lower_bst", "different_type", "eligible"])
        return f"/api/pokemon/{rng.choice(NAMES)}/related?but={but}&but=eligible&limit=8"
    return "/api/types"


def call(base: str, path: str, body: dict | None = None, client: str | None = None,
         timeout: float = 30) -> tuple[int, dict | None, float]:
    headers = {"content-type": "application/json"} if body is not None else {}
    if client:
        headers["X-Forwarded-For"] = client
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers, method="POST" if body is not None else "GET")
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            status = resp.status
    except urllib.error.HTTPError as e:
        data, status = e.read(), e.code
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return 0, None, time.perf_counter() - start
    elapsed = time.perf_counter() - start
    try:
        return status, json.loads(data), elapsed
    except ValueError:
        return status, None, elapsed


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))]


def browse(base: str, concurrency: int, seconds: float, seed: int = 0) -> dict:
    """Closed loop: `concurrency` users, each sending the next request as soon as one returns."""
    stop = time.perf_counter() + seconds
    latencies: list[float] = []
    errors = 0
    lock = threading.Lock()

    def user(i: int) -> None:
        nonlocal errors
        rng = random.Random(seed * 1000 + i)
        while time.perf_counter() < stop:
            status, _, elapsed = call(base, browse_url(rng))
            with lock:
                if status == 200:
                    latencies.append(elapsed)
                else:
                    errors += 1

    started = time.perf_counter()
    with ThreadPoolExecutor(concurrency) as pool:
        list(pool.map(user, range(concurrency)))
    wall = time.perf_counter() - started
    ms = [x * 1000 for x in latencies]
    return {"concurrency": concurrency, "requests": len(ms), "errors": errors,
            "rps": round(len(ms) / wall, 1), "p50_ms": round(pct(ms, 50), 1),
            "p95_ms": round(pct(ms, 95), 1), "p99_ms": round(pct(ms, 99), 1)}


def wait_job(base: str, job: dict, timeout: float = 180) -> dict:
    deadline = time.time() + timeout
    while job["status"] in ("queued", "running") and time.time() < deadline:
        time.sleep(0.2)
        _, job, _ = call(base, f"/api/league-runs/{job['job_id']}")
    return job


def fresh(team: dict, rng: random.Random) -> dict:
    """The same six members in a new slot order. League results are cached per team and game
    count, so a new order makes the API do the work again at the same cost per battle."""
    members = [dict(m) for m in team["team"]]
    rng.shuffle(members)
    for slot, m in enumerate(members, 1):
        m["slot"] = slot
    return {**team, "team": members}


def league_cost(base: str, team: dict, games: int, rng: random.Random) -> dict:
    """One uncached league run with `games` per held-out opponent; retries if it hit the cache."""
    for _ in range(5):
        start = time.perf_counter()
        status, job, _ = call(base, "/api/league-runs",
                              {"team": fresh(team, rng), "pool": "holdout", "games": games},
                              client=f"10.9.{rng.randrange(250)}.1")
        if status != 202:
            raise SystemExit(f"league run refused: HTTP {status} {job}")
        if not job["cached"]:
            break
    if status != 202:
        raise SystemExit(f"league run refused: HTTP {status} {job}")
    job = wait_job(base, job)
    total = time.perf_counter() - start
    res = job.get("result") or {}
    battles = res.get("games") or games * job.get("opponents", 6)
    return {"games_per_opponent": games, "battles": battles, "cached": job["cached"],
            "status": job["status"], "end_to_end_s": round(total, 2), "worker_s": res.get("worker_s"),
            "worker_ms_per_battle": round(1000 * res["worker_s"] / battles, 2) if res.get("worker_s") else None,
            "win_rate": res.get("win_rate")}


def mixed(base: str, team: dict, seconds: float, trainers: int, browse_concurrency: int, games: int) -> dict:
    """Browse load while `trainers` simulated users keep submitting uncached league runs."""
    stop = time.time() + seconds
    outcome = {"accepted": 0, "rejected_429": 0, "failed": 0, "done": 0}
    queued: list[float] = []
    turnaround: list[float] = []
    lock = threading.Lock()
    cache_hits = 0

    def trainer(i: int) -> None:
        nonlocal cache_hits
        rng = random.Random(f"trainer-{i}-{time.time()}")
        while time.time() < stop:
            # a new slot order and game count each time, so every run is new work, not a cache hit
            g = games - rng.randrange(40)
            t0 = time.perf_counter()
            status, job, _ = call(base, "/api/league-runs",
                                  {"team": fresh(team, rng), "pool": "holdout", "games": g},
                                  client=f"10.1.{i // 250}.{i % 250 + 1}")
            if status == 429:
                with lock:
                    outcome["rejected_429"] += 1
                time.sleep(1.0)               # a polite client backs off before retrying
                continue
            if status != 202:
                with lock:
                    outcome["failed"] += 1
                continue
            with lock:
                outcome["accepted"] += 1
                cache_hits += job["cached"]
            job = wait_job(base, job)
            with lock:
                if job["status"] == "done":
                    outcome["done"] += 1
                    queued.append(job["queued_s"])
                    turnaround.append(time.perf_counter() - t0)
                else:
                    outcome["failed"] += 1

    with ThreadPoolExecutor(trainers + 1) as pool:
        futures = [pool.submit(trainer, i) for i in range(trainers)]
        time.sleep(1.0)                       # let the queue fill before measuring browse latency
        b = browse(base, browse_concurrency, max(1.0, seconds - 2.0), seed=7)
        for f in futures:
            f.result()
    outcome["cache_hits"] = cache_hits
    return {"trainers": trainers, "seconds": seconds, "browse": b, "league_runs": outcome,
            "queued_s_p50": round(pct(queued, 50), 2), "queued_s_max": round(max(queued, default=0), 2),
            "turnaround_s_p50": round(pct(turnaround, 50), 2),
            "turnaround_s_max": round(max(turnaround, default=0), 2)}


def to_markdown(r: dict) -> str:
    h = r["health"]
    lines = [
        "# Load test", "",
        f"Target `{r['base']}`, engine {h['engine_version']}, snapshot {h['snapshot_version']}, "
        f"run {r['started']}. Machine: {r['note']}", "",
        "## Browse (search, detail, related, types)", "",
        "| Users | Requests | Errors | Req/s | p50 ms | p95 ms | p99 ms |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for b in r["browse"]:
        lines.append(f"| {b['concurrency']} | {b['requests']} | {b['errors']} | {b['rps']} | {b['p50_ms']} | "
                     f"{b['p95_ms']} | {b['p99_ms']} |")
    c = r["league_cost"]
    lines += ["", "## Cost of one league run", "",
              f"{c['battles']} battles ({c['games_per_opponent']} per held-out opponent): "
              f"{c['worker_s']} s in the worker, **{c['worker_ms_per_battle']} ms per battle**, "
              f"{c['end_to_end_s']} s end to end (median of three runs: "
              f"{', '.join(str(x) for x in c['worker_ms_per_battle_all'])} ms per battle).", ""]
    m = r["mixed"]
    lr = m["league_runs"]
    b = m["browse"]
    idle = next((x for x in r["browse"] if x["concurrency"] == b["concurrency"]), None)
    lines += ["## Browsing while the battle queue is full", "",
              f"{m['trainers']} trainers kept submitting league runs for {m['seconds']} s "
              f"(2 workers, at most 8 pending, 2 per trainer).", "",
              f"- League runs: {lr['accepted']} accepted, {lr['done']} done, {lr['rejected_429']} refused with 429, "
              f"{lr['failed']} failed, {lr['cache_hits']} served from cache.",
              f"- Queue wait: median {m['queued_s_p50']} s, max {m['queued_s_max']} s. "
              f"Submit to result: median {m['turnaround_s_p50']} s, max {m['turnaround_s_max']} s.",
              f"- Browse at {b['concurrency']} users: p95 **{b['p95_ms']} ms**"
              + (f" (idle: {idle['p95_ms']} ms)" if idle else "")
              + f", {b['rps']} req/s, {b['errors']} errors.", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--seconds", type=float, default=10.0, help="duration of each browse step")
    ap.add_argument("--concurrency", default="1,8,32", help="browse users per step")
    ap.add_argument("--games", type=int, default=100, help="games per opponent in the cost run")
    ap.add_argument("--trainers", type=int, default=20, help="simulated trainers in the mixed phase")
    ap.add_argument("--note", default="", help="describe the machine, e.g. '2 vCPU, 4 GB'")
    ap.add_argument("--out", default=None, help="write <out>.json and <out>.md")
    args = ap.parse_args()

    for _ in range(60):                                       # the API may still be starting
        status, health, _ = call(args.base, "/api/health", timeout=2)
        if status == 200:
            break
        time.sleep(1)
    else:
        raise SystemExit(f"{args.base} is not up (HTTP {status}); run docker compose up -d first")
    team = json.loads((ROOT / "season1-team.json").read_text())
    report = {"base": args.base, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "note": args.note or "not given",
              "health": {k: health[k] for k in ("engine_version", "snapshot_version")}}

    print(f"load test against {args.base}")
    call(args.base, "/api/pokemon?limit=1")                   # warm up
    report["browse"] = []
    for c in [int(x) for x in args.concurrency.split(",")]:
        b = browse(args.base, c, args.seconds)
        report["browse"].append(b)
        print(f"  browse {c:>3} users  {b['rps']:>7} req/s  p50 {b['p50_ms']:>6} ms  p95 {b['p95_ms']:>6} ms  "
              f"p99 {b['p99_ms']:>6} ms  errors {b['errors']}")

    rng = random.Random(time.time())
    costs = [league_cost(args.base, team, args.games, rng) for _ in range(3)]
    c = sorted(costs, key=lambda x: x["worker_ms_per_battle"] or 0)[1]     # median of three
    c["worker_ms_per_battle_all"] = [x["worker_ms_per_battle"] for x in costs]
    report["league_cost"] = c
    print(f"  league run  {c['battles']} battles  worker {c['worker_s']} s  "
          f"{c['worker_ms_per_battle']} ms/battle  end to end {c['end_to_end_s']} s")

    mid = sorted(int(x) for x in args.concurrency.split(","))[len(args.concurrency.split(",")) // 2]
    m = mixed(args.base, team, max(args.seconds * 2, 20), args.trainers, mid, args.games)
    report["mixed"] = m
    lr = m["league_runs"]
    print(f"  mixed  {args.trainers} trainers: runs accepted {lr['accepted']}, done {lr['done']}, "
          f"429 {lr['rejected_429']}, queue wait max {m['queued_s_max']} s; "
          f"browse {mid} users p95 {m['browse']['p95_ms']} ms")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.with_suffix(".json").write_text(json.dumps(report, indent=1) + "\n")
        out.with_suffix(".md").write_text(to_markdown(report))
        print(f"report: {out.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
