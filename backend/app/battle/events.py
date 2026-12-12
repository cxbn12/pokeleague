"""Structured battle events. Explanations, the UI log and tests all read these, never free text.

Schema (JSON, fields that are None are omitted):
  Event         {turn, kind, side?, actor?, target?, move?, damage?, hp_after?, max_hp?,
                 effectiveness?, detail?}
  BattleResult  {winner: "p1"|"p2"|null, turns, seed, engine_version, team_sizes: {p1, p2},
                 summary: [{kind, text, turns}], events: [Event]}
kind: SEND_OUT, MOVE, MISS, DAMAGE, IMMUNE, STAT, FAINT, TURN_CAP, WIN.
STAT is a stat-stage change on the actor; detail is "<stat>:<change> -> <new stage>", e.g.
"spa:-2 -> -4" after a second Draco Meteor. A change caused by an ability names it and, as
target, the Pokémon it came from: "atk:-1 -> -1; ability:intimidate" (target = the Intimidate
user); "atk:blocked; ability:clear-body" when an ability stops the drop. Turn 0 holds the leads'
SEND_OUT and their Intimidate.
A battle is fully determined by (teams, policies, seed, engine_version); tests/golden pins one.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

EventKind = Literal["SEND_OUT", "MOVE", "MISS", "DAMAGE", "IMMUNE", "STAT", "FAINT", "TURN_CAP", "WIN"]
SideId = Literal["p1", "p2"]
EVENT_KINDS = frozenset(EventKind.__args__)


@dataclass(frozen=True)
class Event:
    turn: int
    kind: EventKind
    side: SideId | None = None        # side of the actor
    actor: str | None = None          # Pokémon name; unambiguous with `side`, as a team holds each
    target: str | None = None         # species once
    move: str | None = None
    damage: int | None = None
    hp_after: int | None = None
    max_hp: int | None = None
    effectiveness: float | None = None
    detail: str | None = None         # "first:priority|speed|speed tie" (on the turn's first
                                      # MOVE), "crit", "recoil", "type:flying", "ability:levitate", "slot 2",
                                      # "by garchomp earthquake", "turn cap; hp_share p1=.. p2=.."

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}

    @classmethod
    def from_dict(cls, d: dict) -> "Event":
        unknown = set(d) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown event fields: {sorted(unknown)}")
        if d.get("kind") not in EVENT_KINDS:
            raise ValueError(f"unknown event kind: {d.get('kind')!r}")
        return cls(**d)


@dataclass
class BattleResult:
    winner: SideId | None             # None = draw
    turns: int
    seed: int
    engine_version: str
    events: list[Event]
    summary: list[dict] = field(default_factory=list)   # [{kind, text, turns}], filled by explain.py
    team_sizes: dict[str, int] = field(default_factory=dict)   # {"p1": 6, "p2": 6}

    def to_dict(self) -> dict:
        return {"winner": self.winner, "turns": self.turns, "seed": self.seed,
                "engine_version": self.engine_version, "team_sizes": self.team_sizes, "summary": self.summary,
                "events": [e.to_dict() for e in self.events]}

    @classmethod
    def from_dict(cls, d: dict) -> "BattleResult":
        return cls(winner=d["winner"], turns=d["turns"], seed=d["seed"], engine_version=d["engine_version"],
                   events=[Event.from_dict(e) for e in d["events"]], summary=list(d.get("summary", [])),
                   team_sizes=dict(d.get("team_sizes", {})))
