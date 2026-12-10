#!/usr/bin/env python3
"""Tests for Pi discovery/status (camera_status.py, status_server.py).

Uses a fake Pi: a UDP socket on localhost that answers "discover" with a
status JSON, the same way cameras_cpp does.
"""

import json
import socket
import threading
import unittest
import urllib.request

from linecaller.live import camera_status as cs
from linecaller.live import status_server
from linecaller.paths import CAMERAS_JSON

CENTRAL = "192.168.18.46"


def _status(**over) -> dict:
    s = {
        "type": "status",
        "proto": 2,
        "host": "pi-camera-1",
        "ver": "abc123",
        "camera_id": 1,
        "position": "NET_NEAR_LEFT",
        "state": "idle",
        "sensor": "ok",
        "fps": 0,
        "stream_dest": f"{CENTRAL}:5001",
        "clock_synced": True,
        "clock_offset_us": 12.0,
        "clock_source": CENTRAL,
        "wifi": [{"iface": "wlan0", "dbm": -58, "conn": "Rumah-2.4G"}],
        "temp_c": 44.0,
        "uptime_s": 100,
    }
    s.update(over)
    return s


class FakePi:
    """Answers "discover" on 127.0.0.1:<port> like cameras_cpp's listener."""

    def __init__(self, status: dict):
        self.status = status
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.received = []
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(256)
            except socket.timeout:
                continue
            self.received.append(data)
            if data in (b"discover", b"discover sync"):
                self.sock.sendto(json.dumps(self.status).encode(), addr)

    def close(self):
        self._stop.set()
        self._t.join()
        self.sock.close()


EXPECTED_1 = cs.ExpectedCamera(1, "NET_NEAR_LEFT", "pi-camera-1", ["127.0.0.1"], 5001)


class ParseTest(unittest.TestCase):
    def test_valid_reply(self):
        self.assertEqual(cs.parse_reply(json.dumps(_status()).encode())["host"], "pi-camera-1")

    def test_rejects_junk(self):
        for data in (b"", b"\xff\xfe", b"play", b"[1,2]", b'{"type":"other","host":"x"}', b'{"type":"status"}'):
            self.assertIsNone(cs.parse_reply(data), data)


class DiscoverProtocolTest(unittest.TestCase):
    def test_fake_pi_replies_to_discover(self):
        pi = FakePi(_status())
        self.addCleanup(pi.close)
        found = cs.discover(timeout=0.5, port=pi.port, unicast=["127.0.0.1"], broadcast=())
        self.assertEqual(pi.received, [b"discover"])
        self.assertIn("pi-camera-1", found)
        ip, status = found["pi-camera-1"]
        self.assertEqual(ip, "127.0.0.1")
        self.assertEqual(status["position"], "NET_NEAR_LEFT")

    def test_no_reply_returns_empty(self):
        found = cs.discover(timeout=0.2, port=1, unicast=["127.0.0.1"], broadcast=())
        self.assertEqual(found, {})


def _health(status=None, pingable=None, expected=EXPECTED_1):
    h = cs.CameraHealth(expected.hostname if expected else "pi-camera-9", expected, status, "192.168.18.201", pingable)
    h.problems = cs.evaluate(h, CENTRAL)
    return h


