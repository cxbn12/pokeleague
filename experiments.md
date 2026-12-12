# Experiments

What we tried, what we measured, and what we kept. The README's "what didn't work" section
draws on this log. Numbers come from our engine at the version shown; re-running the same
commands reproduces them.

## E1 — Opponent pool size vs overfitting (task 3.5, engine 0.3.0)

**Question:** with 6 optimisation opponents (the plan's 6/6 split), does the hill-climb learn a
stronger team, or just memorise the 6 teams?

**Setup:** S1 rules, `recommend()` with a 60 s budget, scored by 32 games against each opponent.
The 6 held-out opponents were never used for tuning.

| Tuned against | Search seed | Optimisation 6 | Held-out 6 |
|---|---|---|---|
| — (greedy, no simulation) | — | 0.36 | 0.21 |
| 6 opponents | 0 | 0.70 | 0.26 |
| 6 opponents | 1 | 0.84 | 0.29 |
| 6 + 12 random strong teams | 0 | 0.53 | 0.36 |
| 6 + 12 random strong teams | 1 | 0.55 | 0.43 |

**Finding:** with 6 opponents the search overfits. Example: against gen-balanced-1 the tuned
team went from 0.06 to 0.92, but against gen-balanced-2 (same style, held out) it stayed at 0.03.
Our move policies are deterministic, so 6 opponents give few distinct battles to memorise.
Adding 12 seeded random teams of strong, non-legendary Pokémon lowers the score on the tuning six
but raises the held-out win rate by about 10–15 points.

**Kept:** the optimisation half is 18 opponents (6 styled + 12 random); the held-out half stays
the same 6. The cost is 3x more battles per evaluation, which the 2-minute budget absorbs.

**Also seen:** the two "unrestricted" teams (2 legendaries/paradox each, e.g. Mewtwo and
Miraidon) beat every team we tried 100% of the time. They carry no signal for the search, but
we keep them because the evaluators' pool may contain teams like them; they belong in the
honest win-rate estimate.

## E2 — Search length and seed vs held-out win rate (task 3.6, engine 0.3.0)

**Question:** how much does the held-out result depend on the search seed and on how long the
search runs? (E1's 60 s runs gave 0.36–0.43; the first 600-evaluation run gave 0.32.)

**Setup:** S1, 18 optimisation opponents, `recommend(max_evals=n, seed=s)`; each resulting team
scored by 100 fresh games per opponent (seeds the search never used).

| Seed | Held-out after 150 evals | after 300 | after 600 | Optimisation after 600 |
|---|---|---|---|---|
| 0 | 0.29 | 0.36 | 0.32 | 0.86 |
| 1 | 0.04 | 0.06 | 0.39 | 0.85 |
| 2 | 0.18 | 0.30 | 0.33 | 0.87 |

**Finding:** longer searches help and converge: at 600 evaluations all seeds reach 0.32–0.39
held-out, while at 150 they range from 0.04 to 0.29. A single held-out number is still coarse:
our teams mostly beat a held-out opponent every time or never, so 6 opponents give few distinct
outcomes. The gap between the tuning pool (~0.86) and the held-out pool (~0.35) is large; part
of it is overfitting, part is that the held-out pool is harder (it holds 3 opponents no team we
built has beaten more than 6% of the time).

**Kept:** `season1-team.json` = seed 0, 600 evaluations (the default seed; reproducible on any
machine with `export_team --budget 900 --max-evals 600 --seed 0`). We did not pick the seed by
its held-out score: that would leak the held-out pool into the choice.

## E3 — Our engine vs Showdown (task 3.7, engine 0.3.0, @pkmn/sim 0.11.2)

**Question:** how far are our engine's win rates from a full implementation of the game rules,
and does the search's ranking of teams hold there?

**Setup:** `python -m scripts.showdown_eval`: the same teams and opponents in both engines,
100 games per opponent each, the same greedy move chooser and replacement order on both sides
(so the gap measures mechanics, not bot behaviour). Showdown: gen9customgame, level 50,
IVs 31, EVs 0, Hardy nature, no items. ~14,400 Showdown battles in ~28 s.

| Team | Pool | Our engine | Showdown [95% CI] | Gap |
|---|---|---|---|---|
| ours | held-out 6 | 32.2% | 33.3% [29.7, 37.2] | +1.2 |
| ours | optimisation 18 | 86.1% | 78.6% [76.6, 80.4] | −7.5 |
| greedy | held-out 6 | 21.6% | 20.0% [17.0, 23.4] | −1.6 |
| greedy | optimisation 18 | 55.1% | 50.7% [48.4, 53.0] | −4.4 |
| lowest-BST | both | 0.0% | 0.0% | 0 |

**Findings:**
- The ranking ours > greedy > lowest-BST holds in Showdown, and on the held-out pool the two
  engines agree within the interval.
- On the optimisation pool Showdown is 7.5 points lower: the search partly tuned to our engine's
  simplifications on the opponents it trained against.
- The largest single gap is **Intimidate**. Against gen-balanced-1 (Tauros and Arcanine, both
  Intimidate) our team wins 94% in our engine and 0% in Showdown: each switch-in lowers our
  Attack by one stage, and five of our six members attack physically. Our engine ignores
  Intimidate, so the search did not see the risk. (Greedy vs hand-priority-1: 91% -> 26%, where
  Talonflame's Gale Wings priority Brave Bird is the likely cause.)

## E4 — Modelling Intimidate (task 3.7b, engine 0.4.0)

**Question:** E3 showed Intimidate as the largest single gap. Does modelling it close the gap
and give a team that is better in Showdown, not just in our engine?

**Change:** Intimidate on entry lowers the foe's Attack one stage; Clear Body and 7 others block
it, Mirror Armor reflects it, Guard Dog inverts it, Defiant/Competitive/Rattled answer it. Then
the same export (`--budget 900 --max-evals 600 --seed 0`, same 18 opponents) and both evaluations.

| S1 team | Engine it was built with | Ours, held-out | Showdown, held-out [95% CI] | Showdown, optimisation | Gap, optimisation |
|---|---|---|---|---|---|
| Pawmot, Gabite, Excadrill, Dugtrio, Hawlucha, Chandelure | 0.3.0 | 32.2% | 33.3% [29.7, 37.2] | 78.6% | −7.5 |
| Pawmot, Mimikyu, Metang, Hydreigon, Haunter, Rillaboom | 0.4.0 | 35.5% | **42.0%** [38.1, 46.0] | 77.9% | −2.6 |

**Findings:**
- The held-out win rate in Showdown rose by 8.7 points, and the intervals do not overlap: the
  improvement is real in the engine closest to the evaluators'.
- The new team is half special (Hydreigon, Haunter) and has Metang with Clear Body, so it no
  longer collapses against two Intimidate users (gen-balanced-1: 0% -> 75% in Showdown).
- The optimisation-pool gap shrank from −7.5 to −2.6 points.
- The held-out gap is now *positive* (+6.5; hand-s1-legal-2 +0.30). Likely cause: Mimikyu's
  Disguise, which blocks the first hit in Showdown and is not modelled by us, so our engine
  underrates this team. Left as is: the error is in the safe direction.
- Remaining largest negative gap: hand-priority-1 (−0.26), Talonflame's Gale Wings priority.
- The search ran 354k battles this time vs 155k (more stale stretches, so it raised games per
  opponent sooner); battle speed is unchanged.
