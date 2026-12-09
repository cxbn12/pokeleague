"""Build tiny snapshots for rules tests: Pokémon with exact BSTs, flags, abilities and learnsets."""

from __future__ import annotations

from pathlib import Path

from app import db
from app.rules.dex import Dex

MOVES = [
    # id, name, type, power, accuracy, priority, damage_class, pp
    (89, "earthquake", "ground", 100, 100, 0, "physical", 10),
    (200, "outrage", "dragon", 120, 100, 0, "physical", 10),
    (424, "fire-fang", "fire", 65, 95, 0, "physical", 15),
    (444, "stone-edge", "rock", 100, 80, 0, "physical", 5),
    (85, "thunderbolt", "electric", 90, 100, 0, "special", 15),
    (33, "tackle", "normal", 40, 100, 0, "physical", 35),
    (14, "swords-dance", "normal", None, None, 0, "status", 20),
    (182, "protect", "normal", None, None, 4, "status", 10),
]
DEFAULT_MOVES = ["earthquake", "outrage", "fire-fang", "stone-edge", "thunderbolt", "tackle",
                 "swords-dance", "protect"]
TYPES = ["normal", "fire", "water", "electric", "grass", "ice", "fighting", "poison", "ground",
         "flying", "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy"]


def mon(name, bst, types=("normal",), *, species=None, is_default=True, legendary=False,
        mythical=False, category=None, abilities=("run-away",), moves=None, vg="scarlet-violet",
        unknown=False):
    return dict(name=name, bst=bst, types=types, species=species or name, is_default=is_default,
                legendary=legendary, mythical=mythical, category=category, abilities=abilities,
                moves=DEFAULT_MOVES if moves is None else moves, vg=vg, unknown=unknown)


def build(tmp_path: Path, mons: list[dict]) -> Dex:
    conn = db.connect(tmp_path / "rules.sqlite", readonly=False)
    db.create_schema(conn)
    conn.executemany("INSERT INTO version_group VALUES (?,?,?)", [
        ("sword-shield", 20, "generation-viii"), ("scarlet-violet", 27, "generation-ix")])
    conn.executemany("INSERT INTO type_chart VALUES (?,?,1.0)", [(a, d) for a in TYPES for d in TYPES])
    conn.executemany("INSERT INTO move VALUES (?,?,?,?,?,?,?,?)", MOVES)
    move_id = {m[1]: m[0] for m in MOVES}
    seen_species = set()
    for i, m in enumerate(mons, start=1):
        if m["species"] not in seen_species:
            seen_species.add(m["species"])
            leg = None if m["unknown"] else int(m["legendary"])
            conn.execute("INSERT INTO species(name, is_legendary, is_mythical, default_variety) VALUES (?,?,?,?)",
                         (m["species"], leg, int(m["mythical"]), m["species"]))
        hp = m["bst"] - 250  # five other stats at 50 each; only the total matters to the rules
        t2 = m["types"][1] if len(m["types"]) > 1 else None
        conn.execute("INSERT INTO pokemon VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (i, m["name"], m["species"], int(m["is_default"]), hp, 50, 50, 50, 50, 50,
                      m["bst"], m["types"][0], t2))
        conn.executemany("INSERT INTO pokemon_ability VALUES (?,?,0,?)",
                         [(i, a, n + 1) for n, a in enumerate(m["abilities"])])
        conn.executemany("INSERT INTO learnset VALUES (?,?,?, 'machine')",
                         [(i, move_id[mv], m["vg"]) for mv in m["moves"]])
        if m["category"]:
            conn.execute("INSERT OR IGNORE INTO classification VALUES (?,?, 'test')", (m["species"], m["category"]))
    conn.commit()
    return Dex(conn)


def entry(slot, name, ability="run-away", moves=("earthquake", "tackle")):
    return {"slot": slot, "pokemon": name, "ability": ability, "moves": list(moves)}