class EvaluateTest(unittest.TestCase):
    def messages(self, h):
        return [p.message for p in h.problems]

    def test_healthy_is_ready(self):
        h = _health(_status())
        self.assertEqual(h.problems, [])
        self.assertEqual(h.state, "ready")
        self.assertEqual(_health(_status(state="streaming", fps=59.9)).state, "streaming")

    def test_offline_vs_no_service(self):
        off = _health(None, pingable=False)
        self.assertEqual(off.state, "offline")
        self.assertIn("power", off.problems[0].fix)
        nosvc = _health(None, pingable=True)
        self.assertEqual(nosvc.state, "no-service")
        self.assertIn("redeploy", nosvc.problems[0].fix)

    def test_wrong_stream_destination_is_error(self):
        # proto 1: fixed destination baked in at deploy time.
        h = _health(_status(proto=1, stream_dest="192.168.0.144:5001"))
        self.assertEqual(h.state, "problem")
        self.assertTrue(any("streams to 192.168.0.144" in m for m in self.messages(h)))

    def test_proto2_destination_only_matters_while_streaming(self):
        # proto 2 streams to whoever pressed play: an old idle destination is fine.
        idle = _health(_status(stream_dest="192.168.0.144:5001"))
        self.assertEqual(idle.problems, [])
        self.assertEqual(_health(_status(stream_dest="")).problems, [])
        busy = _health(_status(state="streaming", fps=60.0, stream_dest="192.168.0.144:5001"))
        self.assertEqual(busy.state, "problem")
        self.assertTrue(any("another machine (192.168.0.144)" in m for m in self.messages(busy)))

    def test_sensor_missing_is_error(self):
        h = _health(_status(sensor="missing", sensor_error="error: no cameras found"))
        self.assertEqual(h.state, "problem")
        self.assertIn("ribbon cable", h.problems[0].fix)

    def test_unassigned_pi(self):
        h = _health(_status(camera_id=-1, position=""))
        self.assertEqual(h.state, "problem")
        self.assertIn("cameras.json", self.messages(h)[0])

    def test_clock_rules(self):
        self.assertEqual(_health(_status(clock_synced=False)).state, "problem")
        self.assertEqual(_health(_status(clock_synced=None)).state, "problem")
        big = _health(_status(clock_offset_us=5000.0))
        self.assertEqual(big.state, "ready")  # warning only
        self.assertTrue(any("offset 5.0 ms" in m for m in self.messages(big)))
        other = _health(_status(clock_source="192.168.0.144"))
        self.assertTrue(any("clock follows 192.168.0.144" in m for m in self.messages(other)))
        nosrc = _health(_status(clock_synced=False, clock_source=""))
        self.assertIn("claims the clocks", nosrc.problems[0].fix)

    def test_identity_mismatch(self):
        h = _health(_status(camera_id=1, position="BASELINE_FAR"))
        self.assertEqual(h.state, "problem")
        self.assertIn("config says id 1 NET_NEAR_LEFT", self.messages(h)[0])

    def test_low_fps_only_while_streaming(self):
        self.assertEqual(_health(_status(state="idle", fps=0)).problems, [])
        h = _health(_status(state="streaming", fps=41.0))
        self.assertTrue(any("41 fps" in m for m in self.messages(h)))

    def test_weak_wifi_uses_best_link(self):
        weak = _health(_status(wifi=[{"iface": "wlan0", "dbm": -78, "conn": "Rumah-2.4G"}]))
        self.assertTrue(any("weak wifi (-78 dBm" in m for m in self.messages(weak)))
        dual = _health(
            _status(
                wifi=[
                    {"iface": "wlan0", "dbm": -78, "conn": "Rumah-2.4G"},
                    {"iface": "wlan1", "dbm": -50, "conn": "Rumah-5G"},
                ]
            )
        )
        self.assertEqual(dual.problems, [])

    def test_unknown_host_warns(self):
        h = _health(_status(host="pi-camera-9"), expected=None)
        self.assertTrue(any("not in the camera config" in m for m in self.messages(h)))


class CollectTest(unittest.TestCase):
    def test_merges_config_replies_and_ping(self):
        expected = [
            EXPECTED_1,
            cs.ExpectedCamera(0, "BASELINE_NEAR", "pi-camera-0", ["10.0.0.200", "10.1.0.200"], 5000),
            cs.ExpectedCamera(4, "NET_FAR_RIGHT", "pi-camera-4", ["10.0.0.204"], 5004),
        ]
        replies = {
            "pi-camera-1": ("127.0.0.1", _status(stream_dest="127.0.0.1:5001", clock_source="127.0.0.1")),
            "pi-camera-7": (
                "127.0.0.7",
                _status(
                    host="pi-camera-7",
                    camera_id=7,
                    position="X",
                    stream_dest="127.0.0.1:5007",
                    clock_source="127.0.0.1",
                ),
            ),
        }
        pinged = []

        def pinger(ip):
            pinged.append(ip)
            return ip == "10.1.0.200"

        cams = cs.collect(expected, replies=replies, pinger=pinger)
        by = {c.hostname: c for c in cams}
        self.assertEqual([c.hostname for c in cams], ["pi-camera-0", "pi-camera-1", "pi-camera-4", "pi-camera-7"])
        self.assertEqual(sorted(pinged), ["10.0.0.200", "10.0.0.204", "10.1.0.200"])  # only silent ones
        self.assertEqual(by["pi-camera-0"].state, "no-service")
        self.assertEqual(by["pi-camera-0"].addr, "10.1.0.200")  # the hint that answered
        self.assertEqual(by["pi-camera-4"].state, "offline")
        self.assertEqual(by["pi-camera-1"].state, "ready")
        self.assertIsNone(by["pi-camera-7"].expected)
        self.assertIn("pi-camera-7", cs.format_table(cams))

    def test_version_drift_warns(self):
        replies = {
            "pi-camera-1": ("127.0.0.1", _status(stream_dest="127.0.0.1:5001", clock_source="127.0.0.1")),
            "pi-camera-2": (
                "127.0.0.1",
                _status(
                    host="pi-camera-2",
                    camera_id=2,
                    position="P2",
                    ver="old",
                    stream_dest="127.0.0.1:5002",
                    clock_source="127.0.0.1",
                ),
            ),
        }
        expected = [EXPECTED_1, cs.ExpectedCamera(2, "P2", "pi-camera-2", ["127.0.0.1"])]
        cams = cs.collect(expected, replies=replies, pinger=lambda ip: False)
        self.assertTrue(all(any("differs" in p.message for p in c.problems) for c in cams))


