"""Season validator: the brief's BST example, boundaries, bans, limits, learnsets, opponents."""

import pytest

from app import db
from app.rules.config import load_season, parse_season
from app.rules.dex import Dex
from app.rules.validator import Team, validate
from tests import factory
from tests.factory import entry, mon

S1 = load_season(db.REPO_ROOT / "seasons" / "s1.yaml")
BRIEF_BSTS = [600, 520, 490, 460, 450, 430]


def team(*entries, season="S1"):
    return Team.model_validate({"season": season, "team": list(entries)})


def six(names):
    return team(*(entry(i + 1, n) for i, n in enumerate(names)))


def codes(result):
    return sorted(v.code for v in result.violations)


@pytest.fixture
def brief_dex(tmp_path):
    """The brief's example team plus a 451 swap-in and boundary/flag variants."""
    mons = [mon(f"m{b}", b) for b in BRIEF_BSTS] + [
        mon("m451", 451), mon("m449", 449),
        mon("legend", 580, legendary=True), mon("myth", 600, mythical=True),
        mon("tusk", 570, category="paradox"), mon("nihil", 570, category="ultra_beast"),
        mon("mystery", 400, unknown=True),
        mon("rotom", 440), mon("rotom-wash", 520, species="rotom", is_default=False),
        mon("dragon1", 480, types=("dragon",)), mon("dragon2", 300, types=("dragon", "ground")),
        mon("dragon3", 310, types=("dragon",)),
        mon("swsh-only", 400, moves=["earthquake", "tackle"], vg="sword-shield"),
        mon("lev", 400, abilities=("levitate",)),
        mon("statusonly", 400, moves=["swords-dance", "protect"]),
    ]
    return factory.build(tmp_path, mons)


# ---------------------------------------------------------------- BST caps (the brief's example)

def test_brief_example_is_legal_with_counts_1_2_4(brief_dex):
    r = validate(six([f"m{b}" for b in BRIEF_BSTS]), S1, brief_dex)
    assert r.legal, r.violations
    assert [(c.gt, c.count, c.max, c.ok) for c in r.cap_counts] == [
        (550, 1, 1, True), (500, 2, 2, True), (450, 4, 4, True)]
    assert r.cap_counts[2].members == ["m600", "m520", "m490", "m460"]


def test_swapping_430_for_451_breaks_the_450_cap(brief_dex):
    r = validate(six(["m600", "m520", "m490", "m460", "m450", "m451"]), S1, brief_dex)
    assert codes(r) == ["BST_CAP"]
    assert "over 450" in r.violations[0].message
    assert r.cap_counts[2].count == 5 and not r.cap_counts[2].ok


def test_exactly_450_is_outside_the_count_and_451_inside(brief_dex):
    at = validate(six(["m450", "m449", "m430", "m460", "m490", "m520"]), S1, brief_dex)
    assert at.cap_counts[2].count == 3  # 460, 490, 520 — not 450
    over = validate(six(["m451", "m449", "m430", "m460", "m490", "m520"]), S1, brief_dex)
    assert over.cap_counts[2].count == 4


def test_one_member_counts_toward_every_cap_it_exceeds(brief_dex):
    r = validate(six(["m600", "m449", "m430", "mystery", "rotom", "m450"]), S1, brief_dex)
    assert [c.count for c in r.cap_counts] == [1, 1, 1]


def test_cap_of_zero_rejects_any_member_above(brief_dex):
    """The review rehearsal: lower the BST > 550 cap from 1 to 0."""
    s2 = parse_season({**S1.model_dump(), "season": "S2",
                       "limits": {**S1.limits.model_dump(), "bst_caps": [{"gt": 550, "max": 0}]}})
    r = validate(six([f"m{b}" for b in BRIEF_BSTS]), s2, brief_dex)
    assert r.legal is False
    assert codes(r) == ["BST_CAP", "WRONG_SEASON"]


# ---------------------------------------------------------------- roster rules

