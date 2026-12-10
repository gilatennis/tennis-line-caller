"""Operator status web page for the camera Pis.

Serves a phone-friendly page that refreshes every 2s from a background
discovery loop (see camera_status.py).

  python status_server.py --config ../cameras.json [--port 8080]

Then open http://<this machine>:8080 on a laptop or phone on the same network.
"""

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List, Optional

from linecaller.live import camera_status as cs
from linecaller.paths import CAMERAS_JSON

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cameras</title>
<style>
  body { font: 15px/1.4 system-ui, sans-serif; margin: 0; background: #f6f7f9; color: #1d2330; }
  header { padding: 12px 16px; background: #1d2330; color: #fff; display: flex; justify-content: space-between; align-items: baseline; }
  header h1 { font-size: 17px; margin: 0; }
  #summary { font-size: 14px; opacity: .85; }
  main { padding: 12px; display: grid; gap: 10px; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); }
  .card { background: #fff; border-radius: 8px; padding: 12px 14px; border-left: 6px solid #9aa3b2; box-shadow: 0 1px 2px #0001; }
  .card.ready, .card.streaming { border-left-color: #2f9e55; }
  .card.problem, .card.no-service, .card.offline { border-left-color: #d64545; }
  .top { display: flex; justify-content: space-between; align-items: baseline; }
  .name { font-weight: 600; }
  .state { font-size: 13px; font-weight: 600; text-transform: uppercase; }
  .ready .state, .streaming .state { color: #2f9e55; }
  .problem .state, .no-service .state, .offline .state { color: #d64545; }
  .meta { color: #5b6475; font-size: 13px; margin: 2px 0 8px; }
  dl { display: grid; grid-template-columns: auto 1fr; gap: 2px 12px; margin: 0; font-size: 14px; }
  dt { color: #5b6475; }
  dd { margin: 0; font-variant-numeric: tabular-nums; }
  ul { margin: 8px 0 0; padding-left: 18px; font-size: 14px; }
  li.error { color: #b02a2a; }
  li.warn { color: #8a5a00; }
  .fix { color: #5b6475; display: block; }
</style></head>
<body>
<header><h1>Cameras</h1><span id="summary">searching…</span></header>
<main id="cams"></main>
<script>
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function link(s) {
  const w = (s.wifi || []).filter(w => w.dbm).sort((a, b) => b.dbm - a.dbm)[0];
  if (!w) return "—";
  return `${w.dbm} dBm · ${(w.iface === "wlan_5g" || w.iface === "wlan1") ? "5 GHz" : "2.4 GHz"} · ${esc(w.conn)}`;
}
function clock(s) {
  if (s.clock_synced == null) return "unknown";
  if (!s.clock_synced) return "not synced";
  return `${(s.clock_offset_us / 1000).toFixed(2)} ms · ${esc(s.clock_source)}`;
}
function card(c) {
  const s = c.status;
  let body = "";
  if (s) {
    const fps = s.state === "streaming" && s.fps != null ? s.fps.toFixed(1) : "—";
    body = `<dl>
      <dt>Wifi</dt><dd>${link(s)}</dd>
      <dt>Clock</dt><dd>${clock(s)}</dd>
      <dt>FPS</dt><dd>${fps}</dd>
      <dt>Temp</dt><dd>${s.temp_c != null ? s.temp_c.toFixed(0) + " °C" : "—"}</dd>
      <dt>Version</dt><dd>${esc(s.ver)}</dd>
      <dt>Uptime</dt><dd>${s.uptime_s != null ? Math.floor(s.uptime_s / 60) + " min" : "—"}</dd>
    </dl>`;
  }
  const probs = c.problems.map(p =>
    `<li class="${p.severity}">${esc(p.message)}<span class="fix">→ ${esc(p.fix)}</span></li>`).join("");
  return `<div class="card ${c.state}">
    <div class="top"><span class="name">${c.id ?? "?"} · ${esc(c.position || "unassigned")}</span>
    <span class="state">${esc(c.state.replace("-", " "))}</span></div>
    <div class="meta">${esc(c.hostname)} · ${esc(c.addr || "no address")}</div>
    ${body}${probs ? `<ul>${probs}</ul>` : ""}</div>`;
}
async function refresh() {
  try {
    const r = await fetch("api/status");
    const d = await r.json();
    const ok = d.cameras.filter(c => c.state === "ready" || c.state === "streaming").length;
    document.getElementById("summary").textContent =
      `${ok}/${d.cameras.length} ready · ` + (d.paused ? "checks paused while streaming" :
      new Date(d.updated * 1000).toLocaleTimeString());
    document.getElementById("cams").innerHTML = d.cameras.map(card).join("");
  } catch (e) {
    document.getElementById("summary").textContent = "lost connection to the central machine";
  }
}
refresh(); setInterval(refresh, 2000);
</script></body></html>
"""


class StatusMonitor:
    """Background discovery loop; keeps the latest snapshot."""

    def __init__(self, expected: List[cs.ExpectedCamera], interval: float = 2.0, timeout: float = 1.0):
        self.expected = expected
        self.interval = interval
        self.timeout = timeout
        self._lock = threading.Lock()
        self._snapshot: dict = {"updated": 0, "cameras": []}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def poll_once(self) -> None:
        cams = cs.collect(self.expected, timeout=self.timeout)
        snap = {"updated": time.time(), "cameras": [c.to_dict() for c in cams]}
        with self._lock:
            self._snapshot = snap

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot

    def _loop(self) -> None:
        while not self._stop.is_set():
            start = time.monotonic()
            try:
                self.poll_once()
            except Exception as e:  # keep serving the last snapshot
                print(f"status poll failed: {e}")
            self._stop.wait(max(0.0, self.interval - (time.monotonic() - start)))

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)


def make_handler(source):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path in ("/", "/index.html"):
                body, ctype = PAGE.encode(), "text/html; charset=utf-8"
            elif self.path == "/api/status":
                body, ctype = json.dumps(source.snapshot()).encode(), "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def serve(source, host: str = "0.0.0.0", port: int = 8080) -> ThreadingHTTPServer:
    """Serve the page in a background thread. ``source.snapshot()`` must return
    {"updated": epoch_s, "cameras": [CameraHealth.to_dict(), ...]}."""
    server = ThreadingHTTPServer((host, port), make_handler(source))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> None:
    default_cfg = CAMERAS_JSON
    ap = argparse.ArgumentParser(description="Camera status web page")
    ap.add_argument("--config", default=str(default_cfg))
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    monitor = StatusMonitor(cs.load_expected(args.config))
    monitor.start()
    server = serve(monitor, port=args.port)
    print(f"Camera status page: http://0.0.0.0:{args.port}  (Ctrl-C to stop)")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        server.shutdown()
        monitor.stop()


if __name__ == "__main__":
    main()