class ConfigTest(unittest.TestCase):
    def test_parse_cameras_json_and_legacy(self):
        new = cs.parse_expected(
            {
                "cameras": [
                    {
                        "hostname": "pi-camera-0",
                        "id": 0,
                        "position": "A",
                        "stream_port": 5000,
                        "ips": ["192.168.0.200", "192.168.18.200"],
                    }
                ]
            }
        )
        self.assertEqual(new[0].ips, ["192.168.0.200", "192.168.18.200"])
        legacy = cs.parse_expected(
            {"cameras": [{"hostname": "pi-camera-0", "id": 0, "position": "A", "stream_port": 5000, "ip": "10.0.0.1"}]}
        )
        self.assertEqual(legacy[0].ips, ["10.0.0.1"])

    def test_repo_cameras_json_loads(self):
        from pathlib import Path

        cams = cs.load_expected(str(CAMERAS_JSON))
        self.assertEqual([c.id for c in cams], list(range(6)))
        self.assertTrue(all(c.hostname == f"pi-camera-{c.id}" and c.ips for c in cams))

    def test_discover_sync_message(self):
        pi = FakePi(_status())
        self.addCleanup(pi.close)
        cs.discover(timeout=0.3, port=pi.port, unicast=["127.0.0.1"], broadcast=(), claim_clock=True)
        self.assertIn(b"discover sync", pi.received)

    def test_band_label(self):
        s = _status(wifi=[{"iface": "wlan_24g", "dbm": -60, "conn": "Rumah-2.4G"}])
        self.assertIn("2.4G", cs._fmt_link(s))
        s = _status(wifi=[{"iface": "wlan_5g", "dbm": -50, "conn": "Rumah-5G"}])
        self.assertIn("5G", cs._fmt_link(s))
        self.assertNotIn("2.4G", cs._fmt_link(s))
        both = _status(
            wifi=[
                {"iface": "wlan_24g", "dbm": -40, "conn": "Rumah-2.4G"},
                {"iface": "wlan_5g", "dbm": -55, "conn": "Rumah-5G"},
            ]
        )
        self.assertEqual(cs._fmt_link(both), "-55dBm 5G")  # the link carrying traffic


class EndToEndTest(unittest.TestCase):
    """Fake Pi -> discovery -> status page JSON."""

    def test_status_page_serves_discovered_camera(self):
        pi = FakePi(_status(stream_dest="127.0.0.1:5001", clock_source="127.0.0.1"))
        self.addCleanup(pi.close)

        class Source:
            def snapshot(self):
                replies = cs.discover(timeout=0.3, port=pi.port, unicast=["127.0.0.1"], broadcast=())
                cams = cs.collect([EXPECTED_1], replies=replies, pinger=lambda ip: False)
                return {"updated": 1.0, "cameras": [c.to_dict() for c in cams]}

        server = status_server.serve(Source(), host="127.0.0.1", port=0)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        with urllib.request.urlopen(base + "/api/status", timeout=3) as r:
            data = json.load(r)
        self.assertEqual(len(data["cameras"]), 1)
        cam = data["cameras"][0]
        self.assertEqual((cam["hostname"], cam["state"], cam["position"]), ("pi-camera-1", "ready", "NET_NEAR_LEFT"))
        with urllib.request.urlopen(base + "/", timeout=3) as r:
            self.assertIn(b"api/status", r.read())


if __name__ == "__main__":
    unittest.main()
