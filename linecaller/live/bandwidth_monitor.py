"""Bandwidth monitor - measures aggregate Mbps of camera RTP streams (UDP).

Passively captures the UDP traffic the cameras send to this machine (central
node) using tcpdump, then reports per-second aggregate throughput to stdout.
Used to verify the 5 GHz WiFi network has enough headroom for all cameras.

Requires root (tcpdump). Example:
    sudo python3 bandwidth_monitor.py --seconds 60

The tcpdump `UDP, length N` field already includes the 8-byte UDP header, so
on-wire IP bytes are counted as N + 20 (IPv4 header). Ethernet/802.11 framing
is excluded, making this a conservative figure.
"""

import argparse
import json
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

# Matches e.g. "192.168.0.201.5001 > 192.168.18.70.5001: UDP, length 1456"
_TCPDUMP_UDP_RE = re.compile(r"UDP, length (\d+)")

# 20-byte IPv4 header per packet, not included in tcpdump's UDP length field.
_IP_HEADER_BYTES = 20

# Sample tcpdump lines used by --dry-run to validate the parser.
_SAMPLE_LINES = [
    "12:00:00.000000 IP 192.168.0.201.5001 > 192.168.18.70.5001: UDP, length 1456",
    "12:00:00.000500 IP 192.168.0.202.5002 > 192.168.18.70.5002: UDP, length 1200",
    "12:00:00.001000 IP 192.168.0.203.5003 > 192.168.18.70.5003: UDP, length 800",
]


def stream_ports_from_config(config_path: str) -> list[int]:
    """Collect every camera stream_port from cameras.json."""
    with open(config_path, "r") as f:
        config = json.load(f)
    ports = [cam["stream_port"] for cam in config.get("cameras", [])]
    if not ports:
        raise RuntimeError(f"no cameras in {config_path}")
    return ports


def build_tcpdump_cmd(iface: str, ports: list[int]) -> list[str]:
    """Build the tcpdump command capturing only the camera UDP streams."""
    if len(ports) == 1:
        port_filter = f"port {ports[0]}"
    else:
        port_filter = f"portrange {min(ports)}-{max(ports)}"
    return [
        "tcpdump",
        "-i",
        iface,
        "-nn",  # no DNS/port name resolution (faster, cleaner parse)
        "-l",  # line-buffered, so we can stream-parse stdout
        "udp",
        port_filter,
    ]


def parse_udp_length(line: str) -> Optional[int]:
    """Return the UDP length field from a tcpdump line, or None if not UDP."""
    m = _TCPDUMP_UDP_RE.search(line)
    if not m:
        return None
    return int(m.group(1))


def ip_wire_bytes(udp_length: int) -> int:
    """On-wire IP bytes: UDP length (includes UDP header) + IPv4 header."""
    return udp_length + _IP_HEADER_BYTES


def _mbps(bytes_per_sec: float) -> float:
    return bytes_per_sec * 8 / 1_000_000


class BandwidthMonitor:
    """Streams tcpdump output and reports per-second aggregate throughput."""

    def __init__(self, iface: str, ports: list[int], seconds: float = 0.0):
        self._ports = ports
        self.cmd = build_tcpdump_cmd(iface, ports)
        self.seconds = seconds
        self.proc: Optional[subprocess.Popen] = None
        self._stop = False

    def _handle_sigint(self, signum, frame):
        self._stop = True

    def run(self) -> None:
        signal.signal(signal.SIGINT, self._handle_sigint)
        signal.signal(signal.SIGTERM, self._handle_sigint)

        print(f"Capturing UDP on ports {sorted(set(self.ports()))} (iface via tcpdump)")
        print("Press Ctrl+C to stop.\n")

        self.proc = subprocess.Popen(
            self.cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        start = time.time()
        bucket_start = start
        bucket_bytes = 0
        bucket_packets = 0
        total_bytes = 0
        total_packets = 0
        peak_mbps = 0.0

        assert self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                now = time.time()

                # Flush any completed 1-second bucket before processing the new line.
                while now - bucket_start >= 1.0:
                    bps = bucket_bytes / max(now - bucket_start, 1e-9)
                    mbps = _mbps(bps)
                    peak_mbps = max(peak_mbps, mbps)
                    self._print_line(bucket_start, mbps, bucket_packets)
                    bucket_start += 1.0
                    bucket_bytes = 0
                    bucket_packets = 0

                udp_len = parse_udp_length(line)
                if udp_len is not None:
                    bucket_bytes += ip_wire_bytes(udp_len)
                    bucket_packets += 1
                    total_bytes += ip_wire_bytes(udp_len)
                    total_packets += 1

                if self._stop or (self.seconds > 0 and now - start >= self.seconds):
                    break
        finally:
            self._cleanup()

        elapsed = time.time() - start
        self._print_summary(elapsed, total_bytes, total_packets, peak_mbps)

    def ports(self) -> list[int]:
        return self._ports

    def _print_line(self, bucket_start: float, mbps: float, packets: int) -> None:
        ts = time.strftime("%H:%M:%S", time.localtime(bucket_start))
        print(f"[{ts}]  {mbps:6.2f} Mbps  {packets:5d} pkt/s", flush=True)

    def _print_summary(self, elapsed: float, total_bytes: int, total_packets: int, peak_mbps: float) -> None:
        avg_mbps = _mbps(total_bytes / elapsed) if elapsed > 0 else 0.0
        print("\n--- Summary ---")
        print(f"Elapsed       : {elapsed:.1f} s")
        print(f"Total data    : {total_bytes / 1e6:.2f} MB (wire bytes)")
        print(f"Total packets : {total_packets}")
        print(f"Average       : {avg_mbps:.2f} Mbps")
        print(f"Peak (1s)     : {peak_mbps:.2f} Mbps")

    def _cleanup(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


def _dry_run() -> int:
    """Parse sample lines to validate the regex without root/network access."""
    print("Dry run: parsing sample tcpdump lines\n")
    for line in _SAMPLE_LINES:
        udp_len = parse_udp_length(line)
        print(f"{line}\n  -> udp length={udp_len}, wire bytes={ip_wire_bytes(udp_len or 0)}\n")
    print("Parser OK.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure camera stream bandwidth.")
    parser.add_argument("--config", type=str, default="cameras.json", help="Path to cameras.json")
    parser.add_argument("--iface", type=str, default="any", help="Interface to capture on (default: any)")
    parser.add_argument("--seconds", type=float, default=0.0, help="Run for N seconds (0 = until Ctrl+C)")
    parser.add_argument("--dry-run", action="store_true", help="Validate parser against sample lines and exit")
    args = parser.parse_args()

    if args.dry_run:
        return _dry_run()

    if args.iface != "any" and not Path(f"/sys/class/net/{args.iface}").exists():
        print(f"error: interface {args.iface} not found", file=sys.stderr)
        return 1

    try:
        ports = stream_ports_from_config(args.config)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    monitor = BandwidthMonitor(args.iface, ports, args.seconds)
    monitor.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
