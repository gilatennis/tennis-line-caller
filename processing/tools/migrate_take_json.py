"""Move match.json and camera_moves.json into one take.json per take.

  python tools/migrate_take_json.py [--recordings PATH] [--dry-run]

Old files are renamed to <name>.migrated, never deleted. Takes listed in EXCLUDED
get "excluded": true and a note. Running it again changes nothing.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import match_settings as ms  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
EXCLUDED = {"2026-09-15/09-20-36": "room test, wrong camera names; not a tennis court"}


def _changes(take: Path, key: str) -> dict:
    """What the old files in a take would add to take.json."""
    changes = {}
    if (take / "match.json").exists():
        changes["mode"] = json.loads((take / "match.json").read_text())["mode"]
    if (take / "camera_moves.json").exists():
        changes["camera_moves"] = json.loads((take / "camera_moves.json").read_text())
    if key in EXCLUDED:
        changes["excluded"] = True
        changes["note"] = EXCLUDED[key]
    return changes


def migrate(recordings_root: Path, dry_run: bool = False) -> list:
    """Migrate every <date>/<time>/ take; returns the takes that changed."""
    root = Path(recordings_root)
    changed = []
    for take in sorted(p for p in root.glob("*/*") if p.is_dir()):
        key = f"{take.parent.name}/{take.name}"
        changes = _changes(take, key)
        existing = json.loads((take / ms.TAKE_FILE).read_text()) if (take / ms.TAKE_FILE).exists() else {}
        old = [take / n for n in ms.OLD_FILES if (take / n).exists()]
        if not old and all(existing.get(k) == v for k, v in changes.items()):
            continue
        ms.check_take({**existing, **changes}, take / ms.TAKE_FILE)  # before touching any file
        changed.append(take)
        if dry_run:
            continue
        # old files go aside first: load_take refuses a take that still has them.
        # The data is already in `changes`, and the .migrated copies stay on disk.
        for p in old:
            p.rename(p.with_name(p.name + ".migrated"))
        if changes:
            ms.update_take(take, **changes)
    return changed


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--recordings", type=Path, default=ROOT / "recordings")
    ap.add_argument("--dry-run", action="store_true", help="list the takes that would change")
    a = ap.parse_args()
    for take in migrate(a.recordings, a.dry_run):
        print(take.relative_to(a.recordings))


if __name__ == "__main__":
    main()
