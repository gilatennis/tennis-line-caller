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

SEI_UUID = bytes([
    0x47, 0x49, 0x4C, 0x41, 0x54, 0x45, 0x4E, 0x4E,
    0x49, 0x53, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01,
])

RTP_VERSION = 2


def de_emulate(data):
    """Reverse H.264 emulation-prevention bytes (remove 0x03 after 00 00)."""
    out = bytearray()
    zc = 0
    for b in data:
        if zc >= 2 and b == 0x03:
            zc = 0
            continue
        out.append(b)
        zc = zc + 1 if b == 0x00 else 0
    return bytes(out)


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


def parse_sei_capture_ns(payload):
    """Return capture_ns if a user_data_unregistered SEI NAL is present."""
    i = 0
    while i + 3 < len(payload):
        if (payload[i] & 0x1F) == 6 and payload[i + 1] == 0x05:
            rbsp = de_emulate(payload[i + 1 :])
            if (
                len(rbsp) >= 2 + 16 + 8
                and rbsp[0] == 0x05
                and rbsp[1] == 0x18
                and rbsp[2:18] == SEI_UUID
            ):
                return int.from_bytes(rbsp[18:26], "big")
        i += 1
    return None


def hexdump(b, limit=64):
    return " ".join(f"{x:02x}" for x in b[:limit]) + (
        f" …(+{len(b) - limit})" if len(b) > limit else ""
    )


def main():
    ap = argparse.ArgumentParser(description="Test capture-timestamp SEI end-to-end")
    ap.add_argument("--rtp-port", type=int, default=5000)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--duration", type=int, default=30)
    ap.add_argument("--tol-ms", type=int, default=500)
    ap.add_argument("--plausible-min", type=float, default=1.65e18)
    ap.add_argument("--plausible-max", type=float, default=1.85e18)
    ap.add_argument("--dump-first", type=int, default=0,
                    help="hexdump the first N RTP packet payloads (debug aid)")
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.bind, args.rtp_port))
    sock.setblocking(False)

    print(
        f"listening RTP {args.bind}:{args.rtp_port}, duration {args.duration}s"
    )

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
            print(
                f"[{int(time.monotonic()-start):>3}s] rtp={rtp_count} "
                f"sei={sei_count} last_capture={last_capture}"
            )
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


if __name__ == "__main__":
    main()
