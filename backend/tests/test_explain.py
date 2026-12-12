"""Explanations from hand-written event lists: each detector, both perspectives, and turn citations."""

from app.battle.events import BattleResult, Event
from app.battle.explain import _turns_text, explain, summarize


def E(turn, kind, **kw):
    return Event(turn=turn, kind=kind, **kw)


def result(events, winner="p1", turns=None, sizes=(2, 2)):
    turns = turns if turns is not None else max(e.turn for e in events)
    return BattleResult(winner=winner, turns=turns, seed=0, engine_version="test",
                        events=events + [E(turns, "WIN", side=winner)],
                        team_sizes={"p1": sizes[0], "p2": sizes[1]})


def hit(turn, side, actor, target, move, dmg, hp_after, eff=1.0, detail=None):
    return E(turn, "DAMAGE", side=side, actor=actor, target=target, move=move, damage=dmg,
             hp_after=hp_after, max_hp=200, effectiveness=eff, detail=detail)


def mv(turn, side, actor, target, move, first=None):
    return E(turn, "MOVE", side=side, actor=actor, target=target, move=move,
             detail=f"first:{first}" if first else None)


LEADS = [E(0, "SEND_OUT", side="p1", actor="garchomp", detail="slot 1"),
         E(0, "SEND_OUT", side="p2", actor="heatran", detail="slot 1")]

# Turn 1: Garchomp outspeeds and KOs Heatran with a 4x Earthquake.
# Turn 2: Lucario comes in and hits first with priority Mach Punch; Garchomp KOs it (2x).
BATTLE = LEADS + [
    mv(1, "p1", "garchomp", "heatran", "earthquake", first="speed"),
    hit(1, "p1", "garchomp", "heatran", "earthquake", 200, 0, eff=4.0),
    E(1, "FAINT", side="p2", actor="heatran", detail="by garchomp earthquake"),
    E(1, "SEND_OUT", side="p2", actor="lucario", detail="slot 2"),
    mv(2, "p2", "lucario", "garchomp", "mach-punch", first="priority"),
    hit(2, "p2", "lucario", "garchomp", "mach-punch", 40, 143),
    mv(2, "p1", "garchomp", "lucario", "earthquake"),
    hit(2, "p1", "garchomp", "lucario", "earthquake", 200, 0, eff=2.0),
    E(2, "FAINT", side="p2", actor="lucario", detail="by garchomp earthquake"),
]


def kinds(lines):
    return [l["kind"] for l in lines]


def test_outcome_and_first_ko_cite_turns():
    lines = explain(result(BATTLE, turns=2))
    assert kinds(lines) == ["outcome", "first_ko", "super_effective"]
    assert lines[0]["text"] == "We won in 2 turns, with 2 of our 2 Pokémon still standing."
    assert lines[1] == {"kind": "first_ko", "turns": [1], "text":
                        "First knockout, turn 1: our Garchomp moved first by being faster and knocked out "
                        "the opponent's Heatran with a super-effective Earthquake."}
    # the first KO is not repeated in the super-effective list
    assert lines[2]["turns"] == [2] and "Lucario (turn 2, 2×)" in lines[2]["text"]


def test_other_perspective_swaps_our_and_theirs():
    lines = explain(result(BATTLE, turns=2), perspective="p2")
    assert lines[0]["text"].startswith("We lost in 2 turns; the opponent still had 2 of 2")
    assert "the opponent's Garchomp moved first" in lines[1]["text"] and "our Heatran" in lines[1]["text"]
    assert lines[2]["text"].startswith("The opponent landed 1 super-effective knockout")


def test_ko_by_the_slower_side_does_not_claim_it_moved_first():
    events = LEADS + [
        mv(1, "p2", "heatran", "garchomp", "flamethrower", first="speed"),
        hit(1, "p2", "heatran", "garchomp", "flamethrower", 50, 150),
        mv(1, "p1", "garchomp", "heatran", "earthquake"),
        hit(1, "p1", "garchomp", "heatran", "earthquake", 200, 0, eff=4.0),
        E(1, "FAINT", side="p2", actor="heatran", detail="by garchomp earthquake"),
    ]
    text = explain(result(events, sizes=(1, 1)))[1]["text"]
    assert "moved first" not in text and text.startswith("First knockout, turn 1: our Garchomp knocked out")


