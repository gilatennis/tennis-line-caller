#!/usr/bin/env python3
"""
Test capture-timestamp end-to-end via H.264 SEI NAL.

Listens for RTP (default 5000), scans each packet payload for a
user_data_unregistered SEI NAL carrying capture_ns, and verifies:

  1. At least one SEI with capture_ns parsed.
  2. capture_ns in plausible range.
  3. capture_ns monotonic non-decreasing across frames.
  4. |capture_ns - arrival_wall_ns| within tolerance (proves sensor-time, not send-time).
  5. RTP timestamp (90kHz) agrees with capture_ns (internal consistency).

Stdlib only. Run on the receiver host (192.168.18.137).
"""

import argparse
import select
import socket
import struct
import sys
import time

from linecaller.live.sei_timestamp import parse_sei_capture_ns

SEI_UUID = bytes(
    [
        0x47,
        0x49,
        0x4C,
        0x41,
        0x54,
        0x45,
        0x4E,
        0x4E,
        0x49,
        0x53,
        0x00,
        0x00,
        0x00,
        0x00,
        0x00,
        0x01,
    ]
)

RTP_VERSION = 2


def parse_rtp(data):
    """Return (seq, rtp_ts, ssrc, header_len) or None."""
    if len(data) < 12:
        return None
    if (data[0] >> 6) & 0x3 != RTP_VERSION:
        return None
    cc = data[0] & 0x0F
    x = (data[0] >> 4) & 0x01
    header_len = 12 + 4 * cc
    if x:
        if len(data) < header_len + 4:
            return None
        ext_len_words = struct.unpack(">H", data[header_len + 2 : header_len + 4])[0]
        header_len += 4 + 4 * ext_len_words
    seq = struct.unpack(">H", data[2:4])[0]
    rtp_ts = struct.unpack(">I", data[4:8])[0]
    ssrc = struct.unpack(">I", data[8:12])[0]
    return seq, rtp_ts, ssrc, header_len


def hexdump(b, limit=64):
    return " ".join(f"{x:02x}" for x in b[:limit]) + (f" …(+{len(b) - limit})" if len(b) > limit else "")


