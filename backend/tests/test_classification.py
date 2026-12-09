"""Paradox / Ultra Beast derived from PokeAPI data, cross-checked against data/classifications.yaml."""

from app import db
from scripts import sync_pokeapi as sync


def species(name, genus="Some Pokémon"):
    return {"name": name, "is_legendary": 0, "is_mythical": 0, "genus": genus,
            "default_variety": name, "varieties": [name]}


def mon(pid, name, *abilities, bst=570):
    return {"id": pid, "name": name, "species": name, "is_default": 1,
            "hp": 100, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": bst - 500, "bst": bst,
            "type1": "normal", "type2": None,
            "abilities": [(a, 0, i + 1) for i, a in enumerate(abilities)], "learnset": []}


SPECIES = [
    species("nihilego", "Parasite Pokémon"),
    species("great-tusk", "Paradox Pokémon"),
    species("iron-treads", "Paradox Pokémon"),
    species("garchomp", "Mach Pokémon"),
]
POKEMON = [
    mon(793, "nihilego", "beast-boost"),
    mon(984, "great-tusk", "protosynthesis"),
    mon(990, "iron-treads", "quark-drive"),
    mon(445, "garchomp", "rough-skin", "sand-veil", bst=600),
]


def derived():
    return {(s, c): src for s, c, src in sync.derive_classifications(SPECIES, POKEMON)}


def test_ultra_beast_from_beast_boost():
    assert derived()[("nihilego", "ultra_beast")] == "ability:beast-boost"


def test_paradox_from_ability_and_genus():
    d = derived()
    assert d[("great-tusk", "paradox")] == "ability:protosynthesis+genus:Paradox Pokémon"
    assert d[("iron-treads", "paradox")] == "ability:quark-drive+genus:Paradox Pokémon"


def test_ordinary_pokemon_is_neither():
    assert not [k for k in derived() if k[0] == "garchomp"]


def test_genus_alone_marks_paradox():
    # Koraidon / Miraidon: genus "Paradox Pokémon" but no Protosynthesis / Quark Drive.
    rows = sync.derive_classifications([species("koraidon", "Paradox Pokémon")],
                                       [mon(1007, "koraidon", "orichalcum-pulse")])
    assert rows == [("koraidon", "paradox", "genus:Paradox Pokémon")]


def test_cross_check_agrees_with_shipped_list():
    listed = sync.load_cross_check()
    rows = sync.derive_classifications(SPECIES, POKEMON)
    assert sync.cross_check(rows, listed, {s["name"] for s in SPECIES}) == []


def test_cross_check_ignores_listed_species_absent_from_snapshot():
    # A slice sync does not contain most listed species; that is not a disagreement.
    listed = {"ultra_beast": {"nihilego", "kartana"}}
    rows = [("nihilego", "ultra_beast", "ability:beast-boost")]
    assert sync.cross_check(rows, listed, {"nihilego"}) == []


def test_cross_check_reports_both_directions():
    listed = {"ultra_beast": {"nihilego"}, "paradox": set()}
    rows = [("great-tusk", "paradox", "genus:Paradox Pokémon")]  # nihilego missing, great-tusk unlisted
    issues = sync.cross_check(rows, listed, {"nihilego", "great-tusk"})
    assert {i["species"] for i in issues} == {"nihilego", "great-tusk"}


def test_disagreement_makes_species_unknown_in_snapshot(tmp_path):
    listed = {"ultra_beast": {"nihilego"}, "paradox": {"great-tusk", "iron-treads"}}
    # Pretend PokeAPI lost Nihilego's ability: derived set no longer contains it.
    pokemon = [mon(793, "nihilego", "levitate")] + POKEMON[1:]
    rows = sync.derive_classifications(SPECIES, pokemon)
    issues = sync.cross_check(rows, listed, {s["name"] for s in SPECIES})
    assert [i["species"] for i in issues] == ["nihilego"]

    data = {"vg_info": {}, "type_rows": [], "species": SPECIES, "pokemon": pokemon, "moves": [],
            "classifications": rows, "data_issues": issues}
    conn = db.connect(tmp_path / "s.sqlite", readonly=False)
    sync.write_snapshot(data, conn)
    flags = {r["name"]: r for r in conn.execute("SELECT * FROM pokemon_flags")}
    assert flags["nihilego"]["flags_unknown"] == 1      # never eligible
    assert flags["great-tusk"]["is_paradox"] == 1
    assert flags["garchomp"]["flags_unknown"] == 0