def test_duplicate_species_including_other_forms(brief_dex):
    r = validate(six(["rotom", "m430", "m449", "m450", "m460", "m490"]), S1, brief_dex)
    assert r.legal
    dup = six(["m430", "m430", "m449", "m450", "m460", "m490"])
    assert "DUPLICATE" in codes(validate(dup, S1, brief_dex))


def test_non_default_form_rejected(brief_dex):
    r = validate(six(["rotom-wash", "m430", "m449", "m450", "m460", "m490"]), S1, brief_dex)
    assert "NOT_DEFAULT_FORM" in codes(r)


@pytest.mark.parametrize("name,category", [
    ("legend", "legendary"), ("myth", "mythical"), ("tusk", "paradox"), ("nihil", "ultra beast")])
def test_each_banned_category(brief_dex, name, category):
    r = validate(six([name, "m430", "m449", "m450", "m460", "rotom"]), S1, brief_dex)
    msgs = [v.message for v in r.violations if v.code == "BANNED_CATEGORY"]
    assert msgs and category in msgs[0]


def test_unknown_classification_is_never_eligible(brief_dex):
    r = validate(six(["mystery", "m430", "m449", "m450", "m460", "rotom"]), S1, brief_dex)
    assert codes(r) == ["UNKNOWN_CLASSIFICATION"]


def test_unknown_pokemon_and_move(brief_dex):
    r = validate(team(entry(1, "missingno"), entry(2, "m430", moves=["earthquak"]),
                      *(entry(i, n) for i, n in [(3, "m449"), (4, "m450"), (5, "m460"), (6, "rotom")])),
                 S1, brief_dex)
    assert {"UNKNOWN_POKEMON", "UNKNOWN_MOVE"} <= set(codes(r))


def test_team_size_and_slots(brief_dex):
    r = validate(team(entry(1, "m430"), entry(3, "m449")), S1, brief_dex)
    assert {"TEAM_SIZE", "INVALID_SLOTS"} <= set(codes(r))


# ---------------------------------------------------------------- season bans and limits

def season_with(**overrides):
    raw = S1.model_dump()
    for section, values in overrides.items():
        raw[section] = {**raw[section], **values}
    return parse_season(raw)


BASE = ["m430", "m449", "m450", "m460", "m490", "rotom"]


def test_banned_pokemon_by_name_or_species(brief_dex):
    assert "BANNED_POKEMON" in codes(validate(six(BASE), season_with(bans={"pokemon": ["m430"]}), brief_dex))
    assert "BANNED_POKEMON" in codes(validate(six(BASE), season_with(bans={"pokemon": ["rotom"]}), brief_dex))


def test_banned_move_and_ability(brief_dex):
    s = season_with(bans={"moves": ["earthquake"], "abilities": ["levitate"]})
    t = six(["lev", "m430", "m449", "m450", "m460", "rotom"])
    t.team[0].ability = "levitate"
    found = codes(validate(t, s, brief_dex))
    assert "BANNED_MOVE" in found and "BANNED_ABILITY" in found


def test_banned_type(brief_dex):
    r = validate(six(["dragon1", "m430", "m449", "m450", "m460", "rotom"]), season_with(bans={"types": ["dragon"]}), brief_dex)
    assert codes(r) == ["BANNED_TYPE"]


def test_member_bst_bounds_and_total(brief_dex):
    s = season_with(limits={"member_bst": {"min": 435, "max": 480}, "total_bst_max": 2700})
    r = validate(six(BASE), s, brief_dex)
    found = codes(r)
    assert found.count("MEMBER_BST") == 2  # 430 below, 490 above
    assert "TOTAL_BST" in found              # 430+449+450+460+490+440 = 2719


def test_max_per_type(brief_dex):
    t = six(["dragon1", "dragon2", "dragon3", "m430", "m449", "rotom"])
    assert codes(validate(t, season_with(limits={"max_per_type": 3}), brief_dex)) == []
    r = validate(t, season_with(limits={"max_per_type": 2}), brief_dex)
    # 3 dragon (dragon1-3) and 3 normal (m430, m449, rotom: the factory's default type)
    assert sorted(v.message for v in r.violations) == [
        "3 members are dragon-type (max 2)", "3 members are normal-type (max 2)"]


