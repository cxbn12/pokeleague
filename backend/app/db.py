"""SQLite snapshot: schema, connections and the category view.

The snapshot is built offline by scripts/sync_pokeapi.py and is read-only at runtime.
Season eligibility is NOT stored here: it depends on the season config and is computed by
app.rules. This module only exposes the raw facts (stats, flags, learnsets) plus a view that
resolves each Pokémon's banned-category flags, keeping missing data as NULL (= unknown) so
that it can never silently make a Pokémon eligible.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = REPO_ROOT / "data" / "snapshot.sqlite"

SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One row per species (pokemon-species endpoint).
-- is_legendary / is_mythical are NULL when the species record could not be fetched.
CREATE TABLE IF NOT EXISTS species (
    name            TEXT PRIMARY KEY,
    is_legendary    INTEGER,
    is_mythical     INTEGER,
    genus           TEXT,
    default_variety TEXT
);

-- Game version groups, ordered by release (used for the learnset policy).
CREATE TABLE IF NOT EXISTS version_group (
    name       TEXT PRIMARY KEY,
    ord        INTEGER NOT NULL,
    generation TEXT NOT NULL
);

-- One row per variety (pokemon endpoint): battle data.
CREATE TABLE IF NOT EXISTS pokemon (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    species    TEXT NOT NULL REFERENCES species(name),
    is_default INTEGER NOT NULL,
    hp         INTEGER NOT NULL,
    atk        INTEGER NOT NULL,
    def        INTEGER NOT NULL,
    spa        INTEGER NOT NULL,
    spd        INTEGER NOT NULL,
    spe        INTEGER NOT NULL,
    bst        INTEGER NOT NULL,
    type1      TEXT NOT NULL,
    type2      TEXT
);
CREATE INDEX IF NOT EXISTS idx_pokemon_species ON pokemon(species);
CREATE INDEX IF NOT EXISTS idx_pokemon_type1   ON pokemon(type1);
CREATE INDEX IF NOT EXISTS idx_pokemon_type2   ON pokemon(type2);

CREATE TABLE IF NOT EXISTS pokemon_ability (
    pokemon_id INTEGER NOT NULL REFERENCES pokemon(id),
    ability    TEXT NOT NULL,
    is_hidden  INTEGER NOT NULL,
    slot       INTEGER NOT NULL,
    PRIMARY KEY (pokemon_id, ability)
);

-- power / accuracy are NULL for status moves and always-hit moves respectively.
CREATE TABLE IF NOT EXISTS move (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    type         TEXT NOT NULL,
    power        INTEGER,
    accuracy     INTEGER,
    priority     INTEGER NOT NULL DEFAULT 0,
    damage_class TEXT NOT NULL CHECK (damage_class IN ('physical', 'special', 'status')),
    pp           INTEGER
);

-- Every version group is kept; the season config decides which ones count.
CREATE TABLE IF NOT EXISTS learnset (
    pokemon_id    INTEGER NOT NULL REFERENCES pokemon(id),
    move_id       INTEGER NOT NULL REFERENCES move(id),
    version_group TEXT NOT NULL,
    method        TEXT NOT NULL,
    PRIMARY KEY (pokemon_id, move_id, version_group, method)
);
CREATE INDEX IF NOT EXISTS idx_learnset_vg ON learnset(version_group, pokemon_id);

CREATE TABLE IF NOT EXISTS type_chart (
    attacking  TEXT NOT NULL,
    defending  TEXT NOT NULL,
    multiplier REAL NOT NULL,
    PRIMARY KEY (attacking, defending)
);

-- Categories PokeAPI has no boolean for, derived from its abilities / genus at sync time;
-- `source` records the evidence (e.g. 'ability:beast-boost').
CREATE TABLE IF NOT EXISTS classification (
    species  TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('paradox', 'ultra_beast')),
    source   TEXT NOT NULL,
    PRIMARY KEY (species, category)
);

-- Species whose data could not be trusted, e.g. PokeAPI-derived classification disagrees with
-- the cross-check list. Any row here makes the species 'unknown' (never eligible).
CREATE TABLE IF NOT EXISTS data_issue (
    species TEXT NOT NULL,
    issue   TEXT NOT NULL,
    PRIMARY KEY (species, issue)
);

-- Banned-category flags per variety. flags_unknown = missing species data or a data issue.
DROP VIEW IF EXISTS pokemon_flags;
CREATE VIEW pokemon_flags AS
SELECT
    p.id,
    p.name,
    p.species,
    p.is_default,
    p.bst,
    s.is_legendary,
    s.is_mythical,
    EXISTS (SELECT 1 FROM classification c
            WHERE c.species = p.species AND c.category = 'paradox')     AS is_paradox,
    EXISTS (SELECT 1 FROM classification c
            WHERE c.species = p.species AND c.category = 'ultra_beast') AS is_ultra_beast,
    (s.name IS NULL OR s.is_legendary IS NULL OR s.is_mythical IS NULL
     OR EXISTS (SELECT 1 FROM data_issue d WHERE d.species = p.species))  AS flags_unknown
FROM pokemon p
LEFT JOIN species s ON s.name = p.species;
"""


def db_path() -> Path:
    """Snapshot location; override with POKELEAGUE_DB."""
    return Path(os.environ.get("POKELEAGUE_DB", DEFAULT_DB_PATH))


def connect(path: str | Path | None = None, *, readonly: bool = True) -> sqlite3.Connection:
    """Open the snapshot. Runtime callers use readonly=True; the sync script uses False."""
    path = Path(path) if path is not None else db_path()
    if readonly:
        if not path.exists():
            raise FileNotFoundError(f"snapshot not found: {path}")
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))
