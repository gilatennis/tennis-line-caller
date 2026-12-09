"""Click-to-calibrate tool: click known court points/lines on each camera view, fit, check.

  python calibrate_court.py <date>/<time> [--port 8091]   serve the click page
  python calibrate_court.py <date>/<time> --fit-only      refit every camera from saved clicks
  python calibrate_court.py <date>/<time> --check         write analysis/overlay_cam<N>.png
                                                          using the existing calibration

The session is the <date> part; calibration lives in calibration/<date>/
(clicks_cam<N>.json, cam<N>.json, overlay_cam<N>.png).
"""
import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "processing"))
import court  # noqa: E402
import rig  # noqa: E402
from calibration import (PointObs, LineObs, fit_calibration, save_calibration,  # noqa: E402
                         load_calibration, court_to_image)

CAMERAS = rig.load_rig().ids
GREEN, RED = (0, 255, 0), (0, 0, 255)


def load_clicks(path):
  """-> (frame, [PointObs], [LineObs]); a missing file is (0, [], [])."""
  path = Path(path)
  if not path.exists():
    return 0, [], []
  d = json.loads(path.read_text())
  return (int(d.get("frame", 0)),
          [PointObs(p["name"], float(p["u"]), float(p["v"])) for p in d.get("points", [])],
          [LineObs(l["line"], float(l["u"]), float(l["v"])) for l in d.get("lines", [])])


def save_clicks(path, frame, points, lines):
  d = {"frame": int(frame), "points": [vars(p) for p in points], "lines": [vars(l) for l in lines]}
  tmp = Path(path).with_suffix(".tmp")
  tmp.write_text(json.dumps(d, indent=2))
  tmp.replace(path)


