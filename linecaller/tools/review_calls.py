"""Local web page to review each detected bounce from a take's analysis/calls.csv.

For every event it shows, for each camera of the event's half, a strip of frames around the
bounce plus a context frame with the court overlay. You label it IN / OUT / NOT_BOUNCE / UNSURE.
The page is blind by default: the system's call is hidden until the event has a label.

  I in   O out   N not a bounce   U unsure   C toggle close
  <- / ->  previous / next      Space  next unlabelled

Labels are upserted into eval/bounces.json (see eval_labels.py).
Usage: python review_calls.py <date>/<time> [--port 8092] [--show-call]
"""

import argparse
import json
import math
import os
import re
import threading
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from linecaller.core import court, eval_labels, match_settings, rig, schema
from linecaller.core.calibration import court_to_image, load_calibration
from linecaller.core.court_draw import draw_court_overlay
from linecaller.core.timebase import scale_count, scale_window, take_fps
from linecaller.paths import REPO_ROOT as ROOT

HALF = 5  # frames either side of the bounce (at 30 fps; scaled per take)
CROP = 110  # half-size of the crop around the bounce point
CTX_W = 480
TOL = 2.0  # frames for matching a label to an event (at 30 fps; scaled per take)
REVEALING = ("IN", "OUT", "NOT_BOUNCE")  # labels that reveal the call in blind mode (UNSURE does not)
REVEAL = ("call", "x", "z", "signed_distance", "spread", "agree_min_spread", "flags")


def half_cams(half):
    return tuple(c for c in rig.load_rig().ids if rig.half_of_camera(c) == half)


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def bounce_point(row, cam, cal):
    """Image (u, v) of the bounce for this camera, or None if NaN or outside the image."""
    x, z = _num(row.get(f"x_cam{cam}")), _num(row.get(f"z_cam{cam}"))
    if x is None or z is None:
        x, z = _num(row.get("x")), _num(row.get("z"))
    if x is None or z is None:
        return None
    u, v = court_to_image(cal, np.array([[x, z]]))[0]
    w, h = cal.image_size
    if np.isnan(u) or np.isnan(v) or not (0 <= u < w and 0 <= v < h):
        return None
    return float(u), float(v)


