"""Open the snapshot and a season file together (shared by scripts and, later, the API)."""

from __future__ import annotations

from pathlib import Path

from app import db
from app.rules.config import Season, load_season
from app.rules.dex import Dex

SEASONS_DIR = db.REPO_ROOT / "seasons"


def season_path_for(season_id: str) -> Path:
    """seasons/<id lowercased>.yaml, e.g. S1 -> seasons/s1.yaml."""
    return SEASONS_DIR / f"{season_id.lower()}.yaml"


def open_rules(season_path: str | Path, snapshot: str | Path | None = None) -> tuple[Dex, Season]:
    dex = Dex(db.connect(snapshot))
    season = load_season(season_path, dex.conn)  # also rejects names the snapshot does not know
    return dex, season