def test_priority_and_speed_tie_reasons():
    for reason, words in [("priority", "thanks to move priority"), ("speed tie", "after winning a speed tie")]:
        events = LEADS + [mv(1, "p1", "garchomp", "heatran", "earthquake", first=reason),
                          hit(1, "p1", "garchomp", "heatran", "earthquake", 200, 0),
                          E(1, "FAINT", side="p2", actor="heatran")]
        assert words in explain(result(events, sizes=(1, 1)))[1]["text"]


def test_recoil_faints_are_not_knockouts():
    events = LEADS + [mv(1, "p1", "garchomp", "heatran", "struggle"),
                      hit(1, "p1", "garchomp", "heatran", "struggle", 10, 190),
                      hit(1, "p1", "garchomp", "garchomp", "struggle", 1, 0, detail="recoil"),
                      E(1, "FAINT", side="p1", actor="garchomp", detail="recoil")]
    assert "first_ko" not in kinds(explain(result(events, winner="p2", sizes=(1, 1))))


def test_immunity_groups_repeated_turns_and_names_the_cause():
    events = LEADS + [
        *[E(t, "IMMUNE", side="p1", actor="garchomp", target="rotom-wash", move="earthquake",
            effectiveness=0.0, detail="ability:levitate") for t in (1, 2, 3, 5)],
        E(4, "IMMUNE", side="p2", actor="snorlax", target="gengar", move="body-slam", effectiveness=0.0,
          detail="type:ghost"),
    ]
    lines = [l for l in explain(result(events, sizes=(1, 1))) if l["kind"] == "immunity"]
    assert lines[0]["turns"] == [1, 2, 3, 5]
    assert lines[0]["text"] == ("On turns 1–3 and 5, our Garchomp's Earthquake had no effect on the opponent's "
                                "Rotom-Wash because of its Levitate ability.")
    assert lines[1]["text"] == ("On turn 4, the opponent's Snorlax's Body Slam had no effect on our Gengar "
                                "because Ghost types are immune to it.")


def test_turn_cap_and_stalemate_outcomes():
    for detail, words in [("turn cap; hp_share p1=0.400 p2=0.250", "the turn limit was reached"),
                          ("stalemate; hp_share p1=0.400 p2=0.250", "neither active Pokémon could damage")]:
        events = LEADS + [E(300, "TURN_CAP", detail=detail)]
        text = explain(result(events, turns=300, sizes=(1, 1)))[0]["text"]
        assert words in text and "our team 40%, theirs 25%" in text and text.startswith("We won in 300 turns")


def test_draw():
    events = LEADS + [E(9, "TURN_CAP", detail="stalemate; hp_share p1=0.500 p2=0.500")]
    assert explain(result(events, winner=None, turns=9, sizes=(1, 1)))[0]["text"].startswith("Draw after 9 turns")


def test_summarize_fills_the_result():
    r = summarize(result(BATTLE, turns=2))
    assert r.summary and r.to_dict()["summary"][0]["kind"] == "outcome"


def test_turn_ranges():
    assert _turns_text([4]) == "turn 4"
    assert _turns_text([1, 2]) == "turns 1–2"
    assert _turns_text([1, 3]) == "turns 1 and 3"
    assert _turns_text([7, 1, 2, 3, 9, 10]) == "turns 1–3, 7 and 9–10"


def test_intimidate_line_lists_each_drop_from_events():
    ev = [Event(0, "SEND_OUT", "p1", "pawmot"), Event(0, "SEND_OUT", "p2", "tauros"),
          Event(0, "STAT", "p1", "pawmot", target="tauros", detail="atk:-1 -> -1; ability:intimidate"),
          Event(3, "STAT", "p1", "hawlucha", target="arcanine", detail="atk:-1 -> -1; ability:intimidate"),
          Event(4, "STAT", "p2", "gyarados", target="metagross", detail="atk:blocked; ability:clear-body"),
          Event(5, "WIN", "p2")]
    lines = explain(BattleResult("p2", 5, 0, "test", ev), "p1")
    [line] = [x for x in lines if x["kind"] == "intimidate"]
    assert line["turns"] == [0, 3]
    assert line["text"] == ("The opponent's Intimidate lowered our Attack twice: "
                            "Tauros on Pawmot at the start; Arcanine on Hawlucha on turn 3.")
