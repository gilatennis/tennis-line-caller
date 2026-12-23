"""Fake Pis: play one court half's cameras on loopback, streaming a converted take.

  python -m linecaller.tools.fake_pis <date>/<time> --half near|far

Each camera of the half gets a FakePi on 127.0.0.<10 + id>: it answers
"discover" / "discover sync" like cameras_cpp and, on "play", streams
<take>/fake60/camera_<id>_<pos>.h264 (made by make_fake60) over RTP to the
sender of "play", one access unit every 1/60 s with a capture-time SEI. All
fakes share one start time T0, so frame k of every camera carries the same
capture_ns = T0 + k * 10**9 // 60, like synced Pis.

Writes cameras.fake.json (repo root) for the app (LINEAPP_RIG_FILE / --config):
every camera points at its loopback address and is renamed "fake-<hostname>",
so real Pis that answer the broadcast never match. Once T0 is fixed (the first
"play"), writes <take>/fake60/run_<half>_<T0>.json = {"t0_ns", "half", "cameras"},
one per run, so check_fake_live can still check earlier runs.
Like a real camera, a fake that got "stop" plays again on the next "play", from the
start of its file and with a new T0 (the app's Cameras page plays the cameras too).
Exits when every fake has reached the end of its file, or on Ctrl-C.
Linux only as is: 127.0.0.x aliases need no setup there.
"""

import argparse
import json
import socket
import threading
import time
from pathlib import Path

import av

from linecaller.core.rig import load_rig
from linecaller.live.rtp_sender import RtpH264Sender
from linecaller.paths import CAMERAS_JSON, RECORDINGS, REPO_ROOT

FPS = 60
START_DELAY_SLOTS = 6  # 100 ms at 60 fps


def fake_rig(rig: dict) -> dict:
    """cameras.json content with each camera on 127.0.0.<10 + id> and named fake-<hostname>."""
    out = dict(rig)
    out["cameras"] = [
        {**c, "ips": [f"127.0.0.{10 + int(c['id'])}"], "hostname": "fake-" + c["hostname"]}
        for c in rig["cameras"]
    ]
    return out


