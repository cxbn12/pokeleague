"""Parsing and snapshot writing for the sync script, using small PokeAPI-shaped fixtures (no network)."""

from app import db
from scripts import sync_pokeapi as sync


def named(n):
    return {"name": n, "url": f"https://pokeapi.co/api/v2/x/{n}/"}


SPECIES = {
    "name": "rotom", "is_legendary": False, "is_mythical": False,
    "genera": [{"genus": "プラズマポケモン", "language": named("ja")},
               {"genus": "Plasma Pokémon", "language": named("en")}],
    "varieties": [{"is_default": True, "pokemon": named("rotom")},
                  {"is_default": False, "pokemon": named("rotom-wash")}],
}


def pokemon_json(pid=479, name="rotom", stats=(50, 50, 77, 95, 77, 91), types=("electric", "ghost"), moves=None):
    keys = ["hp", "attack", "defense", "special-attack", "special-defense", "speed"]
    return {
        "id": pid, "name": name, "is_default": True, "species": named("rotom"),
        "stats": [{"base_stat": v, "stat": named(k)} for k, v in zip(keys, stats)],
        "types": [{"slot": i + 1, "type": named(t)} for i, t in enumerate(types)],
        "abilities": [{"ability": named("levitate"), "is_hidden": False, "slot": 1}],
        "moves": moves or [],
    }


def learn(move, *vgs):
    return {"move": named(move), "version_group_details": [
        {"version_group": named(vg), "move_learn_method": named("machine"), "level_learned_at": 0} for vg in vgs]}


VG_INFO = {
    "sword-shield": {"ord": 20, "generation": "generation-viii"},
    "sun-moon": {"ord": 17, "generation": "generation-vii"},
    "scarlet-violet": {"ord": 27, "generation": "generation-ix"},
    "champions": {"ord": 32, "generation": "generation-ix"},
}


def test_parse_species_picks_english_genus_and_default_variety():
    s = sync.parse_species(SPECIES)
    assert s["genus"] == "Plasma Pokémon"
    assert s["default_variety"] == "rotom"
    assert s["varieties"] == ["rotom", "rotom-wash"]
    assert (s["is_legendary"], s["is_mythical"]) == (0, 0)


def test_parse_pokemon_stats_bst_types():
    p = sync.parse_pokemon(pokemon_json())
    assert (p["hp"], p["spa"], p["spe"]) == (50, 95, 91)
    assert p["bst"] == 440
    assert (p["type1"], p["type2"]) == ("electric", "ghost")
    assert p["abilities"] == [("levitate", 0, 1)]


def test_parse_move_skips_non_battle_moves():
    base = {"id": 1, "name": "thunderbolt", "type": named("electric"), "power": 90, "accuracy": 100,
            "priority": 0, "damage_class": named("special"), "pp": 15}
    assert sync.parse_move(base)["damage_class"] == "special"
    assert sync.parse_move({**base, "type": named("shadow")}) is None
    assert sync.parse_move({**base, "damage_class": None}) is None


def test_type_relations_default_to_neutral():
    rows = sync.parse_type_relations({"name": "ground", "damage_relations": {
        "double_damage_to": [named("fire")], "half_damage_to": [named("grass")],
        "no_damage_to": [named("flying")]}})
    m = {d: x for _, d, x in rows}
    assert len(rows) == 18
    assert (m["fire"], m["grass"], m["flying"], m["water"]) == (2.0, 0.5, 0.0, 1.0)


def test_kept_version_groups_gen9_plus_latest():
    ls = [("a", "sun-moon", "machine"), ("b", "sword-shield", "machine"), ("c", "scarlet-violet", "machine")]
    assert sync.kept_version_groups(ls, VG_INFO) == {"scarlet-violet"}
    old_only = [("a", "sun-moon", "machine"), ("b", "sword-shield", "machine")]
    assert sync.kept_version_groups(old_only, VG_INFO) == {"sword-shield"}


def test_write_snapshot_end_to_end(tmp_path):
    moves = [learn("thunderbolt", "scarlet-violet", "sun-moon"), learn("hex", "sun-moon"),
             learn("shadow-rush", "scarlet-violet")]
    data = {
        "vg_info": VG_INFO,
        "type_rows": [("electric", "water", 2.0)],
        "species": [sync.parse_species(SPECIES)],
        "pokemon": [sync.parse_pokemon(pokemon_json(moves=moves))],
        "moves": [
            {"id": 85, "name": "thunderbolt", "type": "electric", "power": 90, "accuracy": 100,
             "priority": 0, "damage_class": "special", "pp": 15},
            {"id": 506, "name": "hex", "type": "ghost", "power": 65, "accuracy": 100,
             "priority": 0, "damage_class": "special", "pp": 10},
        ],  # shadow-rush was dropped by parse_move, so its learnset row must be dropped too
    }
    conn = db.connect(tmp_path / "s.sqlite", readonly=False)
    counts = sync.write_snapshot(data, conn)
    assert counts["learnset_rows"] == 1  # only thunderbolt in scarlet-violet (sun-moon is not kept)
    row = conn.execute("SELECT * FROM species WHERE name='rotom'").fetchone()
    assert row["genus"] == "Plasma Pokémon"
    assert conn.execute("SELECT bst FROM pokemon WHERE name='rotom'").fetchone()["bst"] == 440
    assert conn.execute("SELECT flags_unknown FROM pokemon_flags WHERE name='rotom'").fetchone()[0] == 0


# ---------------------------------------------------------------- record checks (stats, types)

import pytest  # noqa: E402


