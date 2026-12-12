# PokéLeague

A Pokémon league site for two audiences. Casual fans search and browse on their phones; competitive
trainers build a team under the current season's rules, get a recommended team, and test it in
battles. The recommender produced the committed **`season1-team.json`**. It also returns a legal
team under unseen Season 2 rules in about 110 s on 2 vCPU / 4 GB.

| | |
|---|---|
| Season 1 team | Pawmot (lead), Mimikyu, Metang, Hydreigon, Haunter, Rillaboom: [`season1-team.json`](season1-team.json) |
| Expected win rate in a full game engine | **42%** [38–46%] against our deliberately hard held-out pool, measured in Showdown's engine (see [Optimisation](#3-optimisation)) |
| Season 2 (unseen rules) | Legal team in 110 s on 2 vCPU / 4 GB, first legal team after 0.1 s ([`reports/bench.md`](reports/bench.md)) |
| Tests | 255 backend (pytest), 22 frontend (vitest), plus a smoke test of the running stack |

## Quick start

```bash
git clone <this repo> && cd poke_league
docker compose up          # first build about 1–2 min
```
Open **http://localhost:8080** (API docs at http://localhost:8080/docs). Nothing else is needed: the
PokeAPI data ships as a SQLite snapshot in `data/`, so the app never calls PokeAPI at runtime.

To check a running stack: `scripts/smoke.sh` (11 checks through nginx, as a user would reach it).

### Export a team for a new season (the live Season 2 run)

```bash
cp seasons/s1.yaml seasons/s2.yaml        # edit the rules, e.g. {gt: 550, max: 0}
docker compose run --rm -T api python -m scripts.export_team --season ../seasons/s2.yaml --out - > season2-team.json
```
`--out -` writes the JSON to stdout, so this works without write access to the host folder. The
default budget is 110 s; the command prints the runtime, each stage's timing and the validation
result. The running site picks up the new or edited season file on the next request, with no
restart: Team → Season rules → `s2`.

### Develop without Docker

```bash
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/uvicorn app.api.main:app --reload          # http://localhost:8000
.venv/bin/python -m pytest -q
cd ../frontend && npm ci && npx vite                 # http://localhost:5173, proxies /api to :8000
npm test
```

### Reproduce the reports

