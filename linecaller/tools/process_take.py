"""Run the whole offline pipeline on one recorded take: videos in, line calls out.

    process_take.py <date>/<time> [--from STAGE] [--no-render] [--mode singles|doubles] [--dry-run]

Stages, each writing to <take>/analysis/:
  detect  offline_detect.py  camera_*.mp4          -> detections.csv
  clean   clean_rallies.py   detections.csv        -> moving.csv, rallies.csv, static_spots.csv
  calls   call_lines.py      moving + rallies, calibration/<date>/cam*.json -> calls.csv, court_map.png
  render  render_demo.py     calls.csv + videos    -> demo.mp4

A stage is skipped when all its outputs exist and are newer than its inputs
(including the stage's own code), so re-running after a code change redoes only
what changed. Once a stage runs, every later stage runs too. --from STAGE forces
that stage and the ones after it.
"""

import argparse
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from linecaller.core.timebase import TUNED_FPS, take_fps
from linecaller.paths import MODEL_WEIGHTS
from linecaller.paths import REPO_ROOT as ROOT

CODE = ROOT / "linecaller"

ORDER = ["detect", "clean", "calls", "render"]


@dataclass
class Stage:
    name: str
    inputs: list
    outputs: list
    cmd: list = field(default_factory=list)


def stages(take, cal, code_dir=CODE, take_arg="", fps=TUNED_FPS, mode=None):
    """The pipeline's stages. code_dir is the linecaller package folder; its files count as inputs."""
    take, cal, code_dir = Path(take), Path(cal), Path(code_dir)
    ana = take / "analysis"
    model = code_dir.parent / MODEL_WEIGHTS.relative_to(ROOT)
    videos = sorted(take.glob("camera_*.mp4"))
    match = [take / "take.json"] if (take / "take.json").exists() else []

    def run(module, *args):
        return [sys.executable, "-m", f"linecaller.{module}", *args]

    def src(*modules):
        return [code_dir / (m.replace(".", "/") + ".py") for m in modules]

    return [
        Stage(
            "detect",
            videos + src("detect.offline_detect", "detect.ball_detector") + [model],
            [ana / "detections.csv"],
            run("detect.offline_detect", take_arg, str(ana)),
        ),
        Stage(
            "clean",
            [ana / "detections.csv"] + src("calls.clean_rallies", "core.timebase"),
            [ana / "moving.csv", ana / "rallies.csv", ana / "static_spots.csv"],
            run("calls.clean_rallies", str(ana), f"{fps:g}"),
        ),
        Stage(
            "calls",
            [ana / "moving.csv", ana / "rallies.csv"]
            + sorted(cal.glob("cam*.json"))
            + match
            + src(
                "calls.call_lines",
                "calls.line_judge",
                "calls.bounce_2d",
                "core.court",
                "core.calibration",
                "core.match_settings",
                "core.timebase",
            ),
            [ana / "calls.csv", ana / "court_map.png"],
            run("calls.call_lines", take_arg, "--fps", f"{fps:g}") + (["--mode", mode] if mode else []),
        ),
        Stage(
            "render",
            [ana / "calls.csv", ana / "moving.csv"] + src("tools.render_demo") + videos,
            [ana / "demo.mp4"],
            run("tools.render_demo", take_arg, "--fps", f"{fps:g}"),
        ),
    ]


def _stale(stage):
    """Why the stage must run, or '' if its outputs are up to date."""
    missing = [p for p in stage.outputs if not p.exists()]
    if missing:
        return f"missing {missing[0].name}"
    oldest = min(p.stat().st_mtime for p in stage.outputs)
    newer = [p for p in stage.inputs if p.exists() and p.stat().st_mtime > oldest]
    return f"{newer[0].name} is newer" if newer else ""


def plan(all_stages, start=None, render=True):
    """[(stage, reason)] to run, in order."""
    out, forced = [], False
    for s in all_stages:
        if s.name == "render" and not render:
            continue
        if s.name == start:
            forced = True
        reason = (f"--from {start}" if s.name == start else "earlier stage ran") if forced else _stale(s)
        if reason:
            out.append((s, reason))
            forced = True
    return out


def check(take, cal):
    """Problems that would stop the pipeline, found before any slow stage runs."""
    take, cal = Path(take), Path(cal)
    problems = []
    if not any(take.glob("camera_*.mp4")):
        problems.append(f"no camera_*.mp4 in {take}")
    if not any(cal.glob("cam*.json")):
        problems.append(
            f"no court calibration in {cal}: run calibrate-court for this session first (tools/calibrate_court.py)"
        )
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("--from", dest="start", choices=ORDER, help="force this stage and all later ones")
    ap.add_argument("--no-render", action="store_true", help="skip the demo video")
    ap.add_argument("--mode", choices=["singles", "doubles"], help="override <take>/take.json")
    ap.add_argument("--dry-run", action="store_true", help="show what would run, run nothing")
    a = ap.parse_args()

    take = ROOT / "recordings" / a.take
    cal = ROOT / "calibration" / a.take.split("/")[0]
    problems = check(take, cal)
    if problems:
        sys.exit("cannot process " + a.take + ":\n  " + "\n  ".join(problems))
    try:
        fps = take_fps(take)
    except ValueError as e:
        sys.exit(f"cannot process {a.take}: {e}")
    todo = plan(stages(take, cal, take_arg=a.take, fps=fps, mode=a.mode), start=a.start, render=not a.no_render)
    if a.mode and not todo and not a.start:
        print("note: --mode only takes effect when calls run; add --from calls")

    print(f"{a.take}: {fps:g} fps, {len(todo)} stage(s) to run")
    if fps != TUNED_FPS:
        print(
            f"note: settings are converted from {TUNED_FPS} fps; accuracy at {fps:g} fps "
            f"has not been validated against labels"
        )
    for s, reason in todo:
        print(f"  {s.name:7s} ({reason})")
    if a.dry_run or not todo:
        return
    for s, _ in todo:
        print(f"\n=== {s.name}", flush=True)
        t0 = time.time()
        r = subprocess.run(s.cmd)
        if r.returncode:
            sys.exit(f"stage {s.name} failed (exit {r.returncode}); later stages not run")
        print(f"=== {s.name} done in {time.time() - t0:.0f}s", flush=True)
    print(f"\ndone: {take / 'analysis'}")


if __name__ == "__main__":
    main()
