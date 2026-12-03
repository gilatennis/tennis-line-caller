"""Camera Pi discovery + health status.

Protocol (UDP, control port 6000): the central machine sends the ASCII
datagram ``discover`` as a broadcast (plus unicast to known IPs). Every Pi
running cameras_cpp replies, unicast to the sender, with one JSON object:

  {"type":"status","proto":1,"host":"pi-camera-1","ver":"e820454",
   "camera_id":1,"position":"NET_NEAR_LEFT","state":"idle","fps":0,
   "stream_dest":"192.168.18.46:5001","clock_synced":true,
   "clock_offset_us":0.1,"clock_source":"192.168.18.46",
   "wifi":[{"iface":"wlan0","dbm":-58,"conn":"Rumah-2.4G"}],
   "temp_c":43.5,"uptime_s":5120}

Pis without the new firmware don't reply; they are then checked with ping so
the operator can tell "Pi down" from "camera program not answering".

CLI:  python camera_status.py [--config ../system_config.dev.json] [--watch]
"""

import argparse
import json
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

CONTROL_PORT = 6000
DISCOVER_MSG = b"discover"

# Pre-recording thresholds (also used for the status view).
MAX_CLOCK_OFFSET_US = 2000.0
MIN_FPS = 55.0
MIN_WIFI_DBM = -70.0
MAX_TEMP_C = 75.0


@dataclass
class ExpectedCamera:
  """A camera as the central config describes it."""

  id: int
  position: str
  hostname: str
  ip: Optional[str] = None
  stream_port: Optional[int] = None


@dataclass
class Problem:
  severity: str  # "error" (can't record properly) | "warn"
  message: str
  fix: str


@dataclass
class CameraHealth:
  """Merged view of one camera: config + discovery reply + ping fallback."""

  hostname: str
  expected: Optional[ExpectedCamera]
  status: Optional[dict]  # JSON reply, None if it didn't answer
  addr: Optional[str]  # IP the reply came from (or config IP)
  pingable: Optional[bool] = None
  problems: List[Problem] = field(default_factory=list)

  @property
  def state(self) -> str:
    if self.status is None:
      return "offline" if not self.pingable else "no-service"
    if any(p.severity == "error" for p in self.problems):
      return "problem"
    if self.status.get("state") == "streaming":
      return "streaming"
    return "ready"

  def to_dict(self) -> dict:
    exp = self.expected
    return {
      "hostname": self.hostname,
      "id": exp.id if exp else (self.status or {}).get("camera_id"),
      "position": exp.position if exp else (self.status or {}).get("position"),
      "addr": self.addr,
      "state": self.state,
      "status": self.status,
      "pingable": self.pingable,
      "problems": [p.__dict__ for p in self.problems],
    }


# --------------------------------------------------------------------------
# Protocol
# --------------------------------------------------------------------------


def parse_reply(data: bytes) -> Optional[dict]:
  """Parse a status reply; None if it isn't one."""
  try:
    obj = json.loads(data.decode("utf-8"))
  except (UnicodeDecodeError, json.JSONDecodeError):
    return None
  if not isinstance(obj, dict) or obj.get("type") != "status" or not obj.get("host"):
    return None
  return obj


def discover(
  timeout: float = 1.0,
  port: int = CONTROL_PORT,
  unicast: Iterable[str] = (),
  broadcast: Iterable[str] = ("255.255.255.255",),
) -> Dict[str, Tuple[str, dict]]:
  """Send ``discover`` and collect replies for ``timeout`` seconds.

  Returns {hostname: (sender_ip, status)}.
  """
  sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
  sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
  sock.bind(("", 0))
  try:
    for addr in list(broadcast) + list(unicast):
      try:
        sock.sendto(DISCOVER_MSG, (addr, port))
      except OSError:
        pass  # e.g. no route to a stale config IP
    found: Dict[str, Tuple[str, dict]] = {}
    deadline = time.monotonic() + timeout
    while True:
      remaining = deadline - time.monotonic()
      if remaining <= 0:
        break
      sock.settimeout(remaining)
      try:
        data, (ip, _) = sock.recvfrom(4096)
      except socket.timeout:
        break
      status = parse_reply(data)
      if status is not None:
        found[status["host"]] = (ip, status)
    return found
  finally:
    sock.close()


