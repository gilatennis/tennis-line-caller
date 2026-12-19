"""Speed benchmark for real-time detection (roadmap "Next" step 3).

  speed_bench.py micro [--sizes 1280 384 256] [--batches 1 6 12] [--backends torch onnx-rocm] [--runs 100]
  speed_bench.py run <date>/<time> --strategy full|crops_rr|crops_motion|crops_seeded [--crop 384] [--reacquire-every 1]
                 [--full-every 30] [--backend torch-graph] [--fp16] [--seconds N] [--name NAME]

  speed_bench.py score <name> [--takes 10-58-29 ...]

run writes recordings/<take>/analysis/bench/<name>/detections.csv and timing.json. score replays
those detections through the causal call engine into the same folder, scores the calls against
eval/bounces.json (run_eval) and counts the full-frame detections near labelled bounces that the
strategy kept; the report goes to eval/bench/<name>.md.
"""

import argparse
import contextlib
import csv
import io
import json
import queue
import threading
import time
from pathlib import Path

import cv2

import numpy as np
import pandas as pd

from linecaller.calls.clean_rallies import STILL_PX, WIN, static_mask
from linecaller.core import eval_labels as el
from linecaller.core import schema
from linecaller.core.timebase import scale_count, scale_window, take_fps
from linecaller.paths import REPO_ROOT as ROOT
from linecaller.speed.batch_detector import BACKENDS, BatchDetector
from linecaller.speed.motion import MotionPrefilter
from linecaller.speed.scaled import ScaledDetector
from linecaller.core.camera_pose import load_poses
from linecaller.speed.seeding import Seeder
from linecaller.speed.strategies import CropsMotion, CropsRoundRobin, CropsSeeded, FullFrame
from linecaller.speed.timing import Timer, summarize

BUDGET_SETS_PER_S = 60.0
STRATEGIES = ("full", "crops_rr", "crops_motion", "crops_seeded")
SESSION = "2026-09-15"
KEPT_WINDOW = 5.0  # frames at 30 fps either side of a labelled bounce
KEPT_TOL_PX = 3.0
CONF = 0.45  # BatchDetector's default cut-off, used for full frames

MODEL = ROOT / "models" / "ball_detection" / "weights" / "best.pt"
SAMPLE_TAKE = ROOT / "recordings" / "2026-09-15" / "11-05-57"
SAMPLE_CAM, SAMPLE_FRAME = 2, 1614  # a frame with two balls in view
WARMUP = 10


def _videos(take: Path) -> list[Path]:
    return sorted(take.glob("camera_*.mp4"))


def _sample_frame():
    v = next(p for p in _videos(SAMPLE_TAKE) if p.name.startswith(f"camera_{SAMPLE_CAM}_"))
    cap = cv2.VideoCapture(str(v))
    cap.set(cv2.CAP_PROP_POS_FRAMES, SAMPLE_FRAME)
    ok, frame = cap.read()
    if not ok:
        raise SystemExit(f"cannot read frame {SAMPLE_FRAME} of {v}")
    return frame


def _crop(frame, size):
    h, w = frame.shape[:2]
    y0, x0 = (h - size) // 2, (w - size) // 2
    return frame[y0 : y0 + size, x0 : x0 + size].copy()


def _bench_detector(frame, backend, half, size, batch, runs):
    img = frame if size >= frame.shape[1] else _crop(frame, size)
    imgs = [img] * batch
    det = BatchDetector(str(MODEL), imgsz=size, backend=backend, half=half, batch=batch)
    for _ in range(WARMUP):
        det.detect(imgs)
    ms = []
    for _ in range(runs):
        with Timer() as t:
            det.detect(imgs)
        ms.append(t.ms)
    s = summarize(ms)
    return s["p50"], s["p95"], s["p50"] / batch, 1000.0 * batch / s["p50"]


def _decode_ms(path: Path, frames: int, use_av: bool) -> float:
    if use_av:
        import av

        with av.open(str(path)) as c:
            st = c.streams.video[0]
            st.thread_count = 1
            it = c.decode(st)
            with Timer(sync=False) as t:
                for _ in range(frames):
                    next(it).to_ndarray(format="bgr24")
        return t.ms / frames
    cap = cv2.VideoCapture(str(path))
    with Timer(sync=False) as t:
        for _ in range(frames):
            cap.read()
    return t.ms / frames