def draw_court_overlay(img, cal, show_clicks=True):
  """Copy of img with all court lines projected in green; clicks (red) with residual px."""
  out = img.copy()
  h, w = out.shape[:2]
  for name, ((x0, z0), (x1, z1)) in court.LINES.items():
    t = np.linspace(0, 1, 200)[:, None]
    xz = np.array([x0, z0]) * (1 - t) + np.array([x1, z1]) * t
    uv = court_to_image(cal, xz)
    ok = ~np.isnan(uv).any(axis=1) & (uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)
    idx = np.flatnonzero(ok)
    for g in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
      if len(g) >= 2:
        cv2.polylines(out, [np.round(uv[g]).astype(np.int32).reshape(-1, 1, 2)], False, GREEN, 2, cv2.LINE_AA)
  if show_clicks:
    obs = list(cal.points) + list(cal.lines)
    for o, r in zip(obs, cal.residuals):
      p = (int(round(o.u)), int(round(o.v)))
      cv2.circle(out, p, 5, RED, -1, cv2.LINE_AA)
      cv2.putText(out, f"{r:.1f}", (p[0] + 7, p[1] - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, RED, 1, cv2.LINE_AA)
  return out


def read_frame(take, cam, n):
  """-> (img, frame_index_used). Clamps n to the video length."""
  cap = cv2.VideoCapture(str(next(take.glob(f"camera_{cam}_*.mp4"))))
  total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
  n = max(0, min(int(n), max(total - 1, 0)))
  cap.set(cv2.CAP_PROP_POS_FRAMES, n)
  ok, img = cap.read()
  cap.release()
  if not ok:
    raise ValueError(f"cannot read frame {n} of camera {cam}")
  return img, n


def fit_camera(take, calib, cam):
  """Fit from saved clicks; writes cam<N>.json + overlay_cam<N>.png. Raises ValueError."""
  frame, pts, lines = load_clicks(calib / f"clicks_cam{cam}.json")
  img, _ = read_frame(take, cam, frame)
  cal = fit_calibration(cam, (img.shape[1], img.shape[0]), pts, lines)
  save_calibration(cal, calib / f"cam{cam}.json")
  cv2.imwrite(str(calib / f"overlay_cam{cam}.png"), draw_court_overlay(img, cal))
  return cal


PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Court calibration</title>
<style>
body{background:#111;color:#ddd;font:14px system-ui,sans-serif;margin:0;padding:10px 14px}
#top{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
button,input,select{background:#222;color:#ddd;border:1px solid #555;padding:4px 8px;font:inherit}
button.on{background:#0a5;color:#fff}#main{display:flex;gap:14px;align-items:flex-start}
#left{width:250px;flex:none}#imgbox{position:relative;line-height:0;cursor:crosshair;flex:none}
#img{max-width:calc(100vw - 300px);max-height:calc(100vh - 110px);display:block}
#ov{position:absolute;left:0;top:0;pointer-events:none}
.item{padding:1px 4px;cursor:pointer;display:flex;justify-content:space-between}
.item:hover{background:#333}.item.sel{background:#124;outline:1px solid #6af}.item.done{color:#7e7}
.item .x{color:#f88;margin-left:6px}
#lists{max-height:42vh;overflow:auto;border:1px solid #333;margin-bottom:8px}
h4{margin:6px 0 2px;color:#fc6}
#diag{background:#182;border:1px solid #444;display:block;margin-top:6px}
#zoom{position:fixed;right:14px;bottom:14px;width:240px;height:240px;border:2px solid #fd0;display:none;background:#000;pointer-events:none}
#msg{margin:6px 0;white-space:pre-wrap}.err{color:#f66}.ok{color:#7f7}
#fitimg{max-width:100%;display:block;margin-top:6px}
</style></head><body>
<div id="top"><span>Camera <select id="cam"></select></span>
<span>Frame <input id="frame" type="number" min="0" value="0" style="width:90px"> <button id="go">Load</button></span>
<button id="fit">Fit</button><span id="status"></span>
<span style="color:#888">select a name, click image to place (points: re-click moves it; lines: any number of clicks along the line). Right-click a marker (or x) deletes it.</span></div>
<div id="main"><div id="left"><div id="lists"></div><canvas id="diag" width="250" height="360"></canvas></div>
<div><div id="imgbox"><img id="img"><canvas id="ov"></canvas></div><div id="msg"></div><img id="fitimg" style="display:none"></div></div>
<canvas id="zoom" width="240" height="240"></canvas>
<script>
let S=null,sel=null,cam=0;const $=id=>document.getElementById(id);
const img=$('img'),ov=$('ov'),zoom=$('zoom');
async function api(path,body){try{const r=await fetch(path,{method:'POST',body:JSON.stringify(body)});return await r.json();}catch(e){return {error:'request failed: '+e}}}
function err(m){$('msg').className='err';$('msg').textContent=m}
function clearFit(){S.cal=null;showFit(null);$('fitimg').style.display='none'}
function sc(){return img.naturalWidth/img.width}
async function load(){S=await (await fetch('/state?cam='+cam)).json();$('frame').value=S.frame;
 img.src='/frame?cam='+cam+'&n='+S.frame;
 const fi=$('fitimg');if(S.has_overlay){fi.src='/overlay?cam='+cam+'&t='+Date.now();fi.style.display='block'}else fi.style.display='none';
 showFit(S.cal);list();}
function showFit(c){$('msg').className=c?'ok':'';$('msg').textContent=c?`RMS ${c.rms_px.toFixed(2)} px  flags: ${c.flags.join(', ')}  (k1=${c.k1.toFixed(3)} k2=${c.k2.toFixed(3)})`:''}
img.onload=()=>{ov.width=img.width;ov.height=img.height;drawMarks();diagram()};
function nPts(n){return S.points.filter(p=>p.name===n).length}
function list(){const L=$('lists');L.innerHTML='';
 const mk=(title,items)=>{const h=document.createElement('h4');h.textContent=title;L.appendChild(h);items.forEach(it=>L.appendChild(it))};
 mk('Points ('+S.points.length+')',S.key_points.map(n=>{const d=document.createElement('div');const done=nPts(n)>0;
  d.className='item'+(done?' done':'')+(sel&&sel.kind==='point'&&sel.name===n?' sel':'');d.innerHTML=`<span>${n}</span>`;
  if(done){const x=document.createElement('span');x.className='x';x.textContent='x';x.onclick=async e=>{e.stopPropagation();await del('point',n)};d.appendChild(x)}
  d.onclick=()=>{sel={kind:'point',name:n};list();diagram()};return d}));
 mk('Lines ('+S.lines.length+' clicks)',Object.keys(S.line_geom).map(n=>{const d=document.createElement('div');const c=S.lines.filter(l=>l.line===n).length;
  d.className='item'+(c?' done':'')+(sel&&sel.kind==='line'&&sel.name===n?' sel':'');d.innerHTML=`<span>${n}</span><span>${c||''}</span>`;
  d.onclick=()=>{sel={kind:'line',name:n};list();diagram()};return d}));}
async function refresh(r){if(r.error){err(r.error);return}S.points=r.points;S.lines=r.lines;clearFit();list();drawMarks()}
async function del(kind,name,index){await refresh(await api('/delete',{cam,kind,name,index}))}
function drawMarks(){const g=ov.getContext('2d');g.clearRect(0,0,ov.width,ov.height);if(!S)return;const k=1/sc();
 const dot=(o,lab,col)=>{g.strokeStyle=col;g.lineWidth=2;g.beginPath();g.arc(o.u*k,o.v*k,7,0,7);g.moveTo(o.u*k-11,o.v*k);g.lineTo(o.u*k+11,o.v*k);g.moveTo(o.u*k,o.v*k-11);g.lineTo(o.u*k,o.v*k+11);g.stroke();
  g.fillStyle=col;g.font='12px sans-serif';g.fillText(lab,o.u*k+9,o.v*k-9)};
 S.points.forEach(p=>dot(p,p.name,'#f44'));S.lines.forEach(l=>dot(l,l.line,'#4cf'));}
function pos(ev){const r=img.getBoundingClientRect();return{u:(ev.clientX-r.left)*sc(),v:(ev.clientY-r.top)*sc()}}
function nearest(p){let best=null,bd=14*sc();
 S.points.forEach(q=>{const d=Math.hypot(q.u-p.u,q.v-p.v);if(d<bd){bd=d;best={kind:'point',name:q.name}}});
 S.lines.forEach((q,i)=>{const d=Math.hypot(q.u-p.u,q.v-p.v);if(d<bd){bd=d;best={kind:'line',name:q.line,index:i}}});return best}
$('imgbox').onclick=async ev=>{if(!sel){err('select a point or line name first');return}
 const p=pos(ev);await refresh(await api('/click',{cam,frame:S.frame,kind:sel.kind,name:sel.name,u:p.u,v:p.v}));
 if(sel.kind==='point'){const i=S.key_points.findIndex(n=>n===sel.name);const nx=S.key_points.slice(i+1).find(n=>!nPts(n));
  if(nx){sel={kind:'point',name:nx};list();diagram()}}};
$('imgbox').oncontextmenu=async ev=>{ev.preventDefault();const n=nearest(pos(ev));if(n)await del(n.kind,n.name,n.index)};
$('imgbox').onmousemove=ev=>{const p=pos(ev),z=zoom.getContext('2d'),R=20;zoom.style.display='block';z.imageSmoothingEnabled=false;
 z.clearRect(0,0,240,240);z.drawImage(img,p.u-R,p.v-R,2*R,2*R,0,0,240,240);z.strokeStyle='#f0f';z.lineWidth=1;
 z.beginPath();z.moveTo(120,0);z.lineTo(120,240);z.moveTo(0,120);z.lineTo(240,120);z.stroke()};
$('imgbox').onmouseleave=()=>{zoom.style.display='none'};
function diagram(){const c=$('diag'),g=c.getContext('2d');g.clearRect(0,0,c.width,c.height);if(!S)return;
 const D=5.485,Lh=11.885,m=18,sx=(c.width-2*m)/(2*D),sz=(c.height-2*m)/(2*Lh);
 const X=x=>m+(D-x)*sx,Z=z=>m+(z+Lh)*sz;
 g.lineWidth=1.5;Object.entries(S.line_geom).forEach(([n,[a,b]])=>{const hl=sel&&sel.kind==='line'&&sel.name===n;
  g.strokeStyle=hl?'#ff0':'#fff';g.lineWidth=hl?4:1.5;g.beginPath();g.moveTo(X(a[0]),Z(a[1]));g.lineTo(X(b[0]),Z(b[1]));g.stroke()});
 g.lineWidth=1;g.strokeStyle='#8cf';g.beginPath();g.moveTo(X(-D),Z(0));g.lineTo(X(D),Z(0));g.stroke();
 g.fillStyle='#8cf';g.font='11px sans-serif';g.fillText('net',X(D)-20,Z(0)-3);
 g.fillStyle='#ccc';g.fillText('far baseline (Z -)',m,11);g.fillText('near baseline (Z +)',m,c.height-4);g.fillStyle='#fc6';g.fillText('left/right as seen from behind',m,c.height-30);g.fillText('the near baseline',m,c.height-18);
 if(sel&&sel.kind==='point'){const [x,z]=S.key_pts_xz[sel.name];g.fillStyle='#f33';g.strokeStyle='#ff0';g.lineWidth=2;
  g.beginPath();g.arc(X(x),Z(z),7,0,7);g.fill();g.stroke()}}
$('go').onclick=async()=>{const f=+$('frame').value;
 if(S.points.length+S.lines.length&&f!==S.frame&&!confirm('Changing the frame discards this camera\'s clicks. Continue?'))return;
 const r=await api('/setframe',{cam,frame:f});if(r.error){err(r.error);return}await load()};
$('cam').onchange=async()=>{cam=+$('cam').value;sel=null;await load()};
$('fit').onclick=async()=>{$('msg').className='';$('msg').textContent='fitting...';const r=await api('/fit',{cam});
 if(r.error){clearFit();err('Fit failed: '+r.error);return}
 S.cal=r;showFit(r);const fi=$('fitimg');fi.src='/overlay?cam='+cam+'&t='+Date.now();fi.style.display='block'};
(async()=>{for(let i=0;i<6;i++){const o=document.createElement('option');o.value=i;o.textContent=i;$('cam').appendChild(o)}await load()})();
</script></body></html>"""


def make_handler(take, calib):
  lock = threading.Lock()
  cache = {}  # cam -> [frame, points, lines]

  def state(cam):
    if cam not in cache:
      cache[cam] = list(load_clicks(calib / f"clicks_cam{cam}.json"))
    return cache[cam]

  def persist(cam):
    f, p, l = state(cam)
    save_clicks(calib / f"clicks_cam{cam}.json", f, p, l)

  def view(cam):
    f, p, l = state(cam)
    d = {"frame": f, "points": [vars(x) for x in p], "lines": [vars(x) for x in l]}
    cj = calib / f"cam{cam}.json"
    d["cal"] = None
    if cj.exists():
      c = load_calibration(cj)
      d["cal"] = {"rms_px": c.rms_px, "flags": c.flags, "k1": c.k1, "k2": c.k2}
    d["has_overlay"] = (calib / f"overlay_cam{cam}.png").exists()
    return d

  class H(BaseHTTPRequestHandler):
    def log_message(self, *args):
      pass

    def send(self, body, ctype, code=200):
      self.send_response(code)
      self.send_header("Content-Type", ctype)
      self.send_header("Content-Length", str(len(body)))
      self.end_headers()
      self.wfile.write(body)

    def js(self, obj, code=200):
      self.send(json.dumps(obj).encode(), "application/json", code)

    def do_GET(self):
      u = urlparse(self.path)
      q = {k: v[0] for k, v in parse_qs(u.query).items()}
      try:
        if u.path == "/":
          self.send(PAGE.encode(), "text/html; charset=utf-8")
        elif u.path == "/favicon.ico":
          self.send(b"", "text/plain", 204)
        elif u.path == "/state":
          cam = int(q.get("cam", 0))
          with lock:
            d = view(cam)
          d["key_points"] = sorted(court.KEY_POINTS)
          d["key_pts_xz"] = {k: list(v) for k, v in court.KEY_POINTS.items()}
          d["line_geom"] = {k: [list(a), list(b)] for k, (a, b) in court.LINES.items()}
          self.js(d)
        elif u.path == "/frame":
          img, _ = read_frame(take, int(q["cam"]), int(q.get("n", 0)))
          ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
          self.send(buf.tobytes(), "image/jpeg")
        elif u.path == "/overlay":
          p = calib / f"overlay_cam{int(q['cam'])}.png"
          if p.exists():
            self.send(p.read_bytes(), "image/png")
          else:
            self.send(b"", "text/plain", 404)
        else:
          self.send(b"", "text/plain", 404)
      except Exception as e:
        self.js({"error": f"{type(e).__name__}: {e}"}, 400)

    def do_POST(self):
      try:
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        cam = int(b["cam"])
        if cam not in CAMERAS:
          raise ValueError(f"bad camera {cam}")
        if self.path == "/click":
          kind, name = b["kind"], b["name"]
          with lock:
            st = state(cam)
            if int(b["frame"]) != st[0]:
              raise ValueError("frame mismatch; reload the page")
            u, v = float(b["u"]), float(b["v"])
            if kind == "point":
              if name not in court.KEY_POINTS:
                raise ValueError(f"unknown point {name}")
              st[1][:] = [p for p in st[1] if p.name != name] + [PointObs(name, u, v)]
            elif kind == "line":
              if name not in court.LINES:
                raise ValueError(f"unknown line {name}")
              st[2].append(LineObs(name, u, v))
            else:
              raise ValueError(f"bad kind {kind}")
            persist(cam)
            return self.js(view(cam))
        elif self.path == "/delete":
          with lock:
            st = state(cam)
            if b["kind"] == "point":
              st[1][:] = [p for p in st[1] if p.name != b["name"]]
            elif b.get("index") is not None:
              if 0 <= int(b["index"]) < len(st[2]):
                del st[2][int(b["index"])]
            else:  # remove the most recent click on that line
              idx = [i for i, l in enumerate(st[2]) if l.line == b["name"]]
              if idx:
                del st[2][idx[-1]]
            persist(cam)
            return self.js(view(cam))
        elif self.path == "/setframe":
          with lock:
            st = state(cam)
            f = int(b["frame"])
            if f != st[0]:
              st[:] = [f, [], []]
            persist(cam)
            return self.js(view(cam))
        elif self.path == "/fit":
          with lock:
            persist(cam)
            cal = fit_camera(take, calib, cam)
          return self.js({"rms_px": cal.rms_px, "flags": cal.flags, "k1": cal.k1, "k2": cal.k2})
        else:
          self.send(b"", "text/plain", 404)
      except Exception as e:  # never drop the connection; the page shows the message
        self.js({"error": str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}"})

  return H


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument("take", help="<date>/<time>")
  ap.add_argument("--port", type=int, default=8091)
  ap.add_argument("--fit-only", action="store_true")
  ap.add_argument("--check", action="store_true")
  ap.add_argument("--calib-dir", type=Path, default=None, help=argparse.SUPPRESS)
  a = ap.parse_args()
  take = ROOT / "recordings" / a.take
  calib = a.calib_dir or ROOT / "calibration" / a.take.split("/")[0]
  calib.mkdir(parents=True, exist_ok=True)

  if a.fit_only:
    for cam in CAMERAS:
      if not (calib / f"clicks_cam{cam}.json").exists():
        print(f"cam{cam}: no clicks")
        continue
      try:
        cal = fit_camera(take, calib, cam)
        print(f"cam{cam}: rms {cal.rms_px:.2f} px  flags {cal.flags}  "
              f"({len(cal.points)} points, {len(cal.lines)} line clicks)")
      except ValueError as e:
        print(f"cam{cam}: FAILED {e}")
  elif a.check:
    (take / "analysis").mkdir(exist_ok=True)
    for cam in CAMERAS:
      cj = calib / f"cam{cam}.json"
      if not cj.exists():
        print(f"cam{cam}: no calibration")
        continue
      frame, _, _ = load_clicks(calib / f"clicks_cam{cam}.json")
      img, _ = read_frame(take, cam, frame)
      out = take / "analysis" / f"overlay_cam{cam}.png"
      cv2.imwrite(str(out), draw_court_overlay(img, load_calibration(cj)))
      print(f"cam{cam}: wrote {out}")
  else:
    print(f"calibration dir {calib}\nopen http://localhost:{a.port}/", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(take, calib)).serve_forever()


if __name__ == "__main__":
  main()
