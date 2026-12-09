"""Build the SQLite snapshot from PokeAPI.

    python -m scripts.sync_pokeapi                          # full catalog -> data/snapshot.sqlite
    python -m scripts.sync_pokeapi --only garchomp,nihilego --out data/slice.sqlite

Being kind to PokeAPI (as the brief asks):
- every response is cached on disk under .cache/pokeapi/, so a re-run makes no network calls;
- each move / type / version group is fetched once, however many Pokémon reference it;
- at most 8 requests are in flight, with retries and backoff on 429 / 5xx.

The snapshot is written to a temp file and renamed into place only after it is complete, so a
failed sync never replaces the last good snapshot.

Learnsets: rows are kept for every Generation IX version group (so the season config can switch
between them without a re-sync) plus each Pokémon's most recent version group (for the
`fallback` learnset policy).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from app import db

API = "https://pokeapi.co/api/v2"
CACHE_DIR = db.REPO_ROOT / ".cache" / "pokeapi"
USER_AGENT = "pokeleague-snapshot-sync/0.1 (take-home project; caches all responses)"
CONCURRENCY = 8

# The 18 battle types. PokeAPI also lists "unknown", "shadow" and "stellar", which are not.
BATTLE_TYPES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting", "poison", "ground",
    "flying", "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy",
]
STAT_KEYS = {
    "hp": "hp", "attack": "atk", "defense": "def",
    "special-attack": "spa", "special-defense": "spd", "speed": "spe",
}
KEEP_GENERATION = "generation-ix"
MAX_BASE_STAT = 255
MAX_REJECTED = 5
CLASSIFICATIONS_FILE = db.REPO_ROOT / "data" / "classifications.yaml"
ULTRA_BEAST_ABILITIES = {"beast-boost"}
PARADOX_ABILITIES = {"protosynthesis", "quark-drive"}
PARADOX_GENUS = "Paradox Pokémon"
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_RETRIES = 4


# ---------------------------------------------------------------- parsing (pure, unit-tested)

def english(entries: list[dict], field: str) -> str | None:
    for e in entries:
        if e["language"]["name"] == "en":
            return e[field]
    return None


def parse_species(d: dict) -> dict:
    default = next((v["pokemon"]["name"] for v in d["varieties"] if v["is_default"]), None)
    return {
        "name": d["name"],
        "is_legendary": int(bool(d["is_legendary"])),
        "is_mythical": int(bool(d["is_mythical"])),
        "genus": english(d.get("genera", []), "genus"),
        "default_variety": default,
        "varieties": [v["pokemon"]["name"] for v in d["varieties"]],
    }


class RecordError(ValueError):
    """A PokeAPI record that would corrupt BST or break battles. The record is set aside."""


class SyncAborted(RuntimeError):
    """The refresh is unsafe; the previous snapshot is left in place."""


def check_stats(name: str, raw_stats: list[dict]) -> dict[str, int]:
    """Exactly the six base stats, each 1..255. A missing stat would silently lower BST."""
    seen = [s["stat"]["name"] for s in raw_stats]
    extra = [s for s in seen if s not in STAT_KEYS]
    missing = [s for s in STAT_KEYS if s not in seen]
    if extra:
        raise RecordError(f"{name}: unexpected stat(s) {extra}")
    if missing:
        raise RecordError(f"{name}: missing stat(s) {missing}")
    if len(seen) != len(set(seen)):
        raise RecordError(f"{name}: duplicate stats {seen}")
    stats = {}
    for s in raw_stats:
        value = s["base_stat"]
        if not isinstance(value, int) or not 1 <= value <= MAX_BASE_STAT:
            raise RecordError(f"{name}: stat {s['stat']['name']}={value!r} outside 1..{MAX_BASE_STAT}")
        stats[STAT_KEYS[s["stat"]["name"]]] = value
    return stats


def check_types(name: str, raw_types: list[dict]) -> list[str]:
    """One or two distinct battle types."""
    types = [t["type"]["name"] for t in sorted(raw_types, key=lambda t: t["slot"])]
    if not 1 <= len(types) <= 2:
        raise RecordError(f"{name}: expected 1 or 2 types, got {types}")
    bad = [t for t in types if t not in BATTLE_TYPES]
    if bad:
        raise RecordError(f"{name}: non-battle type(s) {bad}")
    if len(types) == 2 and types[0] == types[1]:
        raise RecordError(f"{name}: duplicate type {types[0]}")
    return types


def check_type_catalog(listing: list[str], type_details: dict[str, dict]) -> None:
    """Our 18 battle types must be exactly PokeAPI's types that have Pokémon or damage relations.

    Stellar, Shadow and Unknown currently have neither. If PokeAPI ever adds a real new type,
    the sync stops rather than silently ignoring it.
    """
    missing = [t for t in BATTLE_TYPES if t not in listing]
    if missing:
        raise SyncAborted(f"battle type(s) missing from PokeAPI: {missing}")
    for t in listing:
        if t in BATTLE_TYPES:
            continue
        d = type_details[t]
        has_relations = any(d["damage_relations"][k] for k in d["damage_relations"])
        if d["pokemon"] or has_relations:
            raise SyncAborted(f"PokeAPI type '{t}' has Pokémon or matchups but is not a battle type here")


def check_rejections(rejected: list[dict], previous_names: set[str], max_rejected: int) -> None:
    """Abort when too much is rejected, or when a Pokémon valid in the last snapshot now fails."""
    regressed = [r["name"] for r in rejected if r["name"] in previous_names]
    if regressed:
        raise SyncAborted(f"previously valid Pokémon now rejected: {regressed}")
    if len(rejected) > max_rejected:
        raise SyncAborted(f"{len(rejected)} records rejected (limit {max_rejected}): {rejected[:10]}")


def parse_pokemon(d: dict) -> dict:
    stats = check_stats(d["name"], d["stats"])
    types = check_types(d["name"], d["types"])
    learnset = [
        (m["move"]["name"], vg["version_group"]["name"], vg["move_learn_method"]["name"])
        for m in d["moves"]
        for vg in m["version_group_details"]
    ]
    return {
        "id": d["id"],
        "name": d["name"],
        "species": d["species"]["name"],
        "is_default": int(bool(d["is_default"])),
        **stats,
        "bst": sum(stats.values()),
        "type1": types[0],
        "type2": types[1] if len(types) > 1 else None,
        "abilities": [(a["ability"]["name"], int(a["is_hidden"]), a["slot"]) for a in d["abilities"]],
        "learnset": learnset,
    }


def parse_move(d: dict) -> dict | None:
    """None for moves that cannot appear in a battle we simulate (no damage class, shadow type)."""
    if d.get("damage_class") is None or d["type"]["name"] not in BATTLE_TYPES:
        return None
    return {
        "id": d["id"],
        "name": d["name"],
        "type": d["type"]["name"],
        "power": d["power"],
        "accuracy": d["accuracy"],
        "priority": d["priority"],
        "damage_class": d["damage_class"]["name"],
        "pp": d["pp"],
    }


def parse_type_relations(d: dict) -> list[tuple[str, str, float]]:
    """Rows (attacking, defending, multiplier) for one attacking type, defaulting to 1.0."""
    mult = {t: 1.0 for t in BATTLE_TYPES}
    rel = d["damage_relations"]
    for key, value in (("double_damage_to", 2.0), ("half_damage_to", 0.5), ("no_damage_to", 0.0)):
        for t in rel[key]:
            if t["name"] in mult:
                mult[t["name"]] = value
    return [(d["name"], defending, m) for defending, m in mult.items()]


def kept_version_groups(learnset: list[tuple[str, str, str]], vg_info: dict[str, dict]) -> set[str]:
    """All Generation IX groups the Pokémon appears in, plus its single most recent group."""
    groups = {vg for _, vg, _ in learnset if vg in vg_info}
    keep = {vg for vg in groups if vg_info[vg]["generation"] == KEEP_GENERATION}
    if groups:
        keep.add(max(groups, key=lambda vg: vg_info[vg]["ord"]))
    return keep


# ---------------------------------------------------------------- banned categories PokeAPI has no flag for

def derive_classifications(species: list[dict], pokemon: list[dict]) -> list[tuple[str, str, str]]:
    """(species, category, source) rows derived from PokeAPI abilities and genus.

    Uses the species' default variety: that is the form a Season entrant must use.
    """
    by_name = {p["name"]: p for p in pokemon}
    rows = []
    for s in species:
        default = by_name.get(s["default_variety"])
        abilities = {a for a, _, _ in default["abilities"]} if default else set()
        ub = sorted(abilities & ULTRA_BEAST_ABILITIES)
        if ub:
            rows.append((s["name"], "ultra_beast", "+".join(f"ability:{a}" for a in ub)))
        evidence = [f"ability:{a}" for a in sorted(abilities & PARADOX_ABILITIES)]
        if s["genus"] == PARADOX_GENUS:
            evidence.append(f"genus:{PARADOX_GENUS}")
        if evidence:
            rows.append((s["name"], "paradox", "+".join(evidence)))
    return rows


def load_cross_check(path: Path = CLASSIFICATIONS_FILE) -> dict[str, set[str]]:
    raw = yaml.safe_load(path.read_text())
    return {category: set(names) for category, names in raw.items()}


def cross_check(derived: list[tuple[str, str, str]], listed: dict[str, set[str]],
                present: set[str]) -> list[dict]:
    """Disagreements between derived and listed categories, for species in this snapshot."""
    derived_set = {(s, c) for s, c, _ in derived}
    issues = []
    for category, names in listed.items():
        for s in sorted(names & present):
            if (s, category) not in derived_set:
                issues.append({"species": s, "issue": f"listed as {category} but not derived from PokeAPI"})
    for s, c in sorted(derived_set):
        if s not in listed.get(c, set()):
            issues.append({"species": s, "issue": f"derived as {c} from PokeAPI but not in cross-check list"})
    return issues


# ---------------------------------------------------------------- fetching with a disk cache

class Fetcher:
    def __init__(self, client: httpx.AsyncClient, cache_dir: Path = CACHE_DIR):
        self.client = client
        self.cache_dir = cache_dir
        self.sem = asyncio.Semaphore(CONCURRENCY)
        self.network_calls = 0

    def _cache_path(self, path: str) -> Path:
        safe = path.strip("/").replace("?", "_").replace("&", "_").replace("=", "-")
        return self.cache_dir / f"{safe}.json"

    async def get(self, path: str) -> dict:
        cached = self._cache_path(path)
        if cached.exists():
            return json.loads(cached.read_text())
        url = f"{API}/{path.strip('/')}/"
        async with self.sem:
            attempt = 0
            while True:
                resp = await self.client.get(url)
                self.network_calls += 1
                if resp.status_code not in RETRY_STATUS or attempt == MAX_RETRIES:
                    break
                await asyncio.sleep(2 ** attempt)
                attempt += 1
            resp.raise_for_status()
        data = resp.json()
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(data))
        return data

    async def get_many(self, paths: list[str]) -> list[dict]:
        return await asyncio.gather(*(self.get(p) for p in paths))


# ---------------------------------------------------------------- sync

async def collect(only: list[str] | None) -> dict[str, Any]:
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=30) as client:
        f = Fetcher(client)

        vg_list = await f.get("version-group?limit=1000")
        vg_raw = await f.get_many([f"version-group/{r['name']}" for r in vg_list["results"]])
        vg_info = {d["name"]: {"ord": d["order"], "generation": d["generation"]["name"]} for d in vg_raw}

        type_listing = [r["name"] for r in (await f.get("type?limit=100"))["results"]]
        type_details = dict(zip(type_listing, await f.get_many([f"type/{t}" for t in type_listing])))
        check_type_catalog(type_listing, type_details)
        type_raw = [type_details[t] for t in BATTLE_TYPES]

        if only:
            species_names = only
        else:
            listing = await f.get("pokemon-species?limit=10000")
            species_names = [r["name"] for r in listing["results"]]
        species = [parse_species(d) for d in await f.get_many([f"pokemon-species/{n}" for n in species_names])]

        variety_names = [v for s in species for v in s["varieties"]]
        pokemon, rejected = [], []
        for d in await f.get_many([f"pokemon/{n}" for n in variety_names]):
            try:
                pokemon.append(parse_pokemon(d))
            except RecordError as e:
                rejected.append({"name": d["name"], "reason": str(e)})
                print(f"rejected: {e}", file=sys.stderr)

        move_names = sorted({m for p in pokemon for m, _, _ in p["learnset"]})
        moves = [parse_move(d) for d in await f.get_many([f"move/{n}" for n in move_names])]

        classifications = derive_classifications(species, pokemon)
        issues = cross_check(classifications, load_cross_check(), {s["name"] for s in species})
        for i in issues:
            print(f"classification issue: {i['species']}: {i['issue']}", file=sys.stderr)

        print(f"network calls: {f.network_calls}", file=sys.stderr)
        return {
            "classifications": classifications,
            "data_issues": issues,
            "vg_info": vg_info,
            "type_rows": [row for d in type_raw for row in parse_type_relations(d)],
            "species": species,
            "pokemon": pokemon,
            "rejected": rejected,
            "moves": [m for m in moves if m is not None],
        }


def write_snapshot(data: dict[str, Any], conn: sqlite3.Connection) -> dict[str, int]:
    db.create_schema(conn)
    vg_info = data["vg_info"]
    conn.executemany(
        "INSERT INTO version_group(name, ord, generation) VALUES (?,?,?)",
        [(n, v["ord"], v["generation"]) for n, v in vg_info.items()],
    )
    conn.executemany("INSERT INTO type_chart VALUES (?,?,?)", data["type_rows"])
    conn.executemany(
        "INSERT INTO species(name, is_legendary, is_mythical, genus, default_variety) VALUES (?,?,?,?,?)",
        [(s["name"], s["is_legendary"], s["is_mythical"], s["genus"], s["default_variety"]) for s in data["species"]],
    )
    conn.executemany(
        "INSERT INTO move VALUES (:id,:name,:type,:power,:accuracy,:priority,:damage_class,:pp)",
        data["moves"],
    )
    conn.executemany("INSERT INTO classification VALUES (?,?,?)", data.get("classifications", []))
    conn.executemany(
        "INSERT INTO data_issue VALUES (:species, :issue)", data.get("data_issues", [])
    )
    move_id = {m["name"]: m["id"] for m in data["moves"]}

    learnset_rows = 0
    for p in data["pokemon"]:
        conn.execute(
            "INSERT INTO pokemon VALUES (:id,:name,:species,:is_default,:hp,:atk,:def,:spa,:spd,:spe,:bst,:type1,:type2)",
            p,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO pokemon_ability VALUES (?,?,?,?)",
            [(p["id"], a, hidden, slot) for a, hidden, slot in p["abilities"]],
        )
        keep = kept_version_groups(p["learnset"], vg_info)
        rows = {
            (p["id"], move_id[m], vg, method)
            for m, vg, method in p["learnset"]
            if vg in keep and m in move_id
        }
        conn.executemany("INSERT INTO learnset VALUES (?,?,?,?)", sorted(rows))
        learnset_rows += len(rows)
    conn.commit()
    return {
        "species": len(data["species"]),
        "pokemon": len(data["pokemon"]),
        "moves": len(data["moves"]),
        "learnset_rows": learnset_rows,
        "type_chart_rows": len(data["type_rows"]),
        "version_groups": len(vg_info),
        "classifications": len(data.get("classifications", [])),
        "data_issues": len(data.get("data_issues", [])),
    }


def previous_pokemon(path: Path) -> set[str]:
    """Names in the snapshot being replaced.

    An absent, empty (0-byte) or unreadable file counts as "no previous snapshot": it holds
    nothing worth protecting, and the sync replaces it atomically at the end. Tools such as
    SQLite viewers create 0-byte files just by opening a missing path.
    """
    if not path.exists() or path.stat().st_size == 0:
        return set()
    try:
        conn = db.connect(path)
        try:
            return {r["name"] for r in conn.execute("SELECT name FROM pokemon")}
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:  # "no such table", "file is not a database", ...
        print(f"warning: previous snapshot unreadable ({e}); treating as first sync", file=sys.stderr)
        return set()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="comma-separated species names (slice mode)")
    ap.add_argument("--out", type=Path, default=db.DEFAULT_DB_PATH)
    args = ap.parse_args(argv)
    only = [s.strip() for s in args.only.split(",")] if args.only else None

    started = time.monotonic()
    out: Path = args.out
    try:
        data = asyncio.run(collect(only))
        check_rejections(data["rejected"], previous_pokemon(out), MAX_REJECTED)
    except SyncAborted as e:
        print(f"sync aborted, previous snapshot kept: {e}", file=sys.stderr)
        return 2

    tmp = out.with_suffix(".sqlite.tmp")
    tmp.unlink(missing_ok=True)
    conn = db.connect(tmp, readonly=False)
    created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    version = created_at.replace(":", "").replace("-", "").replace("+0000", "Z")
    counts = write_snapshot(data, conn)
    db.set_meta(conn, "snapshot_version", version)
    db.set_meta(conn, "created_at", created_at)
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    os.replace(tmp, out)  # atomic: the previous snapshot stays until this succeeds

    manifest = {
        "snapshot_version": version,
        "created_at": created_at,
        "source": API,
        "mode": "slice" if only else "full",
        "only": only,
        "schema_version": db.SCHEMA_VERSION,
        "counts": counts,
        "rejected": data["rejected"],
        "data_issues": data["data_issues"],
        "sha256": sha256(out),
    }
    manifest_path = out.with_name("manifest.json" if out.name == "snapshot.sqlite" else f"{out.stem}.manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(counts), f"in {time.monotonic() - started:.1f}s -> {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