def _decode_parallel_fps(paths: list[Path], frames: int) -> float:
    def work(p):
        cap = cv2.VideoCapture(str(p))
        for _ in range(frames):
            cap.read()

    threads = [threading.Thread(target=work, args=(p,)) for p in paths]
    with Timer(sync=False) as t:
        for th in threads:
            th.start()
        for th in threads:
            th.join()
    return 1000.0 * frames * len(paths) / t.ms


def micro(a) -> str:
    frame = _sample_frame()
    lines = [
        f"micro benchmark: model {MODEL.name}, sample {SAMPLE_TAKE.name} cam {SAMPLE_CAM} frame {SAMPLE_FRAME}, "
        f"{a.runs} runs after {WARMUP} warm-up",
        "",
        f"{'backend':14s} {'prec':4s} {'size':>5s} {'batch':>5s} {'p50 ms':>8s} {'p95 ms':>8s} {'ms/img':>7s} {'img/s':>7s}",
    ]
    print("\n".join(lines), flush=True)
    for backend in a.backends:
        for half in (False, True):
            for size in a.sizes:
                for batch in a.batches:
                    head = f"{backend:14s} {'fp16' if half else 'fp32':4s} {size:5d} {batch:5d}"
                    try:
                        p50, p95, per, ips = _bench_detector(frame, backend, half, size, batch, a.runs)
                        row = f"{head} {p50:8.2f} {p95:8.2f} {per:7.2f} {ips:7.1f}"
                    except Exception as e:  # record and move on: one failing cell must not end the run
                        row = f"{head} skipped: {type(e).__name__}: {str(e).splitlines()[0][:100]}"
                    print(row, flush=True)
                    lines.append(row)
    vids = _videos(SAMPLE_TAKE)
    n = a.decode_frames
    dec = [
        "",
        f"decode, 1280x720 H.264, {n} frames per video:",
        f"  cv2.VideoCapture, 1 video:      {_decode_ms(vids[0], n, False):6.2f} ms/frame",
        f"  PyAV (1 thread), 1 video:       {_decode_ms(vids[0], n, True):6.2f} ms/frame",
        f"  cv2.VideoCapture, {len(vids)} videos / {len(vids)} threads: {_decode_parallel_fps(vids, n):7.1f} frames/s total",
    ]
    print("\n".join(dec))
    return "\n".join(lines + dec) + "\n"


def _decoder(path: Path, q: queue.Queue, limit: int | None):
    cap = cv2.VideoCapture(str(path))
    n = 0
    while limit is None or n < limit:
        ok, img = cap.read()
        if not ok:
            break
        q.put(img)
        n += 1
    q.put(None)


def run_strategy(take_dir, strategy, seconds=None, fps=None, cams=None):
    """Drive a strategy over a take's videos, as live: one decoder thread per camera, frames in lockstep.

    A camera whose video has ended gets None while the others go on. `cams` keeps only those camera
    ids (None: all). Returns (detections rows, timing)."""
    take_dir = Path(take_dir)
    videos = {int(v.name.split("_")[1]): v for v in sorted(take_dir.glob("camera_*.mp4"))}
    if cams is not None:
        videos = {c: v for c, v in videos.items() if c in set(cams)}
    limit = None
    if seconds is not None:
        limit = int(round(seconds * float(fps if fps is not None else take_fps(take_dir))))
    queues = {c: queue.Queue(maxsize=16) for c in videos}
    for c, v in videos.items():
        threading.Thread(target=_decoder, args=(v, queues[c], limit), daemon=True).start()
    done: set[int] = set()
    rows, step_ms, wait_ms = [], [], []
    f = 0
    t0 = time.perf_counter()
    while True:
        tw = time.perf_counter()
        frames = {}
        for c, q in queues.items():
            img = None if c in done else q.get()
            if img is None:
                done.add(c)
            frames[c] = img
        wait_ms.append((time.perf_counter() - tw) * 1000.0)
        if len(done) == len(queues):
            wait_ms.pop()
            break
        with Timer() as t:
            out = strategy.step(f, frames)
        step_ms.append(t.ms)
        for c in sorted(out):
            for x, y, conf in out[c]:
                rows.append([c, f, "det", f"{x:.1f}", f"{y:.1f}", f"{conf:.3f}", ""])
        f += 1
    wall = time.perf_counter() - t0
    sets_per_s = f / wall if wall > 0 else 0.0
    timing = {
        "sets": f,
        "step_ms": summarize(step_ms),
        "decode_wait_ms_per_set": summarize(wait_ms),
        "wall_s": round(wall, 2),
        "sets_per_s": round(sets_per_s, 1),
        "fits_60": sets_per_s >= BUDGET_SETS_PER_S,
        **strategy.stats(),
    }
    return rows, timing


