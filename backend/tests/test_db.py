import sqlite3

import pytest

from app import db


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.sqlite", readonly=False)
    db.create_schema(c)
    yield c
    c.close()


def add_pokemon(conn, pid, name, species, bst=500, is_default=1):
    conn.execute(
        "INSERT INTO pokemon VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, name, species, is_default, 80, 80, 80, 80, 80, bst - 400, bst, "normal", None),
    )


def flags(conn, name):
    return conn.execute("SELECT * FROM pokemon_flags WHERE name = ?", (name,)).fetchone()


def test_schema_creates_tables_and_version(conn):
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    assert {"species", "pokemon", "pokemon_ability", "move", "learnset", "type_chart",
            "classification", "meta", "pokemon_flags", "version_group"} <= tables
    assert db.get_meta(conn, "schema_version") == str(db.SCHEMA_VERSION)


def test_create_schema_is_idempotent(conn):
    db.create_schema(conn)
    db.create_schema(conn)


def test_flags_from_species_and_classification(conn):
    conn.execute("INSERT INTO species VALUES ('garchomp', 0, 0, NULL, 'garchomp')")
    conn.execute("INSERT INTO species VALUES ('mewtwo', 1, 0, NULL, 'mewtwo')")
    conn.execute("INSERT INTO species VALUES ('great-tusk', 0, 0, NULL, 'great-tusk')")
    conn.execute("INSERT INTO classification VALUES ('great-tusk', 'paradox', 'test')")
    add_pokemon(conn, 1, "garchomp", "garchomp", 600)
    add_pokemon(conn, 2, "mewtwo", "mewtwo", 680)
    add_pokemon(conn, 3, "great-tusk", "great-tusk", 570)

    g, m, t = flags(conn, "garchomp"), flags(conn, "mewtwo"), flags(conn, "great-tusk")
    assert (g["is_legendary"], g["is_paradox"], g["flags_unknown"]) == (0, 0, 0)
    assert m["is_legendary"] == 1
    assert t["is_paradox"] == 1 and t["is_ultra_beast"] == 0


def test_missing_species_data_is_unknown_not_eligible(conn):
    # Species row with NULL flags, and a variety whose species row is absent entirely.
    conn.execute("INSERT INTO species VALUES ('mystery', NULL, NULL, NULL, 'mystery')")
    add_pokemon(conn, 1, "mystery", "mystery")
    conn.commit()  # PRAGMA foreign_keys is a no-op inside an open transaction
    conn.execute("PRAGMA foreign_keys = OFF")
    add_pokemon(conn, 2, "orphan", "no-such-species")
    assert flags(conn, "mystery")["flags_unknown"] == 1
    assert flags(conn, "orphan")["flags_unknown"] == 1


def test_move_damage_class_is_constrained(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO move VALUES (1, 'bad', 'normal', 40, 100, 0, 'magic', 35)")


def test_readonly_connection_rejects_writes(tmp_path):
    path = tmp_path / "ro.sqlite"
    rw = db.connect(path, readonly=False)
    db.create_schema(rw)
    rw.close()
    ro = db.connect(path)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO meta VALUES ('x', 'y')")


def test_readonly_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        db.connect(tmp_path / "missing.sqlite")