def ping(ip: str) -> bool:
  try:
    r = subprocess.run(["ping", "-c", "1", "-W", "1", ip], capture_output=True, timeout=3)
    return r.returncode == 0
  except (subprocess.TimeoutExpired, OSError):
    return False


def local_ip_towards(ip: str) -> Optional[str]:
  """This machine's IP on the interface that routes to ``ip``."""
  s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
  try:
    s.connect((ip, 1))
    return s.getsockname()[0]
  except OSError:
    return None
  finally:
    s.close()


# --------------------------------------------------------------------------
# Health rules
# --------------------------------------------------------------------------


def best_wifi(status: dict) -> Optional[dict]:
  links = [w for w in status.get("wifi") or [] if w.get("dbm") not in (None, 0)]
  return max(links, key=lambda w: w["dbm"]) if links else None


def evaluate(h: CameraHealth, central_ip: Optional[str]) -> List[Problem]:
  """Problems for one camera, each with a one-line suggested fix."""
  p: List[Problem] = []
  host = h.hostname
  s = h.status
  if s is None:
    if h.pingable:
      p.append(Problem(
        "error", "Pi is online but the camera program did not answer",
        f"old firmware → redeploy; or check: ssh kevin@{h.addr} systemctl status tennis-camera",
      ))
    else:
      p.append(Problem("error", "not reachable", "check power and wifi (is the LED on?)"))
    return p

  exp = h.expected
  if exp is None:
    p.append(Problem("warn", "not in the camera config", f"add {host} to the config"))
  else:
    if s.get("camera_id") != exp.id or s.get("position") != exp.position:
      p.append(Problem(
        "error",
        f"Pi says id {s.get('camera_id')} {s.get('position')}, config says id {exp.id} {exp.position}",
        "redeploy so the Pi's camera.conf/config match",
      ))

  dest = s.get("stream_dest") or ""
  dest_ip = dest.rsplit(":", 1)[0] if dest else ""
  if central_ip and dest_ip and dest_ip != central_ip:
    p.append(Problem(
      "error", f"streams to {dest_ip}, not this machine ({central_ip})",
      "redeploy with this machine's IP as central_node.ip",
    ))

  synced = s.get("clock_synced")
  src = s.get("clock_source") or ""
  if synced is None:
    p.append(Problem("error", "clock state unknown (chrony not answering)", f"ssh kevin@{h.addr} chronyc tracking"))
  elif not synced:
    p.append(Problem(
      "error", "clock not synced",
      "start the processing program (it serves time on :4123) and wait ~30s",
    ))
  else:
    off = abs(s.get("clock_offset_us") or 0.0)
    if off > MAX_CLOCK_OFFSET_US:
      p.append(Problem("warn", f"clock offset {off / 1000:.1f} ms", "wait for chrony to settle"))
    if central_ip and src and src != central_ip:
      p.append(Problem(
        "warn", f"clock follows {src}, not this machine",
        "redeploy with this machine's IP as central_node.ip",
      ))

  if s.get("state") == "streaming":
    fps = s.get("fps")
    if fps is not None and fps < MIN_FPS:
      p.append(Problem("warn", f"low frame rate ({fps:.0f} fps)", "check wifi signal / CPU temperature"))

  w = best_wifi(s)
  if w and w["dbm"] < MIN_WIFI_DBM:
    p.append(Problem("warn", f"weak wifi ({w['dbm']:.0f} dBm on {w.get('conn') or w['iface']})", "move the router closer or use 5 GHz"))

  temp = s.get("temp_c")
  if temp is not None and temp > MAX_TEMP_C:
    p.append(Problem("warn", f"hot ({temp:.0f}°C)", "shade the enclosure"))
  return p


def evaluate_fleet(cams: List[CameraHealth]) -> None:
  """Cross-camera checks (version drift)."""
  versions = {c.status.get("ver") for c in cams if c.status}
  if len(versions) > 1:
    for c in cams:
      if c.status:
        c.problems.append(Problem(
          "warn", f"version {c.status.get('ver')} differs from others ({', '.join(sorted(map(str, versions)))})",
          "redeploy all cameras",
        ))


# --------------------------------------------------------------------------
# Collection
# --------------------------------------------------------------------------


