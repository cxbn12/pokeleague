"""What the API holds in memory: one Dex, the season files, the opponent pools.

Season files are re-read when they change on disk (mtime), so the live rule change is: edit or
add seasons/<id>.yaml, then call the API again. No restart, and a broken file is reported as an
error for that season only. Season ids are file stems: s1, s2-cap0, ...

Settings (environment):
    POKELEAGUE_DB            snapshot path (default data/snapshot.sqlite)
    POKELEAGUE_SEASON        current season id (default s1)
    POKELEAGUE_SEASONS_DIR   season files (default seasons/)
    POKELEAGUE_OPPONENTS_DIR opponent pools (default opponents/)
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path

from app import db
from app.recommender.search import Opponent, load_opponents
from app.rules.config import ConfigError, Season, load_season
from app.rules.dex import Dex
from app.search.catalog import Catalog

POOLS = ("sample", "optimization", "holdout")


@dataclass(frozen=True)
class OpponentEntry:
    id: str          # "<pool>/<name>"
    pool: str
    opponent: Opponent


class Seasons:
    """seasons/*.yaml, loaded lazily and reloaded when the file changes."""

    def __init__(self, directory: Path, dex: Dex):
        self.dir, self.dex = directory, dex
        self._cache: dict[str, tuple[float, Season]] = {}
        self._lock = threading.Lock()

    def ids(self) -> list[str]:
        return sorted(p.stem for p in self.dir.glob("*.yaml"))

    def get(self, season_id: str) -> Season:
        """KeyError if there is no such file; ConfigError if the file is invalid."""
        path = self.dir / f"{season_id.lower()}.yaml"
        if not path.is_file():
            raise KeyError(season_id)
        mtime = path.stat().st_mtime
        with self._lock:
            hit = self._cache.get(path.stem)
            if hit and hit[0] == mtime:
                return hit[1]
            season = load_season(path, self.dex.conn)
            self._cache[path.stem] = (mtime, season)
            return season

    def describe(self, season_id: str) -> dict:
        try:
            s = self.get(season_id)
        except ConfigError as e:
            return {"id": season_id, "error": str(e)}
        return {"id": season_id, "season": s.season, "rules_hash": s.rules_hash, "rules": s.model_dump(mode="json")}


class AppState:
    def __init__(self, snapshot: str | Path | None = None, seasons_dir: Path | None = None,
                 opponents_dir: Path | None = None, current_season: str | None = None):
        self.dex = Dex(db.connect(snapshot))
        self.catalog = Catalog(self.dex)
        self.db_path = Path(snapshot) if snapshot else db.db_path()
        self.seasons = Seasons(Path(seasons_dir or os.environ.get("POKELEAGUE_SEASONS_DIR",
                                                                   db.REPO_ROOT / "seasons")), self.dex)
        self.current_season = (current_season or os.environ.get("POKELEAGUE_SEASON", "s1")).lower()
        self.snapshot_version = db.get_meta(self.dex.conn, "snapshot_version") or "unknown"
        root = Path(opponents_dir or os.environ.get("POKELEAGUE_OPPONENTS_DIR", db.REPO_ROOT / "opponents"))
        self.opponents: dict[str, OpponentEntry] = {}
        for pool in POOLS:
            path = root / (f"{pool}.json" if pool == "sample" else pool)
            if path.exists():
                for o in load_opponents([path]):
                    self.opponents[f"{pool}/{o.name}"] = OpponentEntry(f"{pool}/{o.name}", pool, o)

    def pool(self, name: str) -> list[Opponent]:
        return [e.opponent for e in self.opponents.values() if e.pool == name]
