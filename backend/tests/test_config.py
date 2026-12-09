import pytest

from app import db
from app.rules.config import ConfigError, load_season, parse_season, check_references
from tests import factory

S1_PATH = db.REPO_ROOT / "seasons" / "s1.yaml"
MINIMAL = {"season": "SX", "bans": {}, "limits": {}}


def test_s1_file_loads_with_brief_rules():
    s = load_season(S1_PATH)
    assert s.season == "S1"
    assert set(s.bans.categories) == {"legendary", "mythical", "paradox", "ultra_beast"}
    assert [(c.gt, c.max) for c in s.limits.bst_caps] == [(550, 1), (500, 2), (450, 4)]
    assert (s.format.level, s.format.ivs, s.format.evs, s.format.nature) == (50, 31, 0, "neutral")
    assert (s.team.size, s.team.max_moves, s.team.default_form_only) == (6, 4, True)
    assert (s.learnset.version_group, s.learnset.policy) == ("scarlet-violet", "strict")


def test_unknown_key_fails_loudly_and_names_it():
    with pytest.raises(ConfigError, match=r"limits\.bst_cap"):
        parse_season({**MINIMAL, "limits": {"bst_cap": []}})  # typo of bst_caps


def test_unknown_top_level_key_fails():
    with pytest.raises(ConfigError, match="max_legendaries"):
        parse_season({**MINIMAL, "max_legendaries": 1})


@pytest.mark.parametrize("missing", ["bans", "limits", "season"])
def test_required_sections(missing):
    raw = dict(MINIMAL)
    del raw[missing]
    with pytest.raises(ConfigError, match=missing):
        parse_season(raw)


def test_unknown_category_rejected():
    with pytest.raises(ConfigError, match="categories"):
        parse_season({**MINIMAL, "bans": {"categories": ["starter"]}})


def test_negative_cap_and_impossible_team_rules_rejected():
    with pytest.raises(ConfigError):
        parse_season({**MINIMAL, "limits": {"bst_caps": [{"gt": 550, "max": -1}]}})
    with pytest.raises(ConfigError, match="min_damaging_moves"):
        parse_season({**MINIMAL, "team": {"max_moves": 1, "min_damaging_moves": 2}})


def test_rules_hash_changes_with_rules_only():
    a = parse_season({**MINIMAL, "limits": {"bst_caps": [{"gt": 550, "max": 1}]}})
    b = parse_season({**MINIMAL, "limits": {"bst_caps": [{"gt": 550, "max": 1}]}})
    c = parse_season({**MINIMAL, "limits": {"bst_caps": [{"gt": 550, "max": 0}]}})
    assert a.rules_hash == b.rules_hash != c.rules_hash


def test_reference_typos_are_reported(tmp_path):
    dex = factory.build(tmp_path, [factory.mon("garchomp", 600)])
    s = parse_season({**MINIMAL, "bans": {"moves": ["earthquak"], "pokemon": ["garchomp", "missingno"],
                                          "types": ["dragon", "cosmic"]},
                      "learnset": {"version_group": "scarlet-violett"}})
    problems = " ".join(check_references(s, dex.conn))
    for typo in ("earthquak", "missingno", "cosmic", "scarlet-violett"):
        assert typo in problems
    assert "'garchomp'" not in problems and "'dragon'" not in problems


def test_load_season_with_connection_rejects_typos(tmp_path):
    dex = factory.build(tmp_path, [factory.mon("garchomp", 600)])
    bad = tmp_path / "s2.yaml"
    bad.write_text("season: S2\nbans: {moves: [earthquak]}\nlimits: {}\n")
    with pytest.raises(ConfigError, match="earthquak"):
        load_season(bad, dex.conn)


def test_not_yaml_mapping(tmp_path):
    p = tmp_path / "x.yaml"
    p.write_text("- just\n- a list\n")
    with pytest.raises(ConfigError, match="mapping"):
        load_season(p)
