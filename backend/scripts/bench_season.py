"""Season 2 rehearsal benchmark: run the real export for each season file and time it.

    python -m scripts.bench_season                       # all rehearsal seasons -> reports/bench.md
    python -m scripts.bench_season --seasons ../seasons/s2-cap0.yaml --budget 30

Each season runs `python -m scripts.export_team` as a separate process, exactly as on the day,
so the wall time includes interpreter start-up, loading the snapshot and the opponents. The limit
is 120 s; the export's own budget is 110 s. For every run the bench records the exit status, wall
time, peak memory, stage timings and the search's progress, and re-validates the written JSON
on its own (a second, independent check of what would be submitted).

It also replays the review's live change: our current season1-team.json against s2-cap0 must
fail validation (its >550 member), and the rerun must produce a legal team.

Run it inside the production image with the evaluators' limits:
    docker run --rm --cpus 2 --memory 4g -v "$PWD":/repo -w /repo/backend pokeleague-backend \
        python -m scripts.bench_season
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from app import db
from app.battle.engine import ENGINE_VERSION
from app.context import open_rules
from app.rules.validator import Team, validate

SEASONS_DIR = db.REPO_ROOT / "seasons"
DEFAULT_SEASONS = ["s1", "s2-cap0", "s2-nodragon", "s2-tight", "s2-typecap", "s2-infeasible"]
LIMIT_S = 120.0
EXPECTED = {"s2-infeasible": "infeasible"}  # every other season must give a legal team


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def environment() -> dict:
    """What the run had: CPUs and memory as the process sees them, and cgroup limits if any."""
    cpu_max = _read("/sys/fs/cgroup/cpu.max")            # "200000 100000" = 2 CPUs
    mem_max = _read("/sys/fs/cgroup/memory.max")         # bytes or "max"
    cpus = None
    if cpu_max and cpu_max.split()[0] != "max":
        quota, period = cpu_max.split()
        cpus = int(quota) / int(period)
    mem = int(mem_max) if mem_max and mem_max.isdigit() else None
    return {
        "platform": f"{platform.system()} {platform.machine()}", "python": platform.python_version(),
        "visible_cpus": os.cpu_count(), "cgroup_cpus": cpus,
        "cgroup_memory_gb": round(mem / 2**30, 2) if mem else None,
        "in_container": Path("/.dockerenv").exists(),
    }


def _child_peak_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return rss / 2**20 if sys.platform == "darwin" else rss / 2**10  # bytes on macOS, KiB on Linux


def run_season(season_path: Path, budget: float | None, max_evals: int | None, workdir: Path) -> dict:
    name = season_path.stem
    out, rep = workdir / f"{name}-team.json", workdir / f"{name}-report.json"
    cmd = [sys.executable, "-m", "scripts.export_team", "--season", str(season_path),
           "--out", str(out), "--report", str(rep)]
    if budget is not None:
        cmd += ["--budget", str(budget)]
    if max_evals is not None:
        cmd += ["--max-evals", str(max_evals)]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    wall = time.perf_counter() - t0
    row = {"season": name, "exit": proc.returncode, "wall_s": round(wall, 2),
           "peak_mb_so_far": round(_child_peak_mb(), 1), "within_limit": wall <= LIMIT_S}
    if proc.returncode == 0:
        r = json.loads(rep.read_text())
        dex, season = open_rules(season_path)
        check = validate(Team.model_validate(json.loads(out.read_text())), season, dex)
        row.update(status="ok", legal=check.legal, method=r["method"], team=r["team"],
                   caps=", ".join(f">{c.gt}: {c.count}/{c.max}" for c in check.cap_counts),
                   stages=r["timings"].get("stages", {}), evals=r["evals"], battles=r["battles"],
                   start_fitness=r["start_fitness"], fitness=r["fitness"])
        stage = r["timings"].get("stages", {})
        row["first_legal_s"] = round(sum(stage.get(k, 0) for k in ("candidates", "feasibility", "scoring")), 3)
    else:
        last = (proc.stderr.strip().splitlines() or [""])[0]
        status = "infeasible" if "infeasible" in last else "timeout" if "timeout" in last else "error"
        row.update(status=status, legal=None, reason=last)
    row["as_expected"] = (row["status"] == EXPECTED.get(name, "ok")) and row["within_limit"] \
        and (row["legal"] is not False)
    return row


def live_change_check(cap0: Path) -> dict:
    """The rehearsal: the committed S1 team under s2-cap0 should be rejected, with the reason."""
    team_file = db.REPO_ROOT / "season1-team.json"
    dex, season = open_rules(cap0)
    raw = {**json.loads(team_file.read_text()), "season": season.season}  # same team, entered for S2
    check = validate(Team.model_validate(raw), season, dex)
    return {"team": [m["pokemon"] for m in raw["team"]],
            "legal": check.legal, "violations": [f"{v.code}: {v.message}" for v in check.violations]}


def markdown(env: dict, rows: list[dict], live: dict | None, budget, max_evals) -> str:
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    snap = json.loads((db.REPO_ROOT / "data" / "manifest.json").read_text()).get("snapshot_version", "?")
    lim = (f"{env['cgroup_cpus']:g} CPUs" if env["cgroup_cpus"] else f"{env['visible_cpus']} visible CPUs, no CPU quota")
    lim += f", {env['cgroup_memory_gb']:g} GB memory limit" if env["cgroup_memory_gb"] else ", no memory limit"
    lines = [
        "# Season 2 rehearsal benchmark", "",
        f"Generated by `python -m scripts.bench_season` on {when}.", "",
        f"- Environment: {env['platform']}, Python {env['python']}, "
        f"{'in a container' if env['in_container'] else 'on the host'}; {lim}.",
        f"- Engine {ENGINE_VERSION}, snapshot {snap}; export budget "
        f"{'default (110 s)' if budget is None else f'{budget:g} s'}"
        f"{'' if max_evals is None else f', max {max_evals} evaluations'}; limit {LIMIT_S:g} s wall, "
        "measured around the whole `export_team` process.", "",
        "| Season | Result | Wall (s) | First legal team (s) | Peak RSS (MB) | Evaluations / battles | Fitness | As expected |",
        "|---|---|---:|---:|---:|---|---|---|",
    ]
    for r in rows:
        if r["status"] == "ok":
            res = f"legal ({r['method']})" if r["legal"] else "**ILLEGAL**"
            work = f"{r['evals']} / {r['battles']:,}"
            fit = f"{r['start_fitness']:.2f} → {r['fitness']:.2f}" if r["fitness"] is not None else "–"
            first = f"{r['first_legal_s']:.2f}"
        else:
            res, work, fit, first = r["status"], "–", "–", "–"
        lines.append(f"| {r['season']} | {res} | {r['wall_s']:.1f} | {first} | {r['peak_mb_so_far']:.0f} | "
                     f"{work} | {fit} | {'yes' if r['as_expected'] else '**NO**'} |")
    lines += ["", "Peak RSS is the largest child process so far, so it never decreases down the table.", "",
              "## Teams", ""]
    for r in rows:
        if r["status"] == "ok":
            lines.append(f"- **{r['season']}**: {', '.join(r['team'])} (caps {r['caps']})")
        else:
            lines.append(f"- **{r['season']}**: {r['status']}: {r.get('reason', '')}")
    if live:
        lines += ["", "## Live-change rehearsal (BST > 550 cap 1 → 0)", "",
                  f"The committed `season1-team.json` ({', '.join(live['team'])}), entered for S2 under `s2-cap0`: "
                  f"{'legal' if live['legal'] else 'rejected'}."]
        lines += [f"- {v}" for v in live["violations"]]
        cap0 = next((r for r in rows if r["season"] == "s2-cap0"), None)
        if cap0 and cap0["status"] == "ok":
            lines.append(f"- Rerun: legal team in {cap0['wall_s']:.1f} s wall "
                         f"({', '.join(cap0['team'])}; caps {cap0['caps']}).")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seasons", type=Path, nargs="*", help="season files (default: the rehearsal set)")
    ap.add_argument("--budget", type=float, help="export budget in seconds (default: the export's 110)")
    ap.add_argument("--max-evals", type=int)
    ap.add_argument("--out", type=Path, default=db.REPO_ROOT / "reports" / "bench.md")
    ap.add_argument("--json", type=Path, help="also write the raw rows as JSON")
    args = ap.parse_args(argv)

    seasons = args.seasons or [SEASONS_DIR / f"{s}.yaml" for s in DEFAULT_SEASONS]
    env = environment()
    print(f"environment: {env}")
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for path in seasons:
            row = run_season(path.resolve(), args.budget, args.max_evals, Path(tmp))
            rows.append(row)
            print(f"  {row['season']:<14} {row['status']:<10} {row['wall_s']:6.1f}s  "
                  f"legal={row['legal']}  expected={row['as_expected']}", flush=True)
    cap0 = next((p for p in seasons if p.stem == "s2-cap0"), None)
    live = live_change_check(cap0) if cap0 else None
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(markdown(env, rows, live, args.budget, args.max_evals))
    if args.json:
        args.json.write_text(json.dumps({"environment": env, "rows": rows, "live_change": live}, indent=1) + "\n")
    print(f"report: {args.out}")
    return 0 if all(r["as_expected"] for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
