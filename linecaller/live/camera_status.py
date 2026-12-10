"""Camera Pi discovery + health status.

Protocol (UDP, control port 6000): the central machine sends the ASCII
datagram ``discover`` as a broadcast (plus unicast to known IPs). Every Pi
running cameras_cpp replies, unicast to the sender, with one JSON object:

  {"type":"status","proto":2,"host":"pi-camera-1","ver":"e820454",
   "camera_id":1,"position":"NET_NEAR_LEFT","state":"idle","sensor":"ok","fps":0,
   "stream_dest":"192.168.18.46:5001","clock_synced":true,
   "clock_offset_us":0.1,"clock_source":"192.168.18.46",
   "wifi":[{"iface":"wlan0","dbm":-58,"conn":"Rumah-2.4G"}],
   "temp_c":43.5,"uptime_s":5120}

``discover sync`` gets the same reply and also makes the Pi's clock follow the
sender's SNTP server (port 4123). Only the processing program, which serves
time, sends it; this CLI and the standalone status page send plain
``discover`` so they never move the clocks.

proto 2 Pis stream to whoever sent ``play`` (``stream_dest`` is empty until the
first play). proto 1 Pis stream to a fixed, deployed IP.

Pis without the new firmware don't reply; they are then checked with ping so
the operator can tell "Pi down" from "camera program not answering".

CLI:  python camera_status.py [--config ../cameras.json] [--watch]
"""

import argparse
import json
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from linecaller.paths import CAMERAS_JSON

CONTROL_PORT = 6000
DISCOVER_MSG = b"discover"
DISCOVER_SYNC_MSG = b"discover sync"

# Pre-recording thresholds (also used for the status view).
MAX_CLOCK_OFFSET_US = 2000.0
MIN_FPS = 55.0
MIN_WIFI_DBM = -70.0
MAX_TEMP_C = 75.0


@dataclass
class ExpectedCamera:
    """A camera as cameras.json describes it."""

    id: int
    position: str
    hostname: str
    ips: List[str] = field(default_factory=list)  # static-address hints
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
    addr: Optional[str]  # IP the reply came from (or a pingable/first hint)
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
    claim_clock: bool = False,
) -> Dict[str, Tuple[str, dict]]:
    """Send ``discover`` (``discover sync`` if claim_clock) and collect replies
    for ``timeout`` seconds.

    Returns {hostname: (sender_ip, status)}.
    """
    msg = DISCOVER_SYNC_MSG if claim_clock else DISCOVER_MSG
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("", 0))
    try:
        for addr in list(broadcast) + list(unicast):
            try:
                sock.sendto(msg, (addr, port))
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


FIVE_GHZ_IFACES = ("wlan_5g", "wlan1")


def best_wifi(status: dict) -> Optional[dict]:
    """The link that carries the stream: a connected 5 GHz link wins (its route
    metric is lower, see pi-wifi-setup.md), else the strongest one."""
    links = [w for w in status.get("wifi") or [] if w.get("dbm") not in (None, 0)]
    five = [w for w in links if w.get("iface") in FIVE_GHZ_IFACES and w.get("conn")]
    if five:
        return five[0]
    return max(links, key=lambda w: w["dbm"]) if links else None


def evaluate(h: CameraHealth, central_ip: Optional[str]) -> List[Problem]:
    """Problems for one camera, each with a one-line suggested fix."""
    p: List[Problem] = []
    host = h.hostname
    s = h.status
    if s is None:
        if h.pingable:
            p.append(
                Problem(
                    "error",
                    "Pi is online but the camera program did not answer",
                    f"old firmware → redeploy; or check: ssh kevin@{h.addr} systemctl status tennis-camera",
                )
            )
        else:
            p.append(Problem("error", "not reachable", "check power and wifi (is the LED on?)"))
        return p

    proto = s.get("proto") or 1
    if s.get("sensor") == "missing":
        p.append(
            Problem(
                "error",
                f"camera sensor not detected ({s.get('sensor_error') or 'no camera'})",
                "power off, reseat the ribbon cable (then swap cable/sensor), power on",
            )
        )

    exp = h.expected
    if exp is None:
        p.append(Problem("warn", "not in the camera config", f"add {host} to cameras.json and redeploy"))
    elif s.get("camera_id") == -1:
        p.append(
            Problem(
                "error",
                "Pi doesn't know its camera id (its cameras.json lacks this host)",
                "redeploy (copies cameras.json)",
            )
        )
    elif s.get("camera_id") != exp.id or s.get("position") != exp.position:
        p.append(
            Problem(
                "error",
                f"Pi says id {s.get('camera_id')} {s.get('position')}, config says id {exp.id} {exp.position}",
                "redeploy so the Pi's cameras.json matches",
            )
        )

    dest = s.get("stream_dest") or ""
    dest_ip = dest.rsplit(":", 1)[0] if dest else ""
    if central_ip and dest_ip and dest_ip != central_ip:
        if proto < 2:
            p.append(
                Problem(
                    "error",
                    f"streams to {dest_ip}, not this machine ({central_ip})",
                    "redeploy (new firmware streams to whoever presses play)",
                )
            )
        elif s.get("state") == "streaming":
            p.append(
                Problem(
                    "error",
                    f"streaming to another machine ({dest_ip})",
                    "stop it there, or press play here to take the stream over",
                )
            )

    synced = s.get("clock_synced")
    src = s.get("clock_source") or ""
    if synced is None:
        p.append(Problem("error", "clock state unknown (chrony not answering)", f"ssh kevin@{h.addr} chronyc tracking"))
    elif not synced:
        fix = "start the processing program (it serves time on :4123) and wait ~30s"
        if not src:
            fix = "no time server yet: start the processing program, it claims the clocks"
        p.append(Problem("error", "clock not synced", fix))
    else:
        off = abs(s.get("clock_offset_us") or 0.0)
        if off > MAX_CLOCK_OFFSET_US:
            p.append(Problem("warn", f"clock offset {off / 1000:.1f} ms", "wait for chrony to settle"))
        if central_ip and src and src != central_ip:
            p.append(
                Problem(
                    "warn",
                    f"clock follows {src}, not this machine",
                    "start the processing program here (it claims the clocks)"
                    if proto >= 2
                    else "redeploy (new firmware follows the processing program's clock)",
                )
            )

    if s.get("state") == "streaming":
        fps = s.get("fps")
        if fps is not None and fps < MIN_FPS:
            p.append(Problem("warn", f"low frame rate ({fps:.0f} fps)", "check wifi signal / CPU temperature"))

    w = best_wifi(s)
    if w and w["dbm"] < MIN_WIFI_DBM:
        p.append(
            Problem(
                "warn",
                f"weak wifi ({w['dbm']:.0f} dBm on {w.get('conn') or w['iface']})",
                "move the router closer or use 5 GHz",
            )
        )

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
                c.problems.append(
                    Problem(
                        "warn",
                        f"version {c.status.get('ver')} differs from others ({', '.join(sorted(map(str, versions)))})",
                        "redeploy all cameras",
                    )
                )