def test_missing_stat_is_rejected():
    d = pokemon_json()
    d["stats"] = d["stats"][:-1]  # drop speed: BST would silently drop by 91
    with pytest.raises(sync.RecordError, match="missing stat"):
        sync.parse_pokemon(d)


def test_extra_stat_is_rejected():
    d = pokemon_json()
    d["stats"].append({"base_stat": 100, "stat": named("accuracy")})
    with pytest.raises(sync.RecordError, match="unexpected stat"):
        sync.parse_pokemon(d)


@pytest.mark.parametrize("value", [0, 256, None])
def test_stat_out_of_range_is_rejected(value):
    d = pokemon_json()
    d["stats"][0]["base_stat"] = value
    with pytest.raises(sync.RecordError, match="outside"):
        sync.parse_pokemon(d)


def test_non_battle_type_is_rejected():
    with pytest.raises(sync.RecordError, match="non-battle type"):
        sync.parse_pokemon(pokemon_json(types=("stellar",)))


def test_duplicate_type_is_rejected():
    with pytest.raises(sync.RecordError, match="duplicate type"):
        sync.parse_pokemon(pokemon_json(types=("fire", "fire")))


def type_detail(name, pokemon=(), relations=False):
    rel = {k: [] for k in ("double_damage_to", "half_damage_to", "no_damage_to",
                           "double_damage_from", "half_damage_from", "no_damage_from")}
    if relations:
        rel["double_damage_to"] = [named("fire")]
    return {"name": name, "pokemon": list(pokemon), "damage_relations": rel}


def test_type_catalog_accepts_18_plus_empty_extras():
    listing = sync.BATTLE_TYPES + ["stellar", "unknown", "shadow"]
    details = {t: type_detail(t, relations=t in sync.BATTLE_TYPES) for t in listing}
    sync.check_type_catalog(listing, details)


def test_type_catalog_rejects_a_real_new_type():
    listing = sync.BATTLE_TYPES + ["cosmic"]
    details = {t: type_detail(t) for t in listing}
    details["cosmic"] = type_detail("cosmic", pokemon=[{"pokemon": named("x")}])
    with pytest.raises(sync.SyncAborted, match="cosmic"):
        sync.check_type_catalog(listing, details)


def test_type_catalog_rejects_missing_battle_type():
    listing = [t for t in sync.BATTLE_TYPES if t != "fairy"]
    with pytest.raises(sync.SyncAborted, match="fairy"):
        sync.check_type_catalog(listing, {t: type_detail(t) for t in listing})


def test_rejections_within_limit_pass():
    sync.check_rejections([{"name": "new-mon", "reason": "x"}], previous_names={"garchomp"}, max_rejected=5)


def test_too_many_rejections_abort():
    rejected = [{"name": f"m{i}", "reason": "x"} for i in range(6)]
    with pytest.raises(sync.SyncAborted, match="6 records rejected"):
        sync.check_rejections(rejected, previous_names=set(), max_rejected=5)


def test_previously_valid_pokemon_rejected_aborts():
    with pytest.raises(sync.SyncAborted, match="previously valid"):
        sync.check_rejections([{"name": "garchomp", "reason": "x"}], {"garchomp"}, max_rejected=5)


def test_aborted_sync_keeps_previous_snapshot(tmp_path, monkeypatch):
    out = tmp_path / "snapshot.sqlite"
    conn = db.connect(out, readonly=False)
    db.create_schema(conn)
    conn.close()
    before = out.read_bytes()

    async def fake_collect(only):
        return {"rejected": [{"name": f"m{i}", "reason": "x"} for i in range(6)]}

    monkeypatch.setattr(sync, "collect", fake_collect)
    assert sync.main(["--out", str(out)]) == 2
    assert out.read_bytes() == before


# ---------------------------------------------------------------- previous snapshot robustness

@pytest.mark.parametrize("content", [b"", b"this is not a sqlite database at all" * 10])
def test_previous_pokemon_tolerates_empty_or_corrupt_file(tmp_path, content):
    path = tmp_path / "snapshot.sqlite"
    path.write_bytes(content)
    assert sync.previous_pokemon(path) == set()


def test_previous_pokemon_tolerates_db_without_tables(tmp_path):
    path = tmp_path / "snapshot.sqlite"
    db.connect(path, readonly=False).execute("CREATE TABLE other (x)").connection.close()
    assert sync.previous_pokemon(path) == set()


def test_previous_pokemon_reads_valid_snapshot(tmp_path):
    path = tmp_path / "snapshot.sqlite"
    conn = db.connect(path, readonly=False)
    db.create_schema(conn)
    conn.execute("INSERT INTO species(name) VALUES ('garchomp')")
    conn.execute("INSERT INTO pokemon VALUES (445,'garchomp','garchomp',1,108,130,95,80,85,102,600,'dragon','ground')")
    conn.commit()
    conn.close()
    assert sync.previous_pokemon(path) == {"garchomp"}


def test_sync_succeeds_over_a_zero_byte_snapshot(tmp_path, monkeypatch):
    """The crash seen in the manual project: a 0-byte snapshot.sqlite left by another tool."""
    out = tmp_path / "snapshot.sqlite"
    out.write_bytes(b"")

    async def fake_collect(only):
        return {"vg_info": {}, "type_rows": [], "species": [], "pokemon": [], "moves": [],
                "rejected": [], "classifications": [], "data_issues": []}

    monkeypatch.setattr(sync, "collect", fake_collect)
    assert sync.main(["--out", str(out)]) == 0
    assert out.stat().st_size > 0
    assert (tmp_path / "manifest.json").exists()