def _write_jpg(path, img, quality):
    """Atomic write: temp name in the same folder (keeps .jpg so cv2 picks the encoder), then replace."""
    tmp = path.with_name(path.stem + ".tmp.jpg")
    cv2.imwrite(str(tmp), img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    os.replace(tmp, path)


IMG_NAME = re.compile(r"(strip|ctx)_\d+_\d+_\d+\.jpg")


def cal_at(cals, moves, cam, frame):
    """The camera's calibration at a frame, or None (uncalibrated, or moved by then)."""
    return cals.get(cam) if match_settings.calibration_valid(moves, cam, frame) else None


def extract(take_dir, calls_df, cals, cache_dir, verbose=False, moves=None, half=HALF):
    """One sequential pass per camera; writes strip_<event>_<round(t)>_<cam>.jpg and ctx_<event>_<round(t)>_<cam>.jpg."""
    take_dir, cache_dir = Path(take_dir), Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for cam in rig.load_rig().ids:
        jobs = defaultdict(list)  # frame -> [(event, point, centre_frame)]
        for _, r in calls_df.iterrows():
            fc = int(round(float(r["t"])))
            if cam not in half_cams(r["half"]) or (cache_dir / f"strip_{int(r['event'])}_{fc}_{cam}.jpg").exists():
                continue
            cal = cal_at(cals, moves or {}, cam, fc)
            pt = bounce_point(r, cam, cal) if cal else None
            for f in range(fc - half, fc + half + 1):
                jobs[f].append((int(r["event"]), pt, fc, cal))
        videos = sorted(take_dir.glob(f"camera_{cam}_*.mp4"))
        if not jobs or not videos:
            continue
        if verbose:
            print(f"extracting cam{cam}: {len({j[0] for v in jobs.values() for j in v})} events", flush=True)
        tiles = defaultdict(dict)
        cap = cv2.VideoCapture(str(videos[0]))
        last, idx = max(jobs), 0
        while idx <= last:
            ok, img = cap.read()
            if not ok:
                break
            h, w = img.shape[:2]
            for ev, pt, fc, cal in jobs.get(idx, ()):
                px, py = pt if pt else (w / 2, h / 2)
                x0 = int(np.clip(px - CROP, 0, max(w - 2 * CROP, 0)))
                y0 = int(np.clip(py - CROP, 0, max(h - 2 * CROP, 0)))
                tile = np.zeros((2 * CROP, 2 * CROP, 3), np.uint8)
                crop = img[y0 : y0 + 2 * CROP, x0 : x0 + 2 * CROP]
                tile[: crop.shape[0], : crop.shape[1]] = crop
                tiles[ev][idx] = tile
                if idx == fc:
                    ctx = draw_court_overlay(img, cal, show_clicks=False) if cal else img.copy()
                    cv2.rectangle(ctx, (x0, y0), (x0 + 2 * CROP, y0 + 2 * CROP), (0, 255, 255), 2)
                    ctx = cv2.resize(ctx, (CTX_W, int(h * CTX_W / w)))
                    _write_jpg(cache_dir / f"ctx_{ev}_{fc}_{cam}.jpg", ctx, 80)
                if idx == fc + half:
                    row = [
                        tiles[ev].get(f, np.zeros((2 * CROP, 2 * CROP, 3), np.uint8))
                        for f in range(fc - half, fc + half + 1)
                    ]
                    _write_jpg(cache_dir / f"strip_{ev}_{fc}_{cam}.jpg", np.hstack(row), 88)
                    del tiles[ev]
            idx += 1
        cap.release()
        # events whose video ended early: still write a strip (black where missing)
        for ev, got in tiles.items():
            fc = next(j[2] for v in jobs.values() for j in v if j[0] == ev)
            row = [got.get(f, np.zeros((2 * CROP, 2 * CROP, 3), np.uint8)) for f in range(fc - half, fc + half + 1)]
            _write_jpg(cache_dir / f"strip_{ev}_{fc}_{cam}.jpg", np.hstack(row), 88)


def _match(take_labels, half, t, tol=TOL):
    best, best_d = None, None
    for l in take_labels:
        d = abs(l["frame"] - t)
        if l["half"] == half and d <= tol and (best_d is None or d < best_d):
            best, best_d = l, d
    return best


def _event_dict(row, take_labels, blind, tol=TOL):
    half, t = row["half"], float(row["t"])
    cams = [int(c) for c in str(row["cams"]).split()] if pd.notna(row["cams"]) else []
    d = {
        "event": int(row["event"]),
        "frame": int(round(t)),
        "rally": int(row["rally"]),
        "t": t,
        "half": half,
        "cams_shown": list(half_cams(half)),
        "cams": cams,
        "label": None,
        "close": False,
        "note": "",
    }
    lab = _match(take_labels, half, t, tol)
    if lab:
        d.update(label=lab["label"], close=lab["close"], note=lab.get("note", ""))
    if not blind or (lab and lab["label"] in REVEALING):
        for k in REVEAL:
            v = row.get(k)
            d[k] = (str(v) if pd.notna(v) else "") if k in ("call", "flags") else _num(v)
    return d


def events_payload(calls_df, take_labels, blind=True, tol=TOL):
    return [_event_dict(r, take_labels, blind, tol) for _, r in calls_df.iterrows()]


def calls_mode(calls_df, take_dir):
    """Match mode the calls were judged under: the calls.csv mode column.

    A calls.csv without the column predates modes and was judged singles, whatever take.json says now.
    """
    if "mode" in calls_df.columns:
        modes = set(calls_df["mode"].dropna().astype(str))
        if len(modes) > 1:
            raise ValueError(f"calls.csv has mixed modes {sorted(modes)}")
        if modes:
            mode = modes.pop()
            if mode not in court.MODES:
                raise ValueError(f"calls.csv has bad mode {mode!r}")
            return mode
    if match_settings.load_mode(take_dir) != "singles":
        print(
            "warning: calls.csv has no mode column (judged singles); take.json says otherwise, re-run call_lines",
            flush=True,
        )
    return "singles"


class ReviewError(Exception):
    pass


def filter_flag(calls_df, flag):
    """Keep only the events whose space-separated flags include flag (all events when flag is None)."""
    if not flag:
        return calls_df
    has = calls_df["flags"].fillna("").astype(str).str.split().apply(lambda fs: flag in fs)
    return calls_df[has].reset_index(drop=True)


def make_server(take_dir, calib_dir, labels_path, port, blind, only=None, host="127.0.0.1", calls_path=None):
    """calls_path: review these calls instead of the take's analysis/calls.csv (images cached next to it)."""
    take_dir = Path(take_dir)
    session, take = take_dir.parent.name, take_dir.name
    calls_path = Path(calls_path) if calls_path else take_dir / "analysis" / "calls.csv"
    cache = (calls_path.parent / "review_cache").resolve()
    calls = schema.read_calls(calls_path)
    calls["cams"] = calls["cams"].astype("object")
    mode = calls_mode(calls, take_dir)
    calls = filter_flag(calls, only)
    cals = {}
    for c in rig.load_rig().ids:
        p = Path(calib_dir) / f"cam{c}.json"
        if p.exists():
            cals[c] = load_calibration(p)
    fps = take_fps(take_dir)
    half, tol = scale_count(HALF, fps), scale_window(TOL, fps)
    extract(take_dir, calls, cals, cache, verbose=True, moves=match_settings.load_camera_moves(take_dir), half=half)
    lock = threading.Lock()
    page = PAGE.replace("%HALF%", str(half)).replace("%MODE%", mode.upper()).encode()

    def my_labels():
        return [l for l in eval_labels.load_labels(labels_path) if l["session"] == session and l["take"] == take]

    def post(body):
        ev = int(body["event"])
        rows = calls[calls["event"] == ev]
        if rows.empty:
            raise ReviewError(f"unknown event {ev}")
        row = rows.iloc[0]
        with lock:
            alll = eval_labels.load_labels(labels_path)
            mine = [l for l in alll if l["session"] == session and l["take"] == take]
            old = _match(mine, row["half"], float(row["t"]), tol)
            label = body.get("label", old["label"] if old else None)
            new = {
                "session": session,
                "take": take,
                "half": row["half"],
                "frame": float(row["t"]),
                "label": label,
                "close": body.get("close", old["close"] if old else False),
                "note": body.get("note", old.get("note", "") if old else ""),
                "labelled_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "event_hint": ev,
            }
            if (
                old is not None and "label" not in body
            ):  # note/close-only edit: the label keeps the mode it was made under
                if "mode" in old:
                    new["mode"] = old["mode"]
            else:
                new["mode"] = mode
            if old is None:
                new.update(blind=bool(blind), first_label=label)
            else:  # carry provenance forward unchanged; legacy labels without it stay unknown
                for k in ("blind", "first_label", "revealed_label"):
                    if k in old:
                        new[k] = old[k]
            if "revealed_label" not in new and label in REVEALING:
                new["revealed_label"] = label  # label value at the first write that revealed the call
            try:
                alll = eval_labels.upsert(alll, new, tol)
            except ValueError as e:
                raise ReviewError(str(e))
            eval_labels.save_labels(labels_path, alll)
            mine = [l for l in alll if l["session"] == session and l["take"] == take]
        return _event_dict(row, mine, blind, tol)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, obj, code=200):
            self.send(json.dumps(obj).encode(), "application/json", code)

        def do_GET(self):
            try:
                if self.path == "/":
                    self.send(page, "text/html; charset=utf-8")
                elif self.path == "/events":
                    with lock:
                        mine = my_labels()
                    self.send_json(events_payload(calls, mine, blind, tol))
                elif self.path.startswith("/img/"):
                    p = (cache / self.path[5:]).resolve()
                    if IMG_NAME.fullmatch(p.name) and p.parent == cache and p.is_file():
                        self.send(p.read_bytes(), "image/jpeg")
                    else:
                        self.send_json({"error": "not found"}, 404)
                else:
                    self.send(b"", "text/plain", 204 if self.path == "/favicon.ico" else 404)
            except Exception as e:
                self.send_json({"error": str(e)}, 500)

        def do_POST(self):
            if self.path != "/label":
                return self.send_json({"error": "not found"}, 404)
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_json(post(body))
            except (ReviewError, KeyError, ValueError, TypeError) as e:
                self.send_json({"error": str(e)}, 400)
            except Exception as e:
                self.send_json({"error": str(e)}, 500)

    return ThreadingHTTPServer((host, port), H)


PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Review calls</title>
<style>
body{background:#111;color:#ddd;font:14px system-ui,sans-serif;margin:0;padding:12px 16px}
#bar{display:flex;gap:18px;align-items:baseline;flex-wrap:wrap}#bar b{color:#fff;font-size:18px}
#mode{background:#0d47a1;padding:2px 10px;border-radius:4px;letter-spacing:1px}
.lab{padding:2px 10px;border-radius:4px;font-weight:600}
.IN{background:#1b5e20}.OUT{background:#b71c1c}.NOT_BOUNCE{background:#555}.UNSURE{background:#8d6e00}.none{background:#222;border:1px solid #444}
.cam{margin:14px 0;display:flex;gap:12px;align-items:flex-start}.cam .meta{width:50px;flex:none;color:#aaa}
.strip{flex:1;min-width:0;line-height:0}.strip img{width:100%;display:block}.ctx{width:260px;flex:none}
#said{margin:8px 0;font-weight:600}.agree{color:#4caf50}.disagree{color:#f44336}
#help{color:#888;margin-top:10px}input{background:#222;color:#ddd;border:1px solid #444;width:420px;padding:3px}
#prog{width:300px;height:8px;background:#333;display:inline-block;vertical-align:middle}#prog div{height:8px;background:#4caf50}
</style></head><body>
<div id="bar"><b id="mode" title="court the in/out lines are judged against">%MODE%</b><b id="title"></b><span id="info"></span><span id="cur" class="lab none">unlabelled</span><span id="closed"></span>
<span><span id="prog"><div></div></span> <span id="count"></span></span></div>
<div id="said"></div><div id="cams"></div>
<div>note: <input id="note" placeholder="optional (press Enter to save)"></div>
<div id="hint" style="color:#e0a030;min-height:1.2em"></div>
<div id="help">I in · O out · N not a bounce · U unsure · C close call · &larr;/&rarr; prev/next · Space next unlabelled</div>
<script>
let E=[],i=0;
async function init(){E=await (await fetch('/events')).json();
 const f=E.findIndex(e=>!e.label);i=f<0?0:f;draw();}
function draw(){if(!E.length){document.getElementById('title').textContent='no events';return}
 const e=E[i];
 document.getElementById('title').textContent=`event ${e.event} / ${E.length}`;
 document.getElementById('info').textContent=`rally ${e.rally} · t=${e.t.toFixed(2)} · ${e.half} · contributing cams ${e.cams.join(' ')||'-'}`;
 const c=document.getElementById('cur');c.textContent=e.label||'unlabelled';c.className='lab '+(e.label||'none');
 document.getElementById('closed').textContent=e.close?'CLOSE':'';
 document.getElementById('note').value=e.note||'';
 const n=E.filter(x=>x.label).length;document.getElementById('count').textContent=`${n}/${E.length} labelled`;
 document.querySelector('#prog div').style.width=(100*n/E.length)+'%';
 const s=document.getElementById('said');s.textContent='';s.className='';
 if('call' in e){let t=`system said: ${e.call||'?'}`;
  if(e.x!=null)t+=` · x=${e.x.toFixed(2)} z=${e.z.toFixed(2)} · dist=${e.signed_distance==null?'-':e.signed_distance.toFixed(2)} · spread=${e.spread==null?'-':e.spread.toFixed(2)} · ${e.flags||''}`;
  s.textContent=t;
  if(e.label&&(e.label==='IN'||e.label==='OUT')&&(e.call==='IN'||e.call==='OUT'))s.className=e.call===e.label?'agree':'disagree';}
 const box=document.getElementById('cams');box.innerHTML='';
 e.cams_shown.forEach(cam=>{const d=document.createElement('div');d.className='cam';
  d.innerHTML=`<div class="meta">cam${cam}${e.cams.includes(cam)?'<br>used':''}</div>
  <img class="ctx" src="/img/ctx_${e.event}_${e.frame}_${cam}.jpg" onerror="this.style.visibility='hidden'">
  <div class="strip"><img src="/img/strip_${e.event}_${e.frame}_${cam}.jpg" onerror="this.style.visibility='hidden'"></div>`;
  box.appendChild(d);});}
let Q=Promise.resolve();function enqueue(f){Q=Q.then(f,f);return Q}
async function save(patch){if(!E.length)return false;const idx=i,e=E[idx];
 try{const r=await fetch('/label',{method:'POST',body:JSON.stringify(Object.assign({event:e.event},patch))});
 const j=await r.json();if(!r.ok){alert(j.error);return false}
 E[idx]=j;if(i===idx)draw();return true}
 catch(err){document.getElementById('said').textContent='save failed: '+err;return false}}
function go(k){i=Math.max(0,Math.min(E.length-1,k));draw();}
document.getElementById('note').addEventListener('keydown',ev=>{ev.stopPropagation();if(ev.key==='Enter'){if(E.length&&E[i].label){const v=ev.target.value;enqueue(()=>save({note:v}));document.getElementById('hint').textContent=''}else document.getElementById('hint').textContent='label the event (I/O/N/U) before adding a note';ev.target.blur();}});
document.addEventListener('keydown',ev=>{if(ev.ctrlKey||ev.metaKey||ev.altKey||ev.repeat)return;const k=ev.key.toLowerCase();
 const map={i:'IN',o:'OUT',n:'NOT_BOUNCE',u:'UNSURE'};
 if(map[k]){enqueue(()=>save({label:map[k]}));}  /* stay so the system call can be read; arrows advance */
 else if(k==='c'){enqueue(()=>E.length&&E[i].label?save({close:!E[i].close}):0);}
 else if(ev.key==='ArrowRight')go(i+1);else if(ev.key==='ArrowLeft')go(i-1);
 else if(ev.key===' '){ev.preventDefault();for(let j=1;j<=E.length;j++){const t=(i+j)%E.length;if(!E[t].label){go(t);return}}}});
init();
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("--port", type=int, default=8092)
    ap.add_argument("--show-call", action="store_true")
    ap.add_argument("--extract-only", action="store_true")
    ap.add_argument("--calib", help="calibration folder (default calibration/<date>)")
    ap.add_argument("--labels", default=eval_labels.DEFAULT_PATH)
    ap.add_argument("--calls", help="review this calls.csv instead of the take's analysis/calls.csv")
    ap.add_argument("--only", metavar="FLAG", help="review only events with this flag, e.g. single_camera")
    ap.add_argument(
        "--host", default="127.0.0.1", help="address to listen on, e.g. this machine's Tailscale IP (default 127.0.0.1)"
    )
    a = ap.parse_args()
    take_dir = ROOT / "recordings" / a.take
    calib = Path(a.calib) if a.calib else ROOT / "calibration" / take_dir.parent.name
    if a.extract_only:
        calls = schema.read_calls(take_dir / "analysis" / "calls.csv")
        cals = {
            c: load_calibration(calib / f"cam{c}.json") for c in rig.load_rig().ids if (calib / f"cam{c}.json").exists()
        }
        extract(
            take_dir,
            calls,
            cals,
            take_dir / "analysis" / "review_cache",
            verbose=True,
            moves=match_settings.load_camera_moves(take_dir),
            half=scale_count(HALF, take_fps(take_dir)),
        )
        return
    srv = make_server(
        take_dir, calib, a.labels, a.port, blind=not a.show_call, only=a.only, host=a.host, calls_path=a.calls
    )
    host = "localhost" if a.host in ("127.0.0.1", "0.0.0.0") else a.host
    only = (
        f", only={a.only}: {len(filter_flag(schema.read_calls(a.calls or take_dir / 'analysis' / 'calls.csv'), a.only))} events"
        if a.only
        else ""
    )
    print(f"open http://{host}:{srv.server_address[1]}/ (blind={not a.show_call}{only})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