| Report | Command (from `backend/`) |
|---|---|
| `season1-team.json`, `reports/s1-search.json` | `python -m scripts.export_team --budget 900 --max-evals 600 --seed 0 --report ../reports/s1-search.json` |
| `reports/s1-eval.json` (our engine, baselines) | `python -m scripts.evaluate` |
| `reports/showdown-eval.json` (Showdown's engine) | `cd ../eval && npm ci`, then `python -m scripts.showdown_eval` |
| `reports/bench.md` (Season 2 rehearsal, 2 vCPU / 4 GB) | `docker compose build api`, then `docker run --rm --cpus 2 --memory 4g -v "$PWD/../reports":/repo/reports poke_league-api python -m scripts.bench_season --json /repo/reports/bench.json` (the image is named after the clone's folder) |
| `reports/loadtest.md` | `python3 scripts/loadtest.py --out reports/loadtest` (from the repo root, stack running) |

### Season 1 rules as implemented

- **BST caps are cumulative and strict.** Each cap counts members with BST *strictly greater than* its
  threshold: at most 1 over 550, 2 over 500, 4 over 450. A member at exactly 450 is not counted.
- **Six distinct default-form Pokémon.** "Default form" is the species' default variety in PokeAPI, so
  Mimikyu is `mimikyu-disguised` and regional forms are excluded unless they are the default.
- **Banned:** Legendary and Mythical (PokeAPI's species flags), Paradox and Ultra Beast. PokeAPI has no
  flag for the last two, so the data sync derives them: Ultra Beasts have Beast Boost, Paradox
  Pokémon have Protosynthesis or Quark Drive, or the genus "Paradox Pokémon". It then cross-checks
  against a hand list ([`data/classifications.yaml`](data/classifications.yaml)). Any disagreement
  marks the species *unknown*, so it can never become eligible by accident. The current snapshot
  has 0 disagreements.
- **Ability:** any ability the Pokémon can have, hidden abilities included.
- **Moves:** up to 4, from its **Scarlet/Violet** learnset by any method. The brief leaves the version
  open; Scarlet/Violet is the current generation and matches the evaluators' likely engine.
  It is one line in the season file (`learnset.version_group`).
- **Our addition:** at least one damaging move per member, so every member can deal damage.
- **Opponents** are exempt from season rules: the simulator loads them with banned members.
- **Battle format:** level 50, IVs 31, EVs 0, neutral nature; 6v6 singles, slot 1 leads.

All of this lives in one config file per season ([`seasons/s1.yaml`](seasons/s1.yaml)), read by one
validator. The UI, the API, the recommender and the export all call the same validator, so they
cannot disagree.

---

## 1. Requirements and assumptions

**How we read the brief.** The product has to serve two users with one app: fans who browse on a
phone and trainers who care about legality and win rate. The graded core is the recommender. It must
produce a strong Season 1 team and a *legal* team under unseen rules inside a hard 2-minute, 2 vCPU,
4 GB limit. So we built in this order: data and validator → battle engine → recommender with
evidence → UI → packaging. We spent the most time on whether the win-rate claim is true outside
our own engine.

**What we prioritised**

- Correct legality everywhere, including boundary values: tested with the brief's 600/520/490/460/450/430 example and its 451 variant.
- A recommender that can never return an illegal team, with a measured runtime on the target machine.
- Checking our engine against Showdown's (`@pkmn/sim`), the engine closest to the evaluators'.
- Explanations users can verify: every summary line links to the turns it came from.

**What we cut, and why**

| Cut | Why |
|---|---|
| Voluntary switching, status conditions, weather, items, PP, chance-based stat changes | Each needs a much smarter battle policy to matter. The evaluators fix level, IVs, EVs and nature but not the bot, so we matched a simple greedy bot (as their engine likely uses) and spent the time on the gaps Showdown showed actually matter. |
| Most abilities (all but type immunities and the Intimidate family) | Measured, not guessed: Intimidate was the largest gap to Showdown, so we added it (E4). Disguise and Gale Wings are the largest remaining ones. |
| Move-set changes in the hill-climb | The scoring stage picks moves per member. Changing members and order moved the win rate more per second of search. |
| Accounts, ladders, saved teams on the server | Not needed to show the core flows. Teams live in the browser (localStorage) and export to JSON. |
| A production queue (Redis, separate workers) | Locally a bounded process pool does the same job with less to run. The production plan below keeps the same interface. |
| A desktop-specific layout | Mobile-first single column at all widths. It works on a laptop, just with unused space. |

**Questions for Mina**

1. **Which engine and bot will you use?** We assumed Showdown Gen 9 rules and a greedy bot. With a smarter bot or items, our absolute win rate would move.
2. **Learnsets:** is Scarlet/Violet the right version group? Older moves (e.g. via Home transfer) would widen some movesets.
3. **"Default form":** do you agree with PokeAPI's default variety (Mimikyu Disguised in, Alolan forms out)?
4. **Nature:** "neutral" could be any of five; we used Hardy in Showdown. Does it matter on your side?
5. **Your opponent pool:** are your opponents Season 1 entrants or anything goes, like ours? Our estimate changes most with this (see below).
6. **Is a draw half a win**, as we score it?
7. **Is "at least one damaging move" acceptable** as a house rule, or should the validator allow all-status sets?

---

## 2. Design

| Screen | Mainly for | What it does |
|---|---|---|
| **Search** (`/`) | Both | Name search, type chips, minimum Speed, "Only eligible in S1", sort. Advanced: learns move, has ability, BST range. Filters live in the URL, so a search is shareable and Back works. |
| **Pokémon detail** (`/pokemon/:name`) | Casual first | Types, stat bars, abilities (hidden and banned marked), type matchups (×4 to ×0), Scarlet/Violet damaging moves. **"Like this one, but…" chips:** faster, bulkier, hits harder, lower BST, different type, eligible. Each match has a reason, e.g. "shares Ground; +18 Speed". |
| **Team** (`/team`) | Competitive first | Six slots with the lead marked, add/replace/reorder, ability and move pickers. Live cap counters (`BST > 550: 1/1`) and violations shown under the member they concern. A season selector, **Recommend a team** (quick or thorough, with Undo), JSON import/export. |
| **Battle** (`/battle`) | Competitive first | Pick an opponent, run a seeded battle, read the summary, expand the full log. **League run**: a background job against a whole pool, with a win rate, 95% interval and per-opponent table. |

**Key flows (the brief's demo cases)**

- *Find a faster Ground type that is eligible this season:* Search → Ground → Min Speed 90 → Only eligible. 7 results, Dugtrio first.
- *From a Pokémon, find a similar but faster candidate:* Garchomp → chips **faster** + **eligible** → Dugtrio ("shares Ground; +18 Speed"), Dragapult, Cyclizar. The chips carry over to the next page, so you can keep following "faster".
- *Edit a recommended team, see legality change:* Recommend → swap in a second 550+ member → the counter turns red and the violation names the member.
- *Understand a battle:* "Turn 4: the opponent moved first (higher Speed) and knocked out our lead." Each line links to its turns in the log.

**Why the UI works this way**

- **Mobile-first:** fans browse on phones. One 420 px column, 44 px tap targets and a bottom tab bar, in plain CSS with no component library.
- **"Like this one, but…":** people browse by comparison ("Garchomp but faster"), not by numeric ranges. Similarity is type overlap (Jaccard) plus stat-profile cosine, 50/50. The chips are hard filters, and the score only orders what passes. A short reason says why each result is there.
- **Live cap counters:** the cumulative caps are where people go wrong, so the counter shows each threshold as you edit, using the same validator as the export.
- **Explanations built from events:** the engine records structured events (moves, damage, effectiveness, turn-order reason, KOs). The summary is assembled only from those, with turn links. It never claims "if you had used X", because the engine did not play that.
- **Types generated from the API:** the frontend types come from `/openapi.json` (`npm run gen:api`). Renaming a backend field breaks the frontend build, not the running site.

---

## 3. Optimisation

### The stages

```
season rules + snapshot
  → candidates    eligible Pokémon, each with a legal ability and its best moveset
  → feasibility   first legal team by backtracking with cap pruning (0.1 s), or proof of infeasibility
  → scoring       cheap metrics: speed, STAB coverage, shared weaknesses, physical/special mix
                  → shortlist (with type and speed variety) → greedy start team
  → hill-climb    swap one member for a shortlist candidate, or swap two slots (changes the lead);
                  re-validate; play every optimisation opponent on the SAME seeds as the current
                  team; keep only strict improvements; games per opponent double when progress stalls
  → final check   the validator re-checks the exact team returned
```

**Why this approach.** A legal team exists from the first 0.1 s, so the deadline only costs quality,
never legality. If no legal team exists, the search proves it and says so (`s2-infeasible`: 0.3 s).
Cheap scores keep the simulation budget for plausible teams. Common random numbers (the same seeds
for both teams being compared) mean a kept change reflects the team, not luck. Doubling games per
opponent spends the later time on precision instead of noisy comparisons. Fitness is the win rate
(draw = ½) plus a small knockout-margin tie-break.

### What didn't work (details in [`experiments.md`](experiments.md))

- **Tuning against only 6 opponents overfit (E1).** One team went from 6% to 92% against a tuning opponent, but stayed at 3% against a held-out team of the same style. Adding 12 seeded random strong teams to the tuning pool lowered the tuning score but raised held-out by 10–15 points. We kept 18 tuning opponents and 6 held out.
- **Short searches depend on the seed (E2).** At 150 evaluations, held-out results ranged 4–29% across seeds; at 600 all seeds reached 32–39%. The export uses 600 evaluations, seed 0, chosen *before* looking at held-out results.
- **Our engine was blind to Intimidate (E3).** Showdown showed our first team (five physical attackers) going from 94% to 0% against two Intimidate users. Modelling Intimidate and its counters (engine 0.4.0, E4) produced a different team with **+8.7 points held-out in Showdown**, with non-overlapping intervals.

### Evidence

Win rates against the **held-out** pool (6 opponents never used for tuning, 100 games each):

| Team | Our engine | Showdown (`@pkmn/sim`) [95% CI] |
|---|---|---|
| **Recommended (`season1-team.json`)** | 35.5% | **42.0%** [38.1, 46.0] |
| Previous team (engine 0.3.0, no Intimidate) | 32.2% | 33.3% [29.7, 37.2] |
| Greedy start team (no simulation) | 22.9% | 20.0% [17.0, 23.4] |
| Lowest-BST legal team | 0.0% | 0.0% |

- The ranking recommended > greedy > lowest-BST holds in both engines, so the simulation stage adds real strength, not just engine-specific tricks.
- Our engine *underrates* the team by 6.5 points. Most of the difference is one opponent (+30 points). The likely cause is Mimikyu's Disguise, which blocks the first hit in Showdown and which we don't model. The error is in the safe direction.
- On the 18 tuning opponents the team scores 77.9% in Showdown versus 80.5% in ours. The gap shrank from −7.5 to −2.6 points after we modelled Intimidate.
- **Runtime** ([`reports/bench.md`](reports/bench.md)): five Season 2 rehearsals, among them cap 0 over 550, a Dragon-type ban with three banned moves, tight caps with a 500 BST maximum, and a type limit. Each returned a legal team in 109–110 s inside a 2-CPU / 4 GB container, with the first legal team after 0.06–0.08 s and a 46 MB peak. One infeasible rule set was reported as infeasible in 0.3 s.

### Expected win rate in your engine

**Our estimate: about 40%, likely between 35% and 46% against a pool like ours, and higher, roughly
60–80%, against Season 1 entrants.**

- The 42% [38–46%] is measured in Showdown's engine on our held-out pool. That pool is deliberately harsh. Two of its six teams carry legendaries or Paradox Pokémon that every team we built loses to (0%), and one fast-offense team also beats us every time.
- Against the held-out teams that follow Season 1 rules, or look like them, the team wins 61–100% in Showdown (S1-legal 91%, bulky 100%, balanced 61%). If your pool is made of real Season 1 entrants, expect the upper range.
- What could lower it in your engine: a smarter bot than greedy (we never switch out), items or natures on your side, and priority attackers such as Talonflame's Gale Wings, our largest remaining gap (−26 points on one tuning opponent).
- The interval above only covers sampling noise in our games. It does not cover how your opponents differ from ours, which matters more. That is why the estimate is a range.

### Mechanics modelled and deferred

| Modelled | Deferred (legal to choose, no effect in our engine) |
|---|---|
| Type effectiveness and immunities, STAB, physical/special split, the Gen 9 damage formula with 85–100% rolls and 1/24 crits | Voluntary switching (we replace only after a KO, in team order) |
| Speed and move priority, then a seeded speed tie | Status conditions, confusion, flinch, chance-based stat changes |
| Accuracy | Items, weather, terrain, PP |
| Recoil, guaranteed self stat drops (Close Combat, Draco Meteor), stat stages | Multi-hit moves count as one hit of their listed power |
| Struggle when no damaging move is usable | Moves whose value is not their power: recharge or charge turns, self-KO, variable or fixed damage (Hyper Beam, Solar Beam, Explosion, Low Kick, Seismic Toss, OHKO moves). They stay legal, but the recommender never picks them |
| | **Abilities other than these:** type-immunity abilities (Levitate, Flash Fire, Volt Absorb, …), Intimidate and its blockers (Clear Body and 7 others), Mirror Armor, Guard Dog, Defiant, Competitive, Rattled |
| A 300-turn cap; immediate HP-share decision if neither side can damage the other | Disguise and Gale Wings are the most important missing abilities (measured, see above) |

The battle screen lists the abilities in a battle that our engine ignores, so users aren't misled.
Both sides use the same greedy policy: a sure KO first (preferring priority), otherwise the highest
expected damage. It is deterministic given the state, so a seed replays a battle exactly.

---

## 4. Architecture and production plan

```
browser ──► nginx (web) ──► FastAPI (api) ── reads ──► SQLite snapshot (read-only, in image)
              │ static React build      │
              │                         └── league runs ──► process pool (2 workers), bounded queue
              └ /api, /docs proxied     └── seasons/*.yaml (mounted; reloaded when changed)
```

- **Browsing reads the snapshot in memory**, with no PokeAPI calls and no writes. One API process serves about 540 requests/s on 2 CPUs.
- **The current season's recommendation is precomputed** (`season1-team.json`) and served instantly. Other recommendations are cached per (rules hash, snapshot version, engine version, settings). Only one custom search runs at a time; others get 429.
- **League runs are background jobs:** `POST` returns a job id at once, and the UI polls queued → running → done. Two worker processes, at most 8 pending jobs, 2 per client, a 60 s timeout per job; beyond that, 429 with a retry message. Results are cached, so repeated runs are free.
- **Data freshness:** `scripts/sync_pokeapi.py` pages PokeAPI once, fetches each move once, and writes the snapshot to a temp file that is renamed into place only when complete, so a failed sync leaves the last good snapshot in place. Its version is in `manifest.json` and every cache key. In production: a nightly sync job → validate (counts, classification cross-check, the test suite) → publish a new image tag → rolling restart. If anything fails, the previous image keeps serving.

### Launch day: 20,000 trainers in the first hour

Measured ([`reports/loadtest.md`](reports/loadtest.md), 2 CPUs / 4 GB):

| | Measured |
|---|---|
| Browse latency, 1 / 8 / 32 concurrent users | p95 10 / 31 / 90 ms, about 540 req/s per API process |
| One league run (600 battles) | 0.45 s of worker CPU, **0.75 ms per battle** |
| Browsing while 20 trainers keep the battle queue full | browse p95 31 → 56 ms; queue wait up to 1.4 s; excess runs get 429 |

Assumptions and sizing:

| Workload | Assumption | Load | Capacity needed |
|---|---|---|---|
| Browsing | 30 requests per trainer | 600k requests/h, about 170/s average, about 830/s at 5× peak | 2 API processes (about 540 req/s each), plus a CDN in front of the static app |
| League runs | half of trainers start 3 runs of 300 battles | 9 M battles × 0.75 ms ≈ 1.9 CPU-hours in the hour | about 2 vCPU on average, **about 10 vCPU at a 5× peak** |
| Single battles | 5 per trainer | 100k battles ≈ 75 CPU-seconds | negligible |
| Recommendations | default season served from the precomputed file | ≈ 0 | custom searches limited to one at a time per API process |

**What fails first, and how we'd know.** The league-run queue: wait time grows long before browsing
slows, as the load test showed. Browsing and battles run in separate processes, and in production
battles would run on separate machines.

Alerts for a two-person team:
- the oldest queued job's wait, p95 over 60 s;
- the job timeout/failure rate over 1%;
- the 429 rate;
- browse p95 over 300 ms;
- worker CPU over 80% for 10 minutes.

Recovery steps:
- add workers (stateless);
- lower the per-client limit;
- if needed, serve only cached league results during the peak;
- roll back to the previous image or snapshot.

### Rough monthly cost (AWS on-demand list prices, approximate)

| Item | Sizing | $/month |
|---|---|---:|
| API service | 2 × (1 vCPU, 2 GB) containers, always on | ~70 |
| Battle workers, baseline | 2 vCPU, 4 GB, always on | ~70 |
| Battle workers, peaks | +8 vCPU for ~40 h/month (launch, season changes) | ~15 |
| Load balancer | 1 application load balancer | ~25 |
| Job queue | small managed Redis | ~15–25 |
| Static frontend and CDN | object storage + CDN | ~5–10 |
| Logs, metrics, alerts | | ~10–20 |
| Nightly sync, image registry, snapshot storage | | ~5 |
| **Total** | | **~$215–240** |

Assumptions: container prices of about $0.04 per vCPU-hour and $0.0045 per GB-hour; the snapshot is
10 MB, so storage and egress are small. Cost scales mainly with league runs, about **$0.01 per
million battles** of worker time. A cheaper start is one VM running this Compose stack (about $40–60 a
month) with a queue alert, moving to managed containers when sustained usage justifies it.

---

## 5. Next steps with more time

1. **Close the largest measured gaps to Showdown:** Disguise, Gale Wings and priority moves in general, then the most common status moves. Re-run E3 after each change to show the effect.
2. **Move custom recommendations into the worker pool.** Today a custom search runs in the API process, behind a one-at-a-time lock. A worker job would keep the API free during long searches.
3. **Let the hill-climb change moves and abilities**, not only members and order, and try a smarter battle policy to check how sensitive the team is to the opponents' bot.
4. **Run a larger and more realistic opponent pool:** teams sampled from real usage statistics, reported separately for "Season 1 entrants" and "anything goes".
5. **Cache headers for browse responses** (they only change with the snapshot), so a CDN can absorb most of the launch traffic.
6. **A wider layout for desktop screens** (results grid, side-by-side detail), and accept species names in URLs: `/pokemon/mimikyu` today returns 404 because the default form is `mimikyu-disguised`.
7. **Accounts and saved teams**, then a season ladder.

## Repository layout

```
backend/    FastAPI app (app/api), rules and validator (app/rules), battle engine (app/battle),
            recommender (app/recommender), search (app/search), jobs; scripts/; tests/
frontend/   React + TypeScript (Vite), nginx config for the production image
data/       SQLite snapshot of PokeAPI + manifest + classification cross-check
seasons/    season rule files (s1.yaml and the Season 2 rehearsals)
opponents/  proxy opponent pool: optimization/ (18) and holdout/ (6)
eval/       Showdown (@pkmn/sim) evaluation harness (Node)
reports/    generated evidence: evaluations, Season 2 benchmark, load test
scripts/    smoke.sh, loadtest.py
```