class StartClock:
    """Shared stream start time T0 (realtime ns), fixed by the first t0() call until every fake was stopped."""

    def __init__(self):
        self._lock = threading.Lock()
        self._t0 = None
        self._playing = 0

    def join(self) -> int:
        """A fake starts playing: the T0 it shares with the others."""
        with self._lock:
            self._playing += 1
        return self.t0()

    def leave(self, stopped: bool) -> None:
        """A fake ended; after a 'stop' of the last one, the next play gets a new T0."""
        with self._lock:
            self._playing -= 1
            if stopped and self._playing == 0:
                self._t0 = None

    def t0(self) -> int:
        with self._lock:
            if self._t0 is None:
                slot = -(-time.time_ns() * FPS // 10**9)  # next 1/60 s boundary
                self._t0 = (slot + START_DELAY_SLOTS) * 10**9 // FPS
            return self._t0

    @property
    def fixed(self):
        """T0 if fixed already, else None (does not fix it)."""
        with self._lock:
            return self._t0


def write_run(take: Path, t0_ns: int, half: str, cameras: list) -> Path:
    """Save one run's start time beside the converted files; never replaces another run's."""
    path = Path(take) / "fake60" / f"run_{half}_{t0_ns}.json"
    path.write_text(json.dumps({"t0_ns": t0_ns, "half": half, "cameras": cameras}, indent=2) + "\n")
    return path


class FakePi:
    """One camera Pi: control port on addr, streams h264 to whoever sends play."""

    def __init__(self, cam: dict, h264: Path, clock: StartClock, addr: str, control_port: int = 6000):
        self.cam = cam
        self.h264 = Path(h264)
        self.clock = clock
        self.sent = 0
        self.finished = threading.Event()
        self._lock = threading.Lock()
        self._dest = None  # (ip, port) once play was accepted
        self._stop_stream = threading.Event()
        self._closed = threading.Event()
        self._streamer = None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((addr, control_port))
        self.sock.settimeout(0.1)
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._listener.start()

    def status(self) -> dict:
        streaming = self._streamer is not None and not self.finished.is_set() and not self._stop_stream.is_set()
        return {
            "type": "status",
            "proto": 2,
            "host": self.cam["hostname"],
            "ver": "fake",
            "camera_id": self.cam["id"],
            "position": self.cam["position"],
            "state": "streaming" if streaming else "idle",
            "sensor": "ok",
            "fps": float(FPS) if streaming else 0,
            "stream_dest": f"{self._dest[0]}:{self._dest[1]}" if streaming else "",
            "clock_synced": True,
        }

    def status_bytes(self) -> bytes:
        return json.dumps(self.status()).encode()

    def handle(self, data: bytes, addr) -> None:
        """Act on one control datagram from addr (what the listener calls)."""
        msg = data.decode("utf-8", "replace").split("\n")[0].strip()
        if msg in ("discover", "discover sync"):
            self.sock.sendto(self.status_bytes(), addr)
        elif msg == "play":
            with self._lock:
                if self.finished.is_set():
                    return  # the file is over
                if self._streamer is not None:
                    if not self._stop_stream.is_set():
                        return  # streaming already
                    self._streamer.join()
                    self._stop_stream.clear()
                self.sent = 0
                self._dest = (addr[0], int(self.cam["stream_port"]))
                self._streamer = threading.Thread(target=self._stream, daemon=True)
                self._streamer.start()
        elif msg == "stop":
            self._stop_stream.set()

    def _listen(self) -> None:
        while not self._closed.is_set():
            try:
                data, addr = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                self.handle(data, addr)
            except OSError as e:
                print(f"{self.cam['hostname']}: {e}")

    def _stream(self) -> None:
        sender, ended = None, False
        t0 = self.clock.join()
        try:
            sender = RtpH264Sender(self._dest[0], self._dest[1], FPS)
            with av.open(str(self.h264), format="h264") as c:
                k = 0
                for packet in c.demux(video=0):
                    if not packet.size:
                        continue
                    offset = k * 10**9 // FPS
                    wait = (t0 + offset - time.time_ns()) / 1e9
                    if wait > 0 and self._stop_stream.wait(wait):
                        break
                    if self._stop_stream.is_set():
                        break
                    sender.send(bytes(packet), t0 + offset, k)
                    k += 1
                    self.sent = k
                else:
                    ended = True
        finally:
            if sender is not None:
                sender.close()
            self.clock.leave(stopped=not ended)
            if ended:
                self.finished.set()

    def close(self) -> None:
        self._stop_stream.set()
        self._closed.set()
        if self._streamer is not None:
            self._streamer.join()
        self._listener.join()
        self.sock.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("--half", choices=("near", "far"), required=True)
    args = ap.parse_args(argv)

    take = RECORDINGS / args.take
    rig = fake_rig(json.loads(CAMERAS_JSON.read_text()))
    fake_json = REPO_ROOT / "cameras.fake.json"
    fake_json.write_text(json.dumps(rig, indent=2) + "\n")
    print(f"wrote {fake_json}")

    half_ids = {c.id for c in load_rig(CAMERAS_JSON).cameras if c.half == args.half}
    clock = StartClock()
    pis = []
    try:
        for cam in rig["cameras"]:
            if cam["id"] not in half_ids:
                continue
            h264 = take / "fake60" / f"camera_{cam['id']}_{cam['position']}.h264"
            if not h264.exists():
                print(f"{cam['hostname']}: no {h264} (run make_fake60 first), skipped")
                continue
            pis.append(FakePi(cam, h264, clock, cam["ips"][0], rig["control_port"]))
            print(f"{cam['hostname']}: on {cam['ips'][0]}:{rig['control_port']}, streams {h264.name}")
        if not pis:
            raise SystemExit("no fake cameras to run")
        print("waiting for play ...")

        written = None  # the T0 whose run file is written: one per play
        next_progress = time.monotonic() + 1.0
        while not all(p.finished.is_set() for p in pis):
            time.sleep(0.1)
            t0 = clock.fixed
            if t0 is not None and t0 != written:
                print(f"T0 = {t0}; wrote {write_run(take, t0, args.half, [p.cam['id'] for p in pis])}")
                written = t0
            if t0 is not None and time.monotonic() >= next_progress:
                next_progress += 1.0
                print("  ".join(f"cam{p.cam['id']}: {p.sent} sent" for p in pis), flush=True)
        print("all fakes finished")
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        for p in pis:
            p.close()


if __name__ == "__main__":
    main()