def load_expected(config_path: str) -> List[ExpectedCamera]:
  with open(config_path) as f:
    cfg = json.load(f)
  return [
    ExpectedCamera(
      id=c["id"], position=c["position"], hostname=c["hostname"],
      ip=c.get("ip"), stream_port=c.get("stream_port"),
    )
    for c in cfg.get("cameras", [])
  ]


def collect(
  expected: List[ExpectedCamera],
  timeout: float = 1.0,
  port: int = CONTROL_PORT,
  replies: Optional[Dict[str, Tuple[str, dict]]] = None,
  pinger=ping,
) -> List[CameraHealth]:
  """One discovery pass, merged with the config and evaluated."""
  if replies is None:
    replies = discover(timeout=timeout, port=port, unicast=[e.ip for e in expected if e.ip])

  cams: List[CameraHealth] = []
  by_host = {e.hostname: e for e in expected}
  for e in sorted(expected, key=lambda e: e.id):
    ip, status = replies.get(e.hostname, (e.ip, None))
    cams.append(CameraHealth(e.hostname, e, status, ip))
  for host, (ip, status) in sorted(replies.items()):
    if host not in by_host:
      cams.append(CameraHealth(host, None, status, ip))

  silent = [c for c in cams if c.status is None and c.addr]
  if silent:
    with ThreadPoolExecutor(max_workers=len(silent)) as ex:
      for c, ok in zip(silent, ex.map(lambda c: pinger(c.addr), silent)):
        c.pingable = ok

  for c in cams:
    central_ip = local_ip_towards(c.addr) if c.addr else None
    c.problems = evaluate(c, central_ip)
  evaluate_fleet(cams)
  return cams


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def _fmt_link(s: dict) -> str:
  w = best_wifi(s)
  if not w:
    return "—"
  band = "5G" if w["iface"] != "wlan0" else "2.4G"
  return f"{w['dbm']:.0f}dBm {band}"


def _fmt_clock(s: dict) -> str:
  if s.get("clock_synced") is None:
    return "?"
  if not s["clock_synced"]:
    return "unsynced"
  return f"{s.get('clock_offset_us', 0) / 1000:+.2f}ms"


def format_table(cams: List[CameraHealth]) -> str:
  rows = [("CAM", "HOST", "POSITION", "ADDR", "LINK", "CLOCK", "FPS", "TEMP", "STATE")]
  for c in cams:
    d = c.to_dict()
    s = c.status or {}
    fps = s.get("fps")
    rows.append((
      str(d["id"] if d["id"] is not None else "?"),
      c.hostname,
      str(d["position"] or "?"),
      c.addr or "—",
      _fmt_link(s) if s else "—",
      _fmt_clock(s) if s else "—",
      f"{fps:.1f}" if s.get("state") == "streaming" and fps is not None else "—",
      f"{s['temp_c']:.0f}°C" if s.get("temp_c") is not None else "—",
      c.state,
    ))
  widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
  lines = ["  ".join(v.ljust(widths[i]) for i, v in enumerate(r)).rstrip() for r in rows]
  issues = [(c.hostname, p) for c in cams for p in c.problems]
  if issues:
    lines.append("")
    for host, p in issues:
      mark = "✗" if p.severity == "error" else "!"
      lines.append(f"{mark} {host}: {p.message} → {p.fix}")
  else:
    lines.append("\nAll cameras ready.")
  return "\n".join(lines)


def main() -> None:
  default_cfg = Path(__file__).resolve().parent.parent / "system_config.json"
  ap = argparse.ArgumentParser(description="Discover camera Pis and show their health")
  ap.add_argument("--config", default=str(default_cfg))
  ap.add_argument("--timeout", type=float, default=1.0)
  ap.add_argument("--watch", action="store_true", help="refresh every 2s")
  ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
  args = ap.parse_args()

  expected = load_expected(args.config)
  while True:
    cams = collect(expected, timeout=args.timeout)
    out = json.dumps([c.to_dict() for c in cams], indent=2) if args.json else format_table(cams)
    if args.watch:
      print("\033[2J\033[H" + time.strftime("%H:%M:%S") + "\n" + out, flush=True)
      time.sleep(max(0.0, 2.0 - args.timeout))
    else:
      print(out)
      break


if __name__ == "__main__":
  main()