def write_detections(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(schema.names(schema.DETECTIONS))
        w.writerows(rows)


def build_strategy(a):
    det_full = BatchDetector(str(MODEL), imgsz=a.full_size, backend=a.backend, half=a.fp16, batch=6)
    if a.full_size < 1280:
        det_full = ScaledDetector(det_full, a.full_size)
    det_full.warmup((720, 1280))
    if a.strategy == "full":
        return FullFrame(det_full)
    det_crop = BatchDetector(str(MODEL), imgsz=a.crop, backend=a.backend, half=a.fp16, batch=12, conf=a.crop_conf)
    det_crop.warmup((a.crop, a.crop))
    if a.strategy == "crops_rr":
        return CropsRoundRobin(
            det_full, det_crop, crop=a.crop, reacquire_every=a.reacquire_every, full_per_set=a.full_per_set,
            start_conf=a.track_start_conf,
        )
    if a.strategy == "crops_seeded":
        seeder = Seeder(load_poses(ROOT / "calibration" / SESSION), crop=a.crop, max_crops=a.max_seed_crops)
        return CropsSeeded(
            det_full, det_crop, seeder, crop=a.crop, reacquire_every=a.reacquire_every,
            full_per_set=a.full_per_set, max_seed_total=a.max_seed_total, seed_tracked=a.seed_tracked,
            start_conf=a.track_start_conf,
        )
    return CropsMotion(
        det_full, det_crop, MotionPrefilter(max_candidates=a.max_candidates), crop=a.crop, full_every=a.full_every
    )


def params(a) -> dict:
    p = {"backend": a.backend, "fp16": a.fp16, "full_size": a.full_size}
    if a.cams is not None:
        p["cams"] = sorted(a.cams)
    if a.strategy != "full":
        p["crop"] = a.crop
        if a.crop_conf != CONF:
            p["crop_conf"] = a.crop_conf
    if a.strategy in ("crops_rr", "crops_seeded"):
        p["reacquire_every"] = a.reacquire_every
        p["full_per_set"] = a.full_per_set
        if a.track_start_conf:
            p["track_start_conf"] = a.track_start_conf
    if a.strategy == "crops_seeded":
        p["max_seed_crops"] = a.max_seed_crops
        p["max_seed_total"] = a.max_seed_total
        p["seed_tracked"] = a.seed_tracked
    if a.strategy == "crops_motion":
        p["full_every"] = a.full_every
        p["max_candidates"] = a.max_candidates
    return p


def run_cmd(a) -> dict:
    take_dir = ROOT / "recordings" / a.take
    name = a.name or a.strategy
    strategy = build_strategy(a)
    rows, timing = run_strategy(take_dir, strategy, seconds=a.seconds, cams=a.cams)
    out = take_dir / "analysis" / "bench" / name
    write_detections(out / "detections.csv", rows)
    timing = {"take": a.take, "strategy": a.strategy, "params": params(a), **timing}
    (out / "timing.json").write_text(json.dumps(timing, indent=2))
    return timing


def detections_kept(full: pd.DataFrame, strat: pd.DataFrame, bounce_frames, window: float, tol_px=KEPT_TOL_PX):
    """(kept, total): full-frame detections within +-window frames of a bounce that the strategy also
    reported, on the same camera and frame within tol_px."""
    full = full[full.kind == "det"]
    strat = strat[strat.kind == "det"]
    near = pd.Series(False, index=full.index)
    for b in bounce_frames:
        near |= (full.frame >= b - window) & (full.frame <= b + window)
    ref = full[near]
    by = {k: g[["cx", "cy"]].to_numpy() for k, g in strat.groupby(["camera_id", "frame"])}
    kept = 0
    for c, f, x, y in ref[["camera_id", "frame", "cx", "cy"]].itertuples(index=False):
        pts = by.get((c, f))
        if pts is not None and (((pts[:, 0] - x) ** 2 + (pts[:, 1] - y) ** 2) <= tol_px * tol_px).any():
            kept += 1
    return kept, len(ref)


RECUR_N = 40  # a spot detected on >= 40 frames outside +-WIN is a fixed false detection, not a ball


def recurring_mask(g: pd.DataFrame, fps: float) -> np.ndarray:
    """True per row (one camera) if its STILL_PX spot holds detections on >= RECUR_N distinct frames
    more than WIN frames away. Catches false detections that flicker too sparsely for static_mask;
    a real ball rarely returns to the same 5 px (p90 <= 9 frames on cameras 2-4, tuning take)."""
    win = scale_count(WIN, fps)
    recur_n = scale_count(RECUR_N, fps)  # RECUR_N is counted at 30 fps
    a = g[["frame", "cx", "cy"]].to_numpy(float)
    order = np.argsort(a[:, 1])
    xs = a[order, 1]
    out = np.zeros(len(a), bool)
    for i, (f, x, y) in enumerate(a):
        lo, hi = np.searchsorted(xs, [x - STILL_PX, x + STILL_PX])
        cand = a[order[lo:hi]]
        m = (np.abs(cand[:, 1] - x) < STILL_PX) & (np.abs(cand[:, 2] - y) < STILL_PX) & (np.abs(cand[:, 0] - f) > win)
        out[i] = len(np.unique(cand[m, 0])) >= recur_n
    return out


def moving_reference(full: pd.DataFrame, fps: float) -> pd.DataFrame:
    """The ball detections of `full` that are neither static (the rally cleaner's static rule) nor on a
    recurring false-detection spot (recurring_mask), judged per camera."""
    det = full[full.kind == "det"]
    keep = pd.Series(False, index=det.index)
    for _, g in det.groupby("camera_id"):
        keep[g.index] = ~static_mask(g, fps) & ~recurring_mask(g, fps)
    return det[keep]


def match_tolerance(params: dict, tol_px: float | None) -> float:
    """Pixels a strategy detection may sit from the reference: --tol-px if given, else KEPT_TOL_PX
    scaled by how much the run shrank the full-frame search (a 1280 px reference vs an 800 px search)."""
    if tol_px is not None:
        return tol_px
    return round(KEPT_TOL_PX * 1280 / params.get("full_size", 1280), 2)


def _pct(kn):
    k, n = kn
    return f"{k}/{n} ({100 * k / n:.1f}%)" if n else "n/a"


def score_cmd(a) -> str:
    from linecaller.tools import replay_take, run_eval

    labels = [lb for lb in el.load_labels(el.DEFAULT_PATH) if lb["session"] == SESSION]
    takes = a.takes or sorted({lb["take"] for lb in labels})
    sdir = ROOT / "recordings" / SESSION
    rel = Path("analysis") / "bench" / a.name
    lines = [f"# Speed benchmark score: {a.name}", ""]
    scored = []
    for take in takes:
        tdir = sdir / take
        dets = tdir / rel / "detections.csv"
        if not dets.exists():
            lines.append(f"- {take}: no {rel / 'detections.csv'}, skipped")
            continue
        timing = json.loads((tdir / rel / "timing.json").read_text()) if (tdir / rel / "timing.json").exists() else {}
        summ = replay_take.run(
            tdir, ROOT / "calibration" / SESSION, quiet=True, detections_path=dets, out_dir=tdir / rel
        )
        fps = take_fps(tdir)
        tl = [lb for lb in labels if lb["take"] == take]
        full = schema.read_detections(tdir / "analysis" / "detections.csv")
        cams = timing.get("params", {}).get("cams")
        if cams is not None:  # a camera-subset run is judged on its own cameras only
            full = full[full.camera_id.isin(cams)]
        strat = schema.read_detections(dets)
        bounces, window = [lb["frame"] for lb in tl], scale_window(KEPT_WINDOW, fps)
        tol = match_tolerance(timing.get("params", {}), a.tol_px)
        kept = detections_kept(full, strat, bounces, window, tol_px=tol)
        moving = detections_kept(moving_reference(full, fps), strat, bounces, window, tol_px=tol)
        sc = run_eval.score(schema.read_calls(tdir / rel / "calls.csv"), tl, tol=scale_window(2.0, fps))
        scored.append(take)
        calls = (
            f"calls n/a (camera subset {cams}), "
            if cams is not None
            else f"precision {_pct(sc['precision'])}, call accuracy {_pct(sc['acc_all'])}, "
            f"real bounces kept {_pct(sc['kept_real'])}, "
        )
        row = (
            f"- {take}: {calls}detections kept near bounces {_pct(kept)}, "
            f"moving detections kept near bounces {_pct(moving)} (tol {tol:g} px), "
            f"call delay median {summ['delay_median_s']} s; "
            f"timing: {timing.get('sets_per_s', '?')} sets/s, step p50 {timing.get('step_ms', {}).get('p50', '?')} ms"
        )
        print(row, flush=True)
        lines.append(row)
    out = ROOT / "eval" / "bench" / f"{a.name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    if scored:  # the full run_eval report, next to the summary
        with contextlib.redirect_stdout(io.StringIO()):
            run_eval.main(
                ["--calls", str(rel / "calls.csv"), "--takes", *scored, "--out", str(out.with_name(f"{a.name}.eval{out.suffix}"))]
            )
    txt = "\n".join(lines) + "\n"
    out.write_text(txt)
    return txt


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("micro", help="raw detector and decode throughput")
    m.add_argument("--sizes", type=int, nargs="+", default=[1280, 384, 256])
    m.add_argument("--batches", type=int, nargs="+", default=[1, 6, 12])
    m.add_argument("--backends", nargs="+", choices=BACKENDS, default=list(BACKENDS))
    m.add_argument("--runs", type=int, default=100)
    m.add_argument("--decode-frames", type=int, default=300)
    m.add_argument("--out", help="also write the table to this file")
    r = sub.add_parser("run", help="time a detection strategy over a take and write its detections")
    r.add_argument("take", help="<date>/<time> under recordings/")
    r.add_argument("--strategy", choices=STRATEGIES, required=True)
    r.add_argument("--crop", type=int, default=384)
    r.add_argument("--crop-conf", type=float, default=CONF, help="confidence cut-off for crop detections")
    r.add_argument("--track-start-conf", type=float, default=0.0,
                   help="crops_rr/crops_seeded: weakest detection that may start a track (weaker ones only continue one)")
    r.add_argument("--reacquire-every", type=int, default=1)
    r.add_argument("--full-per-set", type=int, default=1, help="crops_rr: untracked cameras searched per set")
    r.add_argument("--full-every", type=int, default=30)
    r.add_argument("--max-candidates", type=int, default=4, help="crops_motion: motion crops per camera")
    r.add_argument("--max-seed-crops", type=int, default=3, help="crops_seeded: seed crops per camera")
    r.add_argument("--max-seed-total", type=int, default=6, help="crops_seeded: seed crops per set")
    r.add_argument("--seed-tracked", action="store_true", help="crops_seeded: also seed a camera tracking elsewhere")
    r.add_argument("--backend", choices=BACKENDS, default="torch-graph")
    r.add_argument("--fp16", action="store_true")
    r.add_argument("--seconds", type=float)
    r.add_argument("--full-size", type=int, default=1280, help="full-frame search input width (< 1280: resized)")
    r.add_argument("--cams", type=int, nargs="+", help="only these camera ids (default: all)")
    r.add_argument("--name", help="output folder under analysis/bench/ (default: the strategy)")
    sc = sub.add_parser("score", help="replay and score a strategy's detections on the labelled takes")
    sc.add_argument("name", help="folder under analysis/bench/")
    sc.add_argument("--takes", nargs="*")
    sc.add_argument("--tol-px", type=float, help="match tolerance in px (default 3 x 1280 / the run's full_size)")
    a = ap.parse_args(argv)
    if a.cmd == "score":
        score_cmd(a)
    if a.cmd == "run":
        print(json.dumps(run_cmd(a), indent=2))
    if a.cmd == "micro":
        txt = micro(a)
        if a.out:
            Path(a.out).write_text(txt)


if __name__ == "__main__":
    main()
