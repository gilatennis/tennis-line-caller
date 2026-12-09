import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (REPO_ROOT / "processing", REPO_ROOT / "processing" / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
