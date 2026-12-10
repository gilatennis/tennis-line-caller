import subprocess

from fastapi import APIRouter

from linecaller.paths import REPO_ROOT

router = APIRouter()


def engine_version() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                             text=True, timeout=5)
        return (out.stdout.strip() or "unknown") if out.returncode == 0 else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


@router.get("/health")
def health():
    return {"status": "ok", "engine_version": engine_version()}
