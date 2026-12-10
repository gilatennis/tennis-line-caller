from dataclasses import dataclass
from pathlib import Path

from linecaller.paths import REPO_ROOT


@dataclass(frozen=True)
class Paths:
    root: Path
    recordings: Path
    calibration: Path
    rig_file: Path
    db: Path
    web_dist: Path

    @classmethod
    def default(cls, db: Path | None = None) -> "Paths":
        root = REPO_ROOT
        return cls(
            root=root,
            recordings=root / "recordings",
            calibration=root / "calibration",
            rig_file=root / "cameras.json",
            db=Path(db) if db is not None else root / "app" / "server" / "app.db",
            web_dist=root / "app" / "web" / "dist",
        )
