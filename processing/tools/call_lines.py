"""Call IN/OUT for every bounce in a take.

  python call_lines.py <date>/<time> [--mode singles|doubles]

The match mode (which sidelines count) comes from <take>/match.json, default
singles; --mode overrides it.

Reads <take>/analysis/moving.csv + rallies.csv, runs per-camera bounce detection
(cameras with a calibration only), combines them, and writes
<take>/analysis/calls.csv and court_map.png. Prints the summary, one key per line.
"""
import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "processing"))
import court  # noqa: E402
import rig  # noqa: E402
from bounce_2d import detect_camera_bounces  # noqa: E402
from calibration import load_calibration, weight_of  # noqa: E402
from line_judge import judge  # noqa: E402
import match_settings  # noqa: E402
from timebase import take_fps  # noqa: E402

CAMERAS = rig.load_rig().ids
BASE_COLS = ["event", "rally", "t", "half", "cams", "x", "z", "spread",
             "agree_min_spread", "agree_offset", "signed_distance", "call", "flags", "mode", "rejected",
             "ground_gap", "ground_n", "ground_air"]


def _rows(calls):
    rows = []
    for c in calls:
        r = {"event": c.event, "rally": c.rally, "t": c.t, "half": c.half,
             "cams": " ".join(map(str, c.cams)), "x": c.x, "z": c.z,
             "spread": c.spread, "agree_min_spread": c.agree_min_spread,
             "agree_offset": c.agree_offset, "signed_distance": c.signed_distance,
             "call": c.call, "flags": " ".join(c.flags), "mode": c.mode,
             "rejected": c.rejected, "ground_gap": c.ground_gap, "ground_n": c.ground_n,
             "ground_air": c.ground_air}
        for n in CAMERAS:
            xz = c.per_cam_xz.get(n)
            r[f"x_cam{n}"] = xz[0] if xz else np.nan
            r[f"z_cam{n}"] = xz[1] if xz else np.nan
        rows.append(r)
    cols = BASE_COLS + [f"{a}_cam{n}" for n in CAMERAS for a in "xz"]
    return pd.DataFrame(rows, columns=cols)


def _median(vals):
    return float(np.median(vals)) if len(vals) else float("nan")


def half_spread_medians(calls):
    """Median spread per camera half, multi-camera events only."""
    out = {}
    for half in ("near", "far"):
        out[half] = _median([c.spread for c in calls
                             if c.half == half and len(c.cams) > 1])
    return out


def _fmt(v):
    return "n/a" if v != v else f"{v:.2f} m"


def draw_map(calls, path, summary):
    fig, ax = plt.subplots(figsize=(6, 11))
    S, D, L, SV = (court.SINGLES_HALF_WIDTH, court.DOUBLES_HALF_WIDTH,
                   court.HALF_LENGTH, court.SERVICE_LINE_Z)
    for (x0, z0), (x1, z1) in court.LINES.values():
        ax.plot([x0, x1], [z0, z1], color="black", lw=1)
    ax.plot([-D - 0.5, D + 0.5], [0, 0], color="dimgray", lw=3)  # net
    for c in calls:
        for x, z in c.per_cam_xz.values():
            ax.plot([c.x, x], [c.z, z], color="lightgrey", lw=0.8, zorder=1)
    for c in calls:
        suspect = bool(c.rejected)
        col = "green" if c.call == "IN" else "red"
        ax.scatter([c.x], [c.z], s=25, zorder=2,
                   marker="s" if "single_camera" in c.flags else "o",
                   facecolors="none" if suspect else col, edgecolors=col)
    handles = [
        Line2D([], [], marker="o", ls="", color="green", label="IN (multi-camera)"),
        Line2D([], [], marker="o", ls="", color="red", label="OUT (multi-camera)"),
        Line2D([], [], marker="o", ls="", mfc="none", color="dimgray", label="rejected (hollow)"),
        Line2D([], [], marker="s", ls="", color="dimgray", label="single camera, no cross-check"),
        Line2D([], [], color="lightgrey", lw=1.5, label="grey spokes = per-camera positions"),
    ]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.07),
              fontsize=8, frameon=False)
    ax.set_xlim(D + 2, -D - 2)  # X+ on the left, as seen from behind the near baseline
    ax.set_ylim(L + 3, -L - 3)  # Z+ (near) at bottom
    ax.set_aspect("equal")
    ax.text(0, L + 2.2, "near baseline (Z+)", ha="center")
    ax.text(0, -L - 2.2, "far baseline (Z-)", ha="center")
    ax.set_xlabel("X (m)")
    ax.set_ylabel("Z (m)")
    ax.set_title(f"{summary['mode']}  events={summary['n_events']} IN={summary['n_in']} "
                 f"OUT={summary['n_out']} rejected={summary['n_rejected']}\n"
                 f"median spread near={_fmt(summary['median_spread_near'])} "
                 f"far={_fmt(summary['median_spread_far'])}")
    fig.savefig(path, dpi=100, bbox_inches="tight")
    plt.close(fig)


