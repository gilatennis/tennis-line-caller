# Plan — Easier Pi Discovery & Connectivity

> Historical (frozen 2026-12-08). Phases 0–2 are done and described in `docs/pi-setup.md`; phases 3–4 are in `docs/roadmap.md` ("Open work").

Last updated: 2026-12-03. Status: Phases 0–2 done (see Progress).

## Goal

Turn on the Pis, start the program, and within ~10 seconds see which cameras are
ready to record, on any network (home `.18.x` or court `.0.x`). No IP editing,
no redeploying after a network change. When something is wrong, the
screen says what and how to fix it.

## What breaks today (found 2026-12-03)

| # | Problem | Where | Effect |
|---|---|---|---|
| 1 | **The central machine's IP is fixed at deploy time.** Each Pi streams to `central_node.ip` from the copied `system_config.json` | `cameras_cpp/src/system_config.cpp:65-74`, `deploy_cameras_cpp.sh:53` | Change networks or let DHCP change the central IP and the streams go nowhere. Today all Pis point at `192.168.0.144` while sitting on `.18.x`. |
| 2 | **Time sync points at the same fixed IP.** chrony `server <central_ip> port 4123` is written at deploy time | `deploy_cameras_cpp.sh:232` | Clocks are unsynced (`Leap status: Not synchronised` on every Pi), so `capture_ns` alignment is wrong without anyone noticing. |
| 3 | **Each Pi binds to the IP its config gives it** (`local_address = ip`) | `system_config.cpp:99` | If a Pi's IP differs from the config, streaming fails. |
| 4 | **Two configs disagree on camera layout.** dev: id1 = BASELINE_FAR; prod: id1 = NET_NEAR_LEFT. A Pi's id comes from `camera.conf` | `system_config*.json`, `system_config.cpp:46` | The same Pi gets a different position label depending on the network → mislabeled recordings. |
| 5 | **Discovery is ping-only** against IPs in the config | `processing/camera_discovery.py:91` | "Online" says nothing about the camera service, sensor, fps, clock sync, or wifi quality. |
| 6 | **The startup IP check is strict and the error is unclear.** It raises if `central_node.ip` ≠ this machine's IP | `camera_discovery.py:59-72` | The config has to be hand-edited for each machine and network (dev config says `.140`, this box is `.46`). |
| 7 | **There is no single place to see the system's state.** Checking it takes ssh, chronyc, and systemctl on each Pi | — | Diagnosing today's state took about 10 commands. |

## Design

### Principle: the Pis learn everything from the central machine at runtime

Nothing network-specific lives on a Pi. Each Pi knows only its **hostname** (=
physical label on the camera). The central machine finds the Pis, and the
Pis learn the central machine's address from its messages.

### A. Discovery protocol (UDP broadcast, replaces ping)

- Central sends `DISCOVER` as a UDP **broadcast** on the control port (6000)
  every 2s while idle (and on demand).
- Every Pi's `command_listener` replies **unicast to the sender** with one JSON
  status line:
  ```json
  {"host":"pi-camera-1","ver":"e820454","state":"idle|streaming",
   "sensor":"ok","fps":59.9,"clock_synced":true,"clock_offset_us":180,
   "rssi_dbm":-58,"ssid":"Rumah-2.4G","temp_c":43.5,"uptime_s":5120}
  ```
- This works on any subnet with no config. Broadcast avoids mDNS's flakiness on wifi
  (keep mDNS/avahi only as an ssh convenience: `ssh pi-camera-1.local`).
- `recvfrom` already exists. It needs to capture the sender address
  (`command_listener.cpp:61` currently passes `nullptr`).

### B. Stream destination = whoever said `play`

