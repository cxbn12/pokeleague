"""Turn battle events into a short, verifiable summary.

Every sentence is built only from recorded events and cites the turns it comes from, so a user
can expand the log and check it. No counterfactuals ("if we had used X ..."): the engine did not
play those, so we do not claim them.

Detectors (first version):
  outcome         who won, in how many turns, how many Pokémon were left, and how it ended
  first_ko        the first knockout, and who moved first that turn and why
  super_effective knockouts landed with a super-effective hit, per side
  immunity        moves that did nothing because of a type or ability immunity, per side
Deferred: a miss followed by a KO, the last member sweeping.

Output: [{"kind", "text", "turns"}], told from `perspective` ("p1" = the trainer by default).
"""

from __future__ import annotations

from collections import OrderedDict

from app.battle.events import BattleResult, Event, SideId

MAX_LISTED = 3


def pretty(name: str | None) -> str:
    """'rotom-wash' -> 'Rotom-Wash', 'ice-shard' -> 'Ice Shard'."""
    return "-".join(p.capitalize() for p in (name or "").split("-"))


def pretty_move(name: str | None) -> str:
    return " ".join(p.capitalize() for p in (name or "").split("-"))


def _turns_text(turns: list[int]) -> str:
    """[1, 2, 3, 7] -> 'turns 1–3 and 7'; [5] -> 'turn 5'."""
    runs: list[list[int]] = []
    for t in sorted(set(turns)):
        if runs and t == runs[-1][-1] + 1:
            runs[-1].append(t)
        else:
            runs.append([t])
    parts = [f"{r[0]}–{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs]
    if len(parts) == 1 and len(runs[0]) == 1:
        return f"turn {parts[0]}"
    return "turns " + (parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f" and {parts[-1]}")


def _hp_shares(detail: str | None) -> dict[str, float]:
    """'turn cap; hp_share p1=0.310 p2=0.450' -> {'p1': 0.31, 'p2': 0.45}"""
    out = {}
    for tok in (detail or "").split():
        side, eq, val = tok.partition("=")
        if eq and side in ("p1", "p2"):
            out[side] = float(val)
    return out


class _Narrator:
    def __init__(self, result: BattleResult, perspective: SideId):
        self.r, self.me = result, perspective

    def whose(self, side: SideId | None) -> str:
        return "our" if side == self.me else "the opponent's"

    def mon(self, side: SideId | None, name: str | None) -> str:
        return f"{self.whose(side)} {pretty(name)}"

    def knockouts(self) -> list[tuple[Event, Event]]:
        """(FAINT, the DAMAGE event that caused it), excluding recoil faints."""
        out, last_hit = [], {}
        for e in self.r.events:
            if e.kind == "DAMAGE" and e.detail != "recoil":
                last_hit[e.target] = e
            elif e.kind == "FAINT" and e.detail != "recoil" and e.actor in last_hit:
                hit = last_hit[e.actor]
                if hit.turn == e.turn:
                    out.append((e, hit))
        return out


def _outcome(n: _Narrator) -> dict:
    r = n.r
    them: SideId = "p2" if n.me == "p1" else "p1"
    fainted = {s: sum(1 for e in r.events if e.kind == "FAINT" and e.side == s) for s in ("p1", "p2")}
    standing = {s: r.team_sizes.get(s, 0) - fainted[s] for s in ("p1", "p2")}
    end = next((e for e in r.events if e.kind == "TURN_CAP"), None)

    head = (f"Draw after {r.turns} turns" if r.winner is None
            else f"We won in {r.turns} turns" if r.winner == n.me
            else f"We lost in {r.turns} turns")
    if end is not None:
        why = ("neither active Pokémon could damage the other" if (end.detail or "").startswith("stalemate")
               else "the turn limit was reached")
        hp = _hp_shares(end.detail)
        body = (f": {why}, so it was decided on remaining HP "
                f"(our team {hp.get(n.me, 0):.0%}, theirs {hp.get(them, 0):.0%}; "
                f"{standing[n.me]} of ours and {standing[them]} of theirs still standing)")
    elif r.winner == n.me:
        body = f", with {standing[n.me]} of our {r.team_sizes.get(n.me, 0)} Pokémon still standing"
    elif r.winner == them:
        body = f"; the opponent still had {standing[them]} of {r.team_sizes.get(them, 0)} standing"
    else:
        body = ": both last Pokémon fainted on the same turn"
    return {"kind": "outcome", "text": head + body + ".", "turns": [r.turns] if r.turns else []}


def _first_ko(n: _Narrator) -> dict | None:
    kos = n.knockouts()
    if not kos:
        return None
    faint, hit = kos[0]
    moves = [e for e in n.r.events if e.turn == faint.turn and e.kind == "MOVE"]
    first = moves[0] if moves else None
    eff = " a super-effective" if (hit.effectiveness or 1) > 1 else ""
    victim = n.mon(faint.side, faint.actor)
    if first is not None and first.actor == hit.actor and first.side == hit.side:
        reason = (first.detail or "").removeprefix("first:")
        why = {"priority": "thanks to move priority", "speed": "by being faster",
               "speed tie": "after winning a speed tie"}.get(reason, "")
        text = (f"First knockout, turn {faint.turn}: {n.mon(hit.side, hit.actor)} moved first {why}".rstrip()
                + f" and knocked out {victim} with{eff} {pretty_move(hit.move)}.")
    else:
        text = (f"First knockout, turn {faint.turn}: {n.mon(hit.side, hit.actor)} knocked out {victim} "
                f"with{eff} {pretty_move(hit.move)}.")
    return {"kind": "first_ko", "text": text, "turns": [faint.turn]}


def _super_effective(n: _Narrator) -> list[dict]:
    kos = n.knockouts()[1:]  # the first KO is already described
    out = []
    for side in (n.me, "p2" if n.me == "p1" else "p1"):
        se = [(f, h) for f, h in kos if h.side == side and (h.effectiveness or 1) > 1]
        if not se:
            continue
        items = [f"{pretty(h.actor)}'s {pretty_move(h.move)} on {pretty(f.actor)} "
                 f"(turn {f.turn}, {h.effectiveness:g}×)" for f, h in se[:MAX_LISTED]]
        more = f", and {len(se) - MAX_LISTED} more" if len(se) > MAX_LISTED else ""
        who = "We" if side == n.me else "The opponent"
        noun = "knockout" if len(se) == 1 else "knockouts"
        out.append({"kind": "super_effective",
                    "text": f"{who} landed {len(se)} super-effective {noun}: " + "; ".join(items) + more + ".",
                    "turns": [f.turn for f, _ in se]})
    return out


def _immunity(n: _Narrator) -> list[dict]:
    groups: OrderedDict[tuple, list[int]] = OrderedDict()
    for e in n.r.events:
        if e.kind == "IMMUNE":
            groups.setdefault((e.side, e.actor, e.move, e.target, e.detail), []).append(e.turn)
    out = []
    for (side, actor, move, target, detail), turns in groups.items():
        kind, _, what = (detail or "").partition(":")
        because = (f"because of its {pretty_move(what)} ability" if kind == "ability"
                   else f"because {pretty(what)} types are immune to it" if what
                   else "because it is immune")
        target_side = "p2" if side == "p1" else "p1"
        out.append({"kind": "immunity",
                    "text": (f"On {_turns_text(turns)}, {n.mon(side, actor)}'s {pretty_move(move)} had no effect "
                             f"on {n.mon(target_side, target)} {because}."),
                    "turns": turns})
    return out


def _intimidate(n: _Narrator) -> list[dict]:
    """One line per side whose Attack Intimidate lowered (turn 0 = before the first move)."""
    out = []
    for side in (n.me, "p2" if n.me == "p1" else "p1"):
        hits = [e for e in n.r.events if e.kind == "STAT" and e.side == side
                and (e.detail or "").endswith("; ability:intimidate")]
        if not hits:
            continue
        foe = "p2" if side == "p1" else "p1"
        items = [f"{pretty(e.target)} on {pretty(e.actor)} "
                 + ("at the start" if e.turn == 0 else f"on turn {e.turn}") for e in hits[:MAX_LISTED]]
        more = f", and {len(hits) - MAX_LISTED} more" if len(hits) > MAX_LISTED else ""
        times = "once" if len(hits) == 1 else "twice" if len(hits) == 2 else f"{len(hits)} times"
        turns = [e.turn for e in hits]
        out.append({"kind": "intimidate",
                    "text": (f"{n.whose(foe).capitalize()} Intimidate lowered {n.whose(side)} Attack {times}: "
                             + "; ".join(items) + more + "."),
                    "turns": turns})
    return out


def explain(result: BattleResult, perspective: SideId = "p1") -> list[dict]:
    n = _Narrator(result, perspective)
    lines = [_outcome(n)]
    if (ko := _first_ko(n)) is not None:
        lines.append(ko)
    lines += _super_effective(n)
    lines += _immunity(n)
    lines += _intimidate(n)
    return lines


def summarize(result: BattleResult, perspective: SideId = "p1") -> BattleResult:
    """Fill result.summary in place (as {text, turns, kind}) and return it."""
    result.summary = explain(result, perspective)
    return result