def halves_without_cameras(cams):
    """Court halves no calibrated camera covers: bounces there cannot be called."""
    covered = {rig.half_of_camera(c) for c in cams}
    return [h for h in ("near", "far") if h not in covered]


def run(take_dir, calib_dir, mode=None, fps=None):
    """fps None: read from the take's videos (timebase.take_fps)."""
    take_dir, calib_dir = Path(take_dir), Path(calib_dir)
    fps = float(take_fps(take_dir) if fps is None else fps)
    mode = match_settings.load_mode(take_dir, mode)
    ana = take_dir / "analysis"
    moves = match_settings.load_camera_moves(take_dir)
    mov = match_settings.drop_moved(pd.read_csv(ana / "moving.csv"), moves)
    rallies = pd.read_csv(ana / "rallies.csv")

    cals, missing, bounces = {}, [], []
    for cam in sorted(int(c) for c in mov["camera_id"].unique()):
        p = calib_dir / f"cam{cam}.json"
        if not p.exists():
            missing.append(cam)
            continue
        cals[cam] = load_calibration(p)
        bounces += detect_camera_bounces(mov, rallies, cam, fps=fps)

    calls = judge(bounces, mov, rallies, cals, mode, fps=fps)
    _rows(calls).to_csv(ana / "calls.csv", index=False)

    real = [c for c in calls if not c.rejected]
    n = len(calls)
    medians = half_spread_medians(calls)
    summary = {
        "camera_moves": moves,
        "mode": mode,
        "fps": fps,
        "n_events": n,
        "n_in": sum(c.call == "IN" for c in real),
        "n_out": sum(c.call == "OUT" for c in real),
        "n_suspect_hit": sum("suspect_hit" in c.flags for c in calls),
        "n_rejected": n - len(real),
        "share_single_camera": (sum("single_camera" in c.flags for c in calls) / n
                                if n else 0.0),
        "median_spread_near": medians["near"],
        "median_spread_far": medians["far"],
        "cameras_used": sorted(cals),
        "cameras_missing_calibration": missing,
        "halves_without_cameras": halves_without_cameras(cals),
        "camera_rms": {c: cal.rms_px for c, cal in cals.items()},
        "camera_weight": {c: weight_of(cal) for c, cal in cals.items()},
    }
    draw_map(calls, ana / "court_map.png", summary)
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("--mode", choices=court.MODES,
                    help="override <take>/match.json (default: file, else singles)")
    ap.add_argument("--fps", type=float, help="the take's frame rate (default: read from its videos)")
    a = ap.parse_args()
    s = run(ROOT / "recordings" / a.take,
            ROOT / "calibration" / a.take.split("/")[0], a.mode, fps=a.fps)
    for k, v in s.items():
        print(f"{k}: {v}")
    for h in s["halves_without_cameras"]:
        print(f"WARNING: no calibrated camera covers the {h} half; bounces there are not called")


if __name__ == "__main__":
    main()