- `play` carries the destination: `play <central_ip> <stream_port>` (or the Pi
  uses the packet's source address). The Pi creates the RTP sender on `play`, not at
  startup.
- Remove `central_node.ip` and per-camera `ip` from the Pi side. Bind to
  `0.0.0.0` (fixes #1, #3).

### C. Time sync follows the central machine

- On every `DISCOVER`/`play` from a new central IP, the Pi runs
  `chronyc add server <ip> port 4123 iburst` and removes the stale one (or
  rewrites a `sources.d/central.sources` file and runs `chronyc reload sources`).
- The status reply reports `clock_synced` + offset from `chronyc tracking`, so
  the operator *sees* sync state (fixes #2).

### D. One identity map, network-independent

- Single `cameras.json`: `hostname → {id, position, stream_port}`. Delete
  `camera.conf` on the Pis and the two `system_config*.json` copies (fixes #4).
- The central machine needs no IP of its own in config; it uses whatever interface
  the replies arrived on (fixes #6).
- Unknown hostname replying → shown as "unassigned" with a prompt to add it.

### E. Operator status view

`python processing/camera_status.py --watch` (terminal) or the web page
(`status_server.py`, also served by `main.py`) — refreshed every 2s:

```
CAM  HOST         POSITION        LINK        CLOCK      FPS   TEMP  STATE
0    pi-camera-0  BASELINE_NEAR   -52 dBm ✓   +0.2ms ✓   59.9  44°C  ready
1    pi-camera-1  NET_NEAR_LEFT   -58 dBm ✓   unsynced ✗  —    43°C  clock not synced → wait / check NTP
4    pi-camera-4  NET_FAR_RIGHT   —           —           —    —     not seen for 5m → power / wifi
```

Each problem comes with a one-line suggested fix. Actions from the view:
`r` restart camera service, `R` reboot Pi, `p` single-frame preview (aiming).

### F. Pre-recording check

Before starting a recording: warn (or block, with `--force` to override) if any
camera is missing, unsynced (offset > 2ms), below 55fps, or weak on wifi
(< −70 dBm). This catches problems before a session is wasted.

### G. Deploy uses discovery

`deploy_cameras_cpp.sh` takes targets from a discovery pass instead of IPs
in the config (`--only pi-camera-3` to limit). It no longer needs a config argument.

### H. Pi self-healing (small)

- A `tennis-camera.service` restart on failure already exists. Add a wifi watchdog
  (reconnect, or reboot after N minutes without link). `pi-wifi-setup.md` already
  covers the interface and 5 GHz init.
- Status LED blink pattern (optional, see open questions).

## Phases

| Phase | Work | Size | Fixes |
|---|---|---|---|
| **0. Unblock now** | Set dev `central_node.ip` = `.18.46`, align dev camera order with prod, redeploy 5 Pis; check pi-camera-4 physically | 30 min | #1 #2 #4 (temporarily) |
| **1. Discovery + status** | (A) Pi status reply + central broadcast; (E) status table; replace ping in `camera_discovery.py` | 2–3 days | #5 #7 |
| **2. Network-agnostic Pis** | (B) dest from `play`, bind 0.0.0.0; (C) dynamic chrony; (D) single `cameras.json`; drop strict IP check | 2–3 days | #1 #2 #3 #4 #6 |
| **3. Operator safety** | (F) pre-record check; status actions (restart/reboot/preview) | 1–2 days | — |
| **4. Deploy + healing** | (G) deploy via discovery; (H) wifi watchdog | 1 day | — |

Phase 1 alone pays off right away (you see the problem). Phase 2 removes the cause.
Keep both protocols working during the transition: central still accepts ping-only Pis
until they're redeployed.

## Progress

**Phase 0 (done 2026-12-03).** `system_config.dev.json`: `central_node.ip` →
`192.168.18.46`, camera order now matches prod (id1 = NET_NEAR_LEFT … id5 =
BASELINE_FAR). Redeployed all 6; with the SNTP server running all six chrony
clients follow `192.168.18.46` (offsets ≤ 1.5 µs).

**Phase 1 (done 2026-12-03).**
- Pi (`cameras_cpp`): `discover` on the control port → JSON status reply to the
  sender (`src/pi_status.{h,cpp}`; listener captures the sender address). Reports
  host, version, id/position, state, fps, stream destination, chrony sync/offset/
  source, per-interface wifi dBm + connection, temperature, uptime. Version comes
  from `cameras_cpp/VERSION`, written by the deploy script (`<sha>[-dirty]`).
  Off-Pi test: `cameras_cpp/tests/pi_status_test.cpp`.
- Central: `processing/camera_status.py` (protocol, health rules with fixes,
  table; CLI `--watch`, `--json`), `processing/status_server.py` (web page,
  standalone or started by `main.py` on `--status-port`, default 8080).
  `CameraDiscovery` uses it instead of ping-only; old-firmware Pis are still found
  via ping and shown as "no-service". Tests: `processing/test_camera_status.py`
  (fake Pi on localhost).
- The status reply also exposes the stream destination, so a wrong
  `central_node.ip` shows up as an error with a fix before Phase 2 removes it.
- Known limit: discovery pauses while streaming (page says so). Phase 3's
  pre-record check and live fps need it to keep polling during streaming.

**Phase 2 (done 2026-12-03).** Pis are network-agnostic (status reply `proto: 2`).
- (B) `play` → the Pi opens the RTP sender towards the sender of `play`
  (`H264StreamSender::open`, bound to 0.0.0.0); a `play` from another machine
  while streaming moves the stream. `central_node.ip` and per-camera `ip` are
  gone from the Pi side.
- (C) The clock follows whoever sends **`discover sync`**: the processing program
  (it serves SNTP). Plain `discover` (CLI, standalone page, the Mac) never moves
  it, so two machines can't make the clocks flap. Root helper
  `cameras_cpp/scripts/tennis-set-time-source` + sudoers rule, installed by the
  deploy; chrony uses `sourcedir /etc/chrony/sources.d`.
  `camera_status.py --claim-clock` for use without the processing program.
- (D) `cameras.json` (repo root): hostname → id/position/stream_port + `ips` hints.
  The Pi looks itself up by hostname; an unknown hostname runs "unassigned"
  (answers discovery, refuses play). The deploy removes `camera.conf` /
  `system_config.json` on the Pis. `system_config*.json` remain only for the
  legacy C program (`deploy_cameras.sh`).
- Central: no IP check; commands go to the address each Pi answered from
  (`CameraInfo.ip`); silent Pis are pinged at every hint.
- (G, early) `deploy_cameras_cpp.sh` takes its targets from a discovery pass.
- Sensor: a missing/broken sensor no longer crash-loops the service; the
  reply says `"sensor":"missing"` with the libcamera error and the status view
  shows "camera sensor not detected → reseat the ribbon cable…". (Not yet seen
  on hardware: pi-camera-4's sensor is answering again.)
- Status view: shows the 5 GHz link when connected (it carries the stream), and
  labels `wlan_24g`/`wlan_5g` correctly.
- Verified on all 6 Pis: deploy with no IPs, `--claim-clock` → all synced
  (≤ 0.02 ms) to 192.168.18.46, `play` from this machine → RTP from all six to
  `192.168.18.46:500x`. Tests: `cameras_cpp/tests/control_test.cpp`,
  `processing/test_camera_status.py`.
- Not yet tested: switching the Pis between the home and court networks.

**Deploy speed (2026-12-03).** uvgRTP is now built once per Pi into
`~/uvgrtp-v4.0.1` (`cameras_cpp/scripts/build_uvgrtp.sh`, run by the deploy script)
and linked as a prebuilt library, so a `CMakeLists.txt` change no longer recompiles
it (~4 min → 1 s). The deploy script runs all Pis in parallel, one log per Pi
(`--serial` for the old behaviour). A typical deploy of all Pis: ~40 s
(was ~4 min per Pi, one after another).

**pi-camera-4 (2026-12-03).** Pi boots, but the OV9281 doesn't answer on I²C:
`ov9282 10-0060: fail to write MIPI_CTRL00 … probe failed with error -5`, every boot,
and on a manual re-probe; a reboot didn't help. It recorded fine on 2026-09-15.
Suspect ribbon cable or sensor → reseat, then swap the cable, then swap the sensor. It
also dropped off wifi ~10 min after the reboot. "Sensor missing" is now reported in
the status reply (Phase 2). Later the same day its sensor was answering again.

## Testing

- Unit: status-JSON parse, identity map, pre-record rules (pure Python).
- Protocol: fake Pi responder (Python UDP) on localhost so discovery and the status view
  can be tested without hardware.
- Hardware acceptance: switch the Pis between the home and court networks with **no
  redeploy**. All 6 should show `ready` with clock synced within 60s of boot.

## Decisions & findings (2026-12-03)

- **Operator interface → web page** served by the central machine (status table
  + previews; phone-friendly at the court). Previews are re-served from frames
  the central machine has already decoded (MJPEG, ~640px, ~10fps), so the Pis'
  wifi load and encoder are unchanged. If MJPEG lag is a problem, move to WebRTC later.
- **Wifi:** the Pis pick networks by priority from `/boot/firmware/network_config.txt`
  (`pi-wifi-setup.md`): `tennis-line-caller` (3, wlan_5g 5 GHz) > `Rumah-5G`
  (2, wlan_5g) > `Rumah-2.4G` (1, wlan_24g onboard, failover). Static IP on one
  profile, DHCP on the rest → a Pi's IP depends on which network it joined, which
  is one more reason for broadcast discovery.
- **Hardware:** only pi-camera-0 and pi-camera-5 have the T2U Nano (5 GHz,
  wlan_5g). The other four use onboard 2.4 GHz wifi only. On 2026-12-03 all six were on
  `Rumah-2.4G`. The status view should show the active interface/band per Pi.
- **IPs are static by choice**, set by hand with `nmcli` on each Pi so the operator
  can reach them easily. Keep that: discovery doesn't depend on it, and static
  IPs stay useful for ssh. The plan just stops *requiring* the central machine's IP
  to be fixed.
- **Status signal → onboard ACT LED** (`/sys/class/leds/ACT`), no extra
  hardware. Plus an "identify" action that blinks one Pi's LED.
- **Bluetooth:** Pi Zero 2 W has BT 4.2/BLE (`hci0` active). It shares the
  radio with 2.4 GHz wifi, so disable it while cameras run on the 2.4 GHz
  failover. Possible later use: BLE wifi-rescue/provisioning from a phone.

## Open questions

None. (LED is visible through the enclosures; IPs stay static.)