# --------------------------------------------------------------------------
# Collection
# --------------------------------------------------------------------------


def parse_expected(cfg: dict) -> List[ExpectedCamera]:
    """Cameras from cameras.json (``ips`` list) or a legacy system_config
    (single ``ip``)."""
    cams = []
    for c in cfg.get("cameras", []):
        ips = list(c.get("ips") or ([c["ip"]] if c.get("ip") else []))
        cams.append(
            ExpectedCamera(
                id=c["id"],
                position=c["position"],
                hostname=c["hostname"],
                ips=ips,
                stream_port=c.get("stream_port"),
            )
        )
    return cams


def load_expected(config_path: str) -> List[ExpectedCamera]:
    with open(config_path) as f:
        return parse_expected(json.load(f))


def collect(
    expected: List[ExpectedCamera],
    timeout: float = 1.0,
    port: int = CONTROL_PORT,
    replies: Optional[Dict[str, Tuple[str, dict]]] = None,
    pinger=ping,
    claim_clock: bool = False,
) -> List[CameraHealth]:
    """One discovery pass, merged with the config and evaluated.

    claim_clock: send ``discover sync`` (only the processing program, which
    serves SNTP, should).
    """
    if replies is None:
        hints = [ip for e in expected for ip in e.ips]
        replies = discover(timeout=timeout, port=port, unicast=hints, claim_clock=claim_clock)

    cams: List[CameraHealth] = []
    by_host = {e.hostname: e for e in expected}
    for e in sorted(expected, key=lambda e: e.id):
        if e.hostname in replies:
            ip, status = replies[e.hostname]
        else:
            ip, status = (e.ips[0] if e.ips else None), None
        cams.append(CameraHealth(e.hostname, e, status, ip))
    for host, (ip, status) in sorted(replies.items()):
        if host not in by_host:
            cams.append(CameraHealth(host, None, status, ip))

    # Silent Pis: ping every address hint; the first that answers becomes addr.
    silent = [(c, ip) for c in cams if c.status is None and c.expected for ip in c.expected.ips]
    if silent:
        with ThreadPoolExecutor(max_workers=min(32, len(silent))) as ex:
            results = list(ex.map(lambda t: pinger(t[1]), silent))
        for c in {id(c): c for c, _ in silent}.values():
            ok_ips = [ip for (cc, ip), ok in zip(silent, results) if cc is c and ok]
            c.pingable = bool(ok_ips)
            if ok_ips:
                c.addr = ok_ips[0]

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
    band = "5G" if w["iface"] in FIVE_GHZ_IFACES else "2.4G"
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
        rows.append(
            (
                str(d["id"] if d["id"] is not None else "?"),
                c.hostname,
                str(d["position"] or "?"),
                c.addr or "—",
                _fmt_link(s) if s else "—",
                _fmt_clock(s) if s else "—",
                f"{fps:.1f}" if s.get("state") == "streaming" and fps is not None else "—",
                f"{s['temp_c']:.0f}°C" if s.get("temp_c") is not None else "—",
                c.state,
            )
        )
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
    default_cfg = CAMERAS_JSON
    ap = argparse.ArgumentParser(description="Discover camera Pis and show their health")
    ap.add_argument("--config", default=str(default_cfg))
    ap.add_argument("--timeout", type=float, default=1.0)
    ap.add_argument("--watch", action="store_true", help="refresh every 2s")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    ap.add_argument(
        "--claim-clock", action="store_true", help="send 'discover sync': Pis follow this machine's SNTP server (:4123)"
    )
    args = ap.parse_args()

    expected = load_expected(args.config)
    while True:
        cams = collect(expected, timeout=args.timeout, claim_clock=args.claim_clock)
        out = json.dumps([c.to_dict() for c in cams], indent=2) if args.json else format_table(cams)
        if args.watch:
            print("\033[2J\033[H" + time.strftime("%H:%M:%S") + "\n" + out, flush=True)
            time.sleep(max(0.0, 2.0 - args.timeout))
        else:
            print(out)
            break


if __name__ == "__main__":
    main()
