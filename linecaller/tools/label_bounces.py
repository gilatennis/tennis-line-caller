"""Local web tool to label candidate bounces from find_bounces.py.

For each event it shows, per camera that saw it, a strip of frames around the
bounce (fixed crop centred on the detected bounce point) plus a small context
frame. You mark the event and can click the exact bounce frame per camera.

  I  in        O  out        N  not a bounce (hit / false)      U  unsure
  <- / ->  previous / next      Space  next unlabelled      click tile = bounce frame

Labels are saved on every change to recordings/<take>/analysis/labels.csv.
The first run extracts the strips into analysis/label_cache/ (one pass per video).

Usage: python label_bounces.py <date>/<time> [--port 8090]
"""
import argparse
import csv
import json
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from linecaller.paths import REPO_ROOT as ROOT
HALF = 5          # frames either side of the bounce
CROP = 110        # half-size of the crop around the bounce point
CTX_W = 480
FIELDS = ["event", "rally", "frame", "label", "bounce_frames", "note", "labelled_at"]


def seen_cams(row, cams):
  return [c for c in cams if pd.notna(row.get(f"f_cam{c}")) and row.get(f"f_cam{c}") != ""]


def extract(take, b, cams, cache):
  """One sequential pass per video; writes strip_<event>_<cam>.jpg and ctx_<event>_<cam>.jpg."""
  cache.mkdir(parents=True, exist_ok=True)
  for c in cams:
    jobs = defaultdict(list)  # frame -> [(event, x, y, centre_frame)]
    for _, r in b.iterrows():
      if c not in seen_cams(r, cams):
        continue
      if (cache / f"strip_{r.event}_{c}.jpg").exists():
        continue
      fc = int(r[f"f_cam{c}"])
      x, y = map(float, r[f"xy_cam{c}"].split(";"))
      for f in range(fc - HALF, fc + HALF + 1):
        jobs[f].append((int(r.event), x, y, fc))
    if not jobs:
      continue
    print(f"extracting cam{c}: {len({j[0] for v in jobs.values() for j in v})} events", flush=True)
    tiles = defaultdict(dict)
    cap = cv2.VideoCapture(str(next(take.glob(f"camera_{c}_*.mp4"))))
    last, idx = max(jobs), 0
    while idx <= last:
      ok, img = cap.read()
      if not ok:
        break
      for ev, x, y, fc in jobs.get(idx, ()):
        h, w = img.shape[:2]
        x0 = int(np.clip(x - CROP, 0, w - 2 * CROP))
        y0 = int(np.clip(y - CROP, 0, h - 2 * CROP))
        tiles[ev][idx] = img[y0:y0 + 2 * CROP, x0:x0 + 2 * CROP].copy()
        if idx == fc:
          ctx = img.copy()
          cv2.circle(ctx, (int(x), int(y)), 22, (0, 0, 255), 3)
          cv2.rectangle(ctx, (x0, y0), (x0 + 2 * CROP, y0 + 2 * CROP), (0, 255, 255), 2)
          ctx = cv2.resize(ctx, (CTX_W, int(h * CTX_W / w)))
          cv2.imwrite(str(cache / f"ctx_{ev}_{c}.jpg"), ctx, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if idx == fc + HALF:  # strip complete
          row = [tiles[ev].get(f, np.zeros((2 * CROP, 2 * CROP, 3), np.uint8))
                 for f in range(fc - HALF, fc + HALF + 1)]
          cv2.imwrite(str(cache / f"strip_{ev}_{c}.jpg"), np.hstack(row), [cv2.IMWRITE_JPEG_QUALITY, 88])
          del tiles[ev]
      idx += 1


def load_labels(path):
  if not path.exists():
    return {}
  with open(path) as f:
    return {int(r["event"]): r for r in csv.DictReader(f)}


def save_labels(path, labels):
  tmp = path.with_suffix(".tmp")
  with open(tmp, "w", newline="") as f:
    w = csv.DictWriter(f, FIELDS)
    w.writeheader()
    for k in sorted(labels):
      w.writerow({k2: labels[k].get(k2, "") for k2 in FIELDS})
  tmp.replace(path)


PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Bounce labels</title>
<style>
body{background:#111;color:#ddd;font:14px system-ui,sans-serif;margin:0;padding:12px 16px}
#bar{display:flex;gap:18px;align-items:baseline;flex-wrap:wrap}
#bar b{color:#fff;font-size:18px}.lab{padding:2px 10px;border-radius:4px;font-weight:600}
.in{background:#1b5e20}.out{background:#b71c1c}.not{background:#555}.unsure{background:#8d6e00}.none{background:#222;border:1px solid #444}
.cam{margin:14px 0;display:flex;gap:12px;align-items:flex-start}
.cam .meta{width:70px;flex:none;color:#aaa}.strip{position:relative;cursor:crosshair;line-height:0;flex:1;min-width:0}
.strip img{width:100%;display:block}
.mark{position:absolute;top:0;height:100%;box-sizing:border-box;pointer-events:none}
.auto{border:2px dashed #fd0}.user{border:3px solid #0f0}
.ctx{width:260px;flex:none}#help{color:#888;margin-top:10px}input{background:#222;color:#ddd;border:1px solid #444;width:420px;padding:3px}
#zoom{position:fixed;right:16px;bottom:16px;width:360px;height:360px;border:2px solid #fd0;background-repeat:no-repeat;display:none;image-rendering:pixelated}
#prog{width:300px;height:8px;background:#333;display:inline-block;vertical-align:middle}#prog div{height:8px;background:#4caf50}
</style></head><body>
<div id="bar"><b id="title"></b><span id="info"></span><span id="cur" class="lab none">unlabelled</span>
<span><span id="prog"><div></div></span> <span id="count"></span></span></div>
<div id="cams"></div><div id="zoom"></div>
<div>note: <input id="note" placeholder="optional (press Enter to save)"></div>
<div id="help">I in · O out · N not a bounce · U unsure · ←/→ prev/next · Space next unlabelled · hover a tile to zoom, click it = exact bounce frame for that camera (click again to clear). Yellow dashed = detected frame, green = yours.</div>
<script>
const HALF=%HALF%;let E=[],L={},i=0;
async function init(){E=await (await fetch('/events')).json();L=await (await fetch('/labels')).json();
 const first=E.findIndex(e=>!L[e.event]);i=first<0?0:first;draw();}
function bf(ev){const s=(L[ev.event]||{}).bounce_frames||'';const m={};s.split(' ').filter(Boolean).forEach(p=>{const[c,f]=p.split(':');m[c]=+f});return m}
function draw(){const e=E[i],l=L[e.event]||{},m=bf(e);
 document.getElementById('title').textContent=`event ${e.event} / ${E.length}`;
 document.getElementById('info').textContent=`rally ${e.rally} · frame ${e.frame} · t=${e.t_s}s · cams ${e.cams}`;
 const c=document.getElementById('cur');c.textContent=l.label||'unlabelled';c.className='lab '+(l.label||'none');
 document.getElementById('note').value=l.note||'';
 const n=Object.values(L).filter(x=>x.label).length;document.getElementById('count').textContent=`${n} labelled`;
 document.querySelector('#prog div').style.width=(100*n/E.length)+'%';
 const box=document.getElementById('cams');box.innerHTML='';
 e.seen.forEach(cam=>{const fc=e['f_cam'+cam];const d=document.createElement('div');d.className='cam';
  d.innerHTML=`<div class="meta">cam${cam}<br>f${fc}${m[cam]!=null?'<br><span style="color:#0f0">→ f'+m[cam]+'</span>':''}</div>
  <img class="ctx" src="/img/ctx_${e.event}_${cam}.jpg"><div class="strip"><img src="/img/strip_${e.event}_${cam}.jpg"></div>`;
  const st=d.querySelector('.strip'),im=st.querySelector('img');
  im.onload=()=>{const w=im.width/(2*HALF+1);
   const add=(k,cls)=>{const s=document.createElement('div');s.className='mark '+cls;s.style.left=(k*w)+'px';s.style.width=w+'px';st.appendChild(s)};
   add(HALF,'auto');if(m[cam]!=null)add(m[cam]-fc+HALF,'user');};
  const z=document.getElementById('zoom');
  st.onmousemove=ev=>{const n=2*HALF+1,k=Math.min(n-1,Math.floor(ev.offsetX/(im.width/n)));
   z.style.display='block';z.style.backgroundImage=`url(${im.src})`;z.style.backgroundSize=`${n*360}px 360px`;
   z.style.backgroundPosition=`${-k*360}px 0`;};
  st.onmouseleave=()=>{z.style.display='none'};
  st.onclick=ev=>{const w=im.width/(2*HALF+1);const k=Math.floor(ev.offsetX/w);const f=fc-HALF+k;
   if(m[cam]===f)delete m[cam];else m[cam]=f;
   save({bounce_frames:Object.entries(m).map(([c,f])=>c+':'+f).join(' ')});};
  box.appendChild(d);});}
async function save(patch){const e=E[i];L[e.event]=Object.assign({event:e.event,rally:e.rally,frame:e.frame},L[e.event]||{},patch);
 await fetch('/label',{method:'POST',body:JSON.stringify(L[e.event])});draw();}
function go(k){i=Math.max(0,Math.min(E.length-1,k));draw();}
document.getElementById('note').addEventListener('keydown',ev=>{ev.stopPropagation();if(ev.key==='Enter'){save({note:ev.target.value});ev.target.blur();}});
document.addEventListener('keydown',async ev=>{const k=ev.key.toLowerCase();
 const map={i:'in',o:'out',n:'not',u:'unsure'};
 if(map[k]){await save({label:map[k]});go(i+1);}
 else if(ev.key==='ArrowRight')go(i+1);else if(ev.key==='ArrowLeft')go(i-1);
 else if(ev.key===' '){ev.preventDefault();for(let j=1;j<=E.length;j++){const t=(i+j)%E.length;if(!(L[E[t].event]||{}).label){go(t);return}}}});
init();
</script></body></html>"""


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument("take")
  ap.add_argument("--port", type=int, default=8090)
  a = ap.parse_args()
  take = ROOT / "recordings" / a.take
  ana = take / "analysis"
  cache = ana / "label_cache"
  b = pd.read_csv(ana / "bounces.csv", dtype=str, keep_default_na=False)
  b["event"] = b.event.astype(int)
  cams = sorted(int(c[5:]) for c in b.columns if c.startswith("f_cam"))
  for c in cams:
    b[f"f_cam{c}"] = b[f"f_cam{c}"].apply(lambda v: str(int(float(v))) if v else "")
  extract(take, b, cams, cache)

  events = []
  for _, r in b.iterrows():
    d = {k: r[k] for k in ("event", "rally", "frame", "t_s", "cams")}
    d["event"] = int(d["event"])
    d["seen"] = seen_cams(r, cams)
    for c in d["seen"]:
      d[f"f_cam{c}"] = int(r[f"f_cam{c}"])
    events.append(d)
  lpath = ana / "labels.csv"
  labels = load_labels(lpath)
  page = PAGE.replace("%HALF%", str(HALF)).encode()

  class H(BaseHTTPRequestHandler):
    def log_message(self, *args):
      pass

    def send(self, body, ctype, code=200):
      self.send_response(code)
      self.send_header("Content-Type", ctype)
      self.send_header("Content-Length", str(len(body)))
      self.end_headers()
      self.wfile.write(body)

    def do_GET(self):
      if self.path == "/":
        self.send(page, "text/html; charset=utf-8")
      elif self.path == "/events":
        self.send(json.dumps(events).encode(), "application/json")
      elif self.path == "/labels":
        self.send(json.dumps({str(k): v for k, v in labels.items()}).encode(), "application/json")
      elif self.path == "/favicon.ico":
        self.send(b"", "text/plain", 204)
      elif self.path.startswith("/img/"):
        p = cache / Path(self.path[5:]).name
        if p.exists():
          self.send(p.read_bytes(), "image/jpeg")
        else:
          self.send(b"", "text/plain", 404)
      else:
        self.send(b"", "text/plain", 404)

    def do_POST(self):
      if self.path != "/label":
        return self.send(b"", "text/plain", 404)
      rec = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
      rec["labelled_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
      labels[int(rec["event"])] = {k: str(rec.get(k, "")) for k in FIELDS}
      save_labels(lpath, labels)
      self.send(b"ok", "text/plain")

  print(f"{len(events)} events, {sum(1 for v in labels.values() if v.get('label'))} already labelled "
        f"-> {lpath}\nopen http://localhost:{a.port}/", flush=True)
  ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()


if __name__ == "__main__":
  main()
