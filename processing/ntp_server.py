"""Minimal SNTP (NTP client-server) time server for the local tennis LAN.

The 6 Raspberry Pi cameras stamp every H.264 frame with a capture timestamp
(capture_ns) taken from their own wall clock. Cross-camera frame
synchronization compares those clocks directly, so all Pis must be mutually
aligned. On an internet-connected network `systemd-timesyncd` aligns them via
the public NTP pool, but the production router is offline — the Pis then skew
by seconds and the synchronizer marks every camera OFFLINE.

This module serves a local time reference from the central processing machine
so the Pis' `systemd-timesyncd` can stay synchronized without internet. It uses
only the Python standard library so it runs identically on macOS (dev /
production today) and Linux (future production).

Accuracy: cross-camera sync only needs the Pis mutually aligned, so serving the
host's local clock is sufficient; absolute accuracy is not required.
"""

import socket
import struct
import threading
import time
from collections import Counter
from typing import Optional, Tuple

# NTP epoch offset: seconds between 1900-01-01 (NTP) and 1970-01-01 (Unix).
NTP_EPOCH_OFFSET = 2208988800

# Constants for the SNTP server reply. stratum 4 = secondary (non-authoritative)
# reference; small nonzero root delay/dispersion pass systemd-timesyncd's
# root-distance sanity check (which rejects a server advertising 0).
DEFAULT_STRATUM = 4
DEFAULT_ROOT_DELAY = 0.001
DEFAULT_ROOT_DISPERSION = 0.001


def _to_ntp_timestamp(unix_time: float) -> bytes:
    """Encode a Unix float seconds value as an NTP 64-bit timestamp (seconds +
    32-bit fraction)."""
    seconds = int(unix_time)
    fraction = int((unix_time - seconds) * (1 << 32))
    return struct.pack("!II", seconds + NTP_EPOCH_OFFSET, fraction)


def _now_ntp() -> bytes:
    """Current time as a 64-bit NTP timestamp."""
    return _to_ntp_timestamp(time.time())


class SntpServer:
    """Serves the host's local clock over SNTP on a background thread.

    Speaks enough of the NTP protocol for `systemd-timesyncd` (and `sntp`) to
    consume it: parses the client request, replies with a mode-4 server packet
    carrying the current local time.
    """

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 4123,
        stratum: int = DEFAULT_STRATUM,
        root_delay: float = DEFAULT_ROOT_DELAY,
        root_dispersion: float = DEFAULT_ROOT_DISPERSION,
        verbose: bool = False,
    ):
        self.host = host
        self.port = port
        self.stratum = stratum
        self.root_delay = root_delay
        self.root_dispersion = root_dispersion
        self.verbose = verbose
        self._socket: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._query_counts: Counter = Counter()
        self._last_log_time = time.monotonic()

    def start(self) -> None:
        """Bind the socket and start the serving thread.

        Raises OSError if the port cannot be bound (e.g. already in use or,
        for ports < 1024, insufficient privileges). The caller may catch this.
        """
        if self._running:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Allow immediate rebinding after a restart.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.settimeout(0.5)
        self._socket = sock
        self._running = True
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the serving thread and close the socket."""
        self._running = False
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        if self.verbose and self._query_counts:
            parts = " ".join(
                f"{ip}={n}" for ip, n in self._query_counts.most_common()
            )
            print(f"[ntp] queries (total): {parts}")
            self._query_counts.clear()

    @property
    def is_running(self) -> bool:
        return self._running

    def _build_reply(self, request: bytes) -> Optional[bytes]:
        """Build a mode-4 server reply from a client (mode 3) request, or None
        if the request is not a valid 48-byte NTP packet."""
        if len(request) < 48:
            return None
        first_byte = request[0]
        # LI (bits 6-7) 0 = no warning, VN (bits 3-5) echo client version,
        # mode (bits 0-2) 3 = client.
        version = (first_byte >> 3) & 0x07
        mode = first_byte & 0x07
        if mode != 3:
            return None

        # Client originate timestamp (bytes 40-47) — echo it back.
        originate = request[40:48]

        leap = 0  # LI
        vn = version if 1 <= version <= 4 else 4
        mode_server = 4
        first = (leap << 6) | (vn << 3) | mode_server
        reply = struct.pack(
            "!BBBB",
            first,
            self.stratum,
            0,  # poll
            0,  # precision
        )
        root_delay_int = int(self.root_delay * (1 << 16))
        root_dispersion_int = int(self.root_dispersion * (1 << 16))
        reply += struct.pack("!II", root_delay_int, root_dispersion_int)
        # Reference ID: "LOCL" for a local clock reference.
        reply += struct.pack("!4s", b"LOCL")
        reply += _now_ntp()          # reference timestamp
        reply += originate           # originate timestamp (from client)
        reply += _now_ntp()          # receive timestamp
        reply += _now_ntp()          # transmit timestamp
        return reply

    def _serve(self) -> None:
        sock = self._socket
        while self._running and sock is not None:
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                if self.verbose and self._query_counts:
                    now = time.monotonic()
                    if now - self._last_log_time >= 10.0:
                        parts = " ".join(
                            f"{ip}={n}" for ip, n in self._query_counts.most_common()
                        )
                        print(f"[ntp] queries (last 10s): {parts}")
                        self._query_counts.clear()
                        self._last_log_time = now
                continue
            except OSError:
                break
            reply = self._build_reply(data)
            if reply is not None:
                self._query_counts[addr[0]] += 1
                try:
                    sock.sendto(reply, addr)
                except OSError:
                    break


def query_time(host: str, port: int, timeout: float = 2.0) -> Tuple[float, float]:
    """Query an SNTP server and return (offset_seconds, rtt_seconds).

    offset = server time - local time. Used for verification.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    # Client packet: LI=0, VN=4, mode=3. Full 48-byte NTP header.
    version = 4
    mode = 3
    first = (version << 3) | mode
    request = struct.pack("!BBBB", first, 0, 0, 0)
    request += b"\x00" * 44  # remainder of the 48-byte header
    t1 = time.time()
    try:
        sock.sendto(request, (host, port))
        data, _ = sock.recvfrom(1024)
    finally:
        sock.close()

    if len(data) < 48:
        raise ValueError("short NTP reply")
    transmit = struct.unpack("!II", data[40:48])
    t4 = time.time()
    transmit_sec = transmit[0] - NTP_EPOCH_OFFSET + transmit[1] / (1 << 32)
    # offset = ((t2 - t1) + (t3 - t4)) / 2; t2 is receive, t3 is transmit.
    # We only read transmit (t3); approximate t2 ~ t3 for the server.
    offset = ((transmit_sec - t1) + (transmit_sec - t4)) / 2
    rtt = t4 - t1
    return offset, rtt


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run the tennis SNTP time server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=4123)
    args = parser.parse_args()

    server = SntpServer(host=args.host, port=args.port)
    server.start()
    print(f"SNTP server listening on {args.host}:{args.port}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
