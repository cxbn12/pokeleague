"""Event schema: JSON round trip, and a golden battle that pins the engine's exact output.

If an engine change is intended to alter battles, bump ENGINE_VERSION and regenerate with
    UPDATE_GOLDEN=1 .venv/bin/pytest tests/test_events.py
then review the diff of tests/golden/battle_seed42.json in the commit.
"""

import json
import os
from pathlib import Path

import pytest

from app import db
from app.battle.engine import ENGINE_VERSION, simulate
from app.battle.events import BattleResult, Event
from app.rules.config import BattleFormat
from app.rules.dex import Dex
from tests.test_engine import TEAM_A, TEAM_B

SNAPSHOT = db.DEFAULT_DB_PATH
GOLDEN = Path(__file__).parent / "golden" / "battle_seed42.json"
needs_snapshot = pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0,
                                    reason="snapshot not built")


@pytest.fixture(scope="module")
def result():
    return simulate(TEAM_A, TEAM_B, Dex(db.connect(SNAPSHOT)), BattleFormat(), seed=42)


def test_event_drops_empty_fields_and_round_trips():
    e = Event(turn=3, kind="DAMAGE", side="p1", actor="garchomp", target="heatran", move="earthquake",
              damage=200, hp_after=0, max_hp=166, effectiveness=4.0)
    d = e.to_dict()
    assert "detail" not in d and d["hp_after"] == 0     # 0 is kept, only None is dropped
    assert Event.from_dict(json.loads(json.dumps(d))) == e


def test_event_rejects_unknown_fields_and_kinds():
    with pytest.raises(ValueError, match="unknown event fields"):
        Event.from_dict({"turn": 1, "kind": "MOVE", "power": 90})
    with pytest.raises(ValueError, match="unknown event kind"):
        Event.from_dict({"turn": 1, "kind": "SWITCH"})


@needs_snapshot
def test_battle_result_round_trips_through_json(result):
    text = json.dumps(result.to_dict())
    again = BattleResult.from_dict(json.loads(text))
    assert again == result and json.dumps(again.to_dict()) == text


@needs_snapshot
def test_battle_shape(result):
    ev = result.events
    assert [e.kind for e in ev[:2]] == ["SEND_OUT", "SEND_OUT"] and ev[0].turn == 0
    assert ev[-1].kind == "WIN" and ev[-1].side == result.winner
    assert all(a.turn <= b.turn for a, b in zip(ev, ev[1:]))
    assert max(e.turn for e in ev) == result.turns


@needs_snapshot
def test_golden_battle(result):
    """Same teams + seed + engine version must give byte-identical events."""
    data = result.to_dict()
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    golden = json.loads(GOLDEN.read_text())
    assert golden["engine_version"] == ENGINE_VERSION, \
        "engine version changed: regenerate the golden file (see module docstring)"
    assert data == golden, "battle output changed without an ENGINE_VERSION bump"