# ---------------------------------------------------------------- abilities and moves

def test_illegal_ability(brief_dex):
    t = six(BASE)
    t.team[0].ability = "levitate"
    assert codes(validate(t, S1, brief_dex)) == ["ILLEGAL_ABILITY"]


def test_move_outside_scarlet_violet_is_illegal_under_strict(brief_dex):
    t = six(["swsh-only", "m430", "m449", "m450", "m460", "rotom"])
    r = validate(t, S1, brief_dex)
    assert codes(r) == ["ILLEGAL_MOVE", "ILLEGAL_MOVE", "NO_DAMAGING_MOVE"]


def test_fallback_policy_uses_latest_version_group(brief_dex):
    t = six(["swsh-only", "m430", "m449", "m450", "m460", "rotom"])
    assert validate(t, season_with(learnset={"policy": "fallback"}), brief_dex).legal


def test_too_many_and_duplicate_moves(brief_dex):
    t = six(BASE)
    t.team[0].moves = ["earthquake", "outrage", "fire-fang", "stone-edge", "tackle"]
    t.team[1].moves = ["tackle", "tackle"]
    found = codes(validate(t, S1, brief_dex))
    assert "TOO_MANY_MOVES" in found and "DUPLICATE_MOVE" in found


def test_member_with_no_damaging_move(brief_dex):
    t = six(["statusonly", "m430", "m449", "m450", "m460", "rotom"])
    t.team[0].moves = ["swords-dance", "protect"]
    assert codes(validate(t, S1, brief_dex)) == ["NO_DAMAGING_MOVE"]


def test_all_problems_reported_at_once(brief_dex):
    t = six(["legend", "rotom-wash", "m600", "m520", "m490", "m460"])
    t.team[0].ability = "levitate"
    found = set(codes(validate(t, S1, brief_dex)))
    assert {"BANNED_CATEGORY", "NOT_DEFAULT_FORM", "ILLEGAL_ABILITY", "BST_CAP"} <= found


# ---------------------------------------------------------------- opponents

def test_opponents_skip_roster_rules(brief_dex):
    t = six(["legend", "myth", "tusk", "nihil", "m600", "rotom-wash"])
    assert not validate(t, S1, brief_dex).legal
    r = validate(t, S1, brief_dex, role="opponent")
    assert r.legal and r.cap_counts == []


def test_opponents_still_need_valid_structure(brief_dex):
    r = validate(team(entry(1, "missingno")), S1, brief_dex, role="opponent")
    assert {"TEAM_SIZE", "UNKNOWN_POKEMON"} <= set(codes(r))


# ---------------------------------------------------------------- real snapshot (skipped if absent)

SNAPSHOT = db.DEFAULT_DB_PATH


@pytest.mark.skipif(not SNAPSHOT.exists() or SNAPSHOT.stat().st_size == 0, reason="snapshot not built")
def test_brief_sample_slot_on_real_snapshot():
    """The brief's sample: garchomp / rough-skin / earthquake, outrage, fire-fang, stone-edge."""
    dex = Dex(db.connect(SNAPSHOT))
    season = load_season(db.REPO_ROOT / "seasons" / "s1.yaml", dex.conn)
    t = team({"slot": 1, "pokemon": "garchomp", "ability": "rough-skin",
              "moves": ["earthquake", "outrage", "fire-fang", "stone-edge"]})
    r = validate(t, season, dex)
    assert codes(r) == ["TEAM_SIZE"]  # the slot itself is legal; only the team is incomplete
    for banned in ("mewtwo", "great-tusk", "nihilego"):
        t2 = team({"slot": 1, "pokemon": banned, "ability": next(iter(dex.mon(banned).abilities)),
                   "moves": []})
        assert "BANNED_CATEGORY" in codes(validate(t2, season, dex))