def main():
    ap = argparse.ArgumentParser(description="Test capture-timestamp SEI end-to-end")
    ap.add_argument("--rtp-port", type=int, default=5000)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--duration", type=int, default=30)
    ap.add_argument("--tol-ms", type=int, default=500)
    ap.add_argument("--plausible-min", type=float, default=1.65e18)
    ap.add_argument("--plausible-max", type=float, default=1.85e18)
    ap.add_argument("--dump-first", type=int, default=0, help="hexdump the first N RTP packet payloads (debug aid)")
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.bind, args.rtp_port))
    sock.setblocking(False)

    print(f"listening RTP {args.bind}:{args.rtp_port}, duration {args.duration}s")

    deadline = time.monotonic() + args.duration
    rtp_count = 0
    sei_count = 0
    ssrc = None
    last_capture = None
    samples = []
    start = time.monotonic()
    last_print = start
    dumped = 0

    while time.monotonic() < deadline:
        timeout = min(0.5, deadline - time.monotonic())
        readable, _, _ = select.select([sock], [], [], timeout)
        now_ns = time.time_ns()

        for s in readable:
            try:
                data, _ = s.recvfrom(65535)
            except BlockingIOError:
                continue
            p = parse_rtp(data)
            if not p:
                continue
            seq, rtp_ts, pkt_ssrc, header_len = p
            if ssrc is None:
                ssrc = pkt_ssrc
            if pkt_ssrc != ssrc:
                continue
            payload = data[header_len:]
            rtp_count += 1

            if dumped < args.dump_first:
                print(
                    f"  dump #{rtp_count:>3} seq={seq} ts={rtp_ts} "
                    f"hdr={header_len} plen={len(payload)} "
                    f"payload[{min(32, len(payload))}]={hexdump(payload, 32)}"
                )
                dumped += 1

            cap = parse_sei_capture_ns(payload)
            if cap is not None:
                sei_count += 1
                last_capture = cap
                samples.append((cap, now_ns, rtp_ts))

        if time.monotonic() - last_print >= 2.0:
            print(f"[{int(time.monotonic() - start):>3}s] rtp={rtp_count} sei={sei_count} last_capture={last_capture}")
            last_print = time.monotonic()

    print()
    print("=== Checks ===")
    passes = []

    def check(name, ok, detail=""):
        passes.append(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")

    check("1. SEI capture_ns parsed", sei_count >= 1, f"{sei_count} SEI(s)")

    if last_capture is not None:
        ok = args.plausible_min <= last_capture <= args.plausible_max
        check(
            "2. capture_ns in plausible range",
            ok,
            f"last={last_capture} bounds=[{args.plausible_min:.0e},{args.plausible_max:.0e}]",
        )
    else:
        check("2. capture_ns in plausible range", False, "no SEI")

    mono = all(samples[i][0] <= samples[i + 1][0] for i in range(len(samples) - 1))
    check(
        "3. capture_ns monotonic non-decreasing",
        mono,
        f"{len(samples)} samples",
    )

    if samples:
        cap, arr, _ = samples[-1]
        delta_ms = (cap - arr) / 1_000_000
        ok = abs(delta_ms) <= args.tol_ms
        check(
            "4. |capture_ns - arrival| within tolerance (sensor-time, not send-time)",
            ok,
            f"delta={delta_ms:+.1f}ms (tol ±{args.tol_ms}ms)",
        )
    else:
        check("4. capture_ns vs arrival", False, "no SEI")

    if samples:
        cap, _, rtp_ts = samples[-1]
        expected_ts32 = ((cap * 90) // 1_000_000) & 0xFFFFFFFF
        diff = abs(rtp_ts - expected_ts32)
        diff = min(diff, (1 << 32) - diff)
        ok = diff <= 90
        check(
            "5. SEI capture_ns agrees with RTP ts (90kHz)",
            ok,
            f"ts_delta={diff} ticks (tol 90 ticks = 1ms)",
        )
    else:
        check("5. SEI vs RTP ts consistency", False, "no SEI")

    print()
    all_pass = all(passes)
    print("OVERALL:", "PASS" if all_pass else "FAIL")
    sys.exit(0 if all_pass else 1)

# --- pytest: parse_sei_capture_ns finds NALs by start code (no per-byte Python) ---

_CAPTURE_NS = 1_735_800_000_000_123_456


def _sei_nal_bare(capture_ns):
    from linecaller.live.rtp_sender import sei_nal

    return sei_nal(capture_ns)[4:]  # drop the 4-byte start code -> NAL-aligned


def _slice_body(size=100_000, pairs=10):
    """Slice-like bytes: no zeros (so no start codes) but chance 0x06 0x05 pairs."""
    body = bytearray(b"\xab\xcd\xef\x11" * (size // 4))
    step = len(body) // (pairs + 1)
    for k in range(1, pairs + 1):
        body[k * step : k * step + 2] = b"\x06\x05"
    return bytes(body)


def test_sei_then_large_slice_with_and_without_start_codes():
    sei = _sei_nal_bare(_CAPTURE_NS)
    slice_nal = b"\x65" + _slice_body()
    annexb = b"\x00\x00\x00\x01" + sei + b"\x00\x00\x01" + slice_nal
    assert parse_sei_capture_ns(annexb) == _CAPTURE_NS
    # NAL-aligned SEI followed by a start-code-separated slice
    assert parse_sei_capture_ns(sei + b"\x00\x00\x00\x01" + slice_nal) == _CAPTURE_NS
    # SEI after a leading non-SEI NAL
    assert parse_sei_capture_ns(b"\x00\x00\x01\x67\x42\x00\x1f" + b"\x00\x00\x01" + sei) == _CAPTURE_NS


def test_slice_only_buffer_returns_none():
    body = _slice_body()
    assert parse_sei_capture_ns(b"\x65" + body) is None
    assert parse_sei_capture_ns(b"\x00\x00\x00\x01\x65" + body) is None


def test_parse_is_fast_on_large_slice():
    buf = b"\x00\x00\x00\x01\x65" + _slice_body()
    n = 200
    t0 = time.perf_counter()
    for _ in range(n):
        parse_sei_capture_ns(buf)
    per_call_ms = (time.perf_counter() - t0) / n * 1000
    assert per_call_ms < 0.2, f"{per_call_ms:.3f} ms per call"


if __name__ == "__main__":
    main()
