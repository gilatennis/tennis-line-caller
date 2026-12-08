# WiFi Bandwidth Analysis

> Historical (frozen 2026-12-08). Measured for the legacy C app; still the reference for 6 × 5 Mbps on the court router. Current setup: `docs/pi-setup.md`.

Confidence note for the 2+4 camera split: 2 cameras on 5 GHz, 4 on 2.4 GHz.

## Router spec

| Band | Standard | PHY rate | Notes |
|------|----------|----------|-------|
| 5 GHz | 802.11ax (Wi-Fi 6) | 1201 Mbps | 80 MHz, 2 spatial streams, 1024-QAM |
| 2.4 GHz | 802.11ax | 300 Mbps | 40 MHz, AX1500-class radio |

- AX1500 = 1201 (5 GHz) + 300 (2.4 GHz) ≈ 1500 Mbps sticker total.
- Gigabit WAN/LAN ports.

## Client limit (the real bottleneck)

Each camera uses a **TP-Link T2U Nano (AC600)**, an 802.11ac (Wi-Fi 5) 1x1 adapter:

- Does **not** support Wi-Fi 6 (no OFDMA, no 1024-QAM, no UL MU-MIMO) — negotiates at 802.11ac rates only.
- **1x1** caps a single camera at **433 Mbps PHY** on 5 GHz and **150 Mbps PHY** on 2.4 GHz.
- The router's 2-stream 1201 Mbps is unreachable by any single camera.

## Real-world aggregate capacity

PHY rates are not throughput. Half-duplex CSMA/CA, preamble/ACK overhead, and
airtime fairness cost ~40-50%:

| Band | Practical aggregate ceiling |
|------|-----------------------------|
| 5 GHz | ~500-700 Mbps (all clients) |
| 2.4 GHz | ~60-100 Mbps (all clients) |

## Measured per-camera load

`processing/bandwidth_monitor.py` on the live stream (2 cameras, on-wire bytes):

- ~5 Mbps per camera average (incl. RTP/UDP/IP overhead)
- ~7-8 Mbps worst case during IDR/keyframe bursts

## Utilization — 2 on 5 GHz + 4 on 2.4 GHz

| Band | Cameras | Avg load | Burst load | Ceiling | Utilization |
|------|---------|----------|------------|---------|-------------|
| 5 GHz | 2 | ~10 Mbps | ~16 Mbps | ~500-700 Mbps | ~2% |
| 2.4 GHz | 4 | ~20 Mbps | ~30 Mbps | ~60-100 Mbps | ~20-30% (50% burst) |

**Conclusion: the AP has ample bandwidth for the 2+4 split.**

- 5 GHz is effectively idle at this load.
- 2.4 GHz sits at ~20-30% average, up to ~50% at burst — comfortable in a
  clean 2.4 GHz environment; the marginal case is heavy interference or
  retransmission-heavy conditions, not raw throughput.

## Operational caveat (bandwidth is not the binding constraint)

This math assumes cameras actually stay on their assigned bands. The current
`docs/pi-wifi-setup.md` configures 5 GHz as primary and 2.4 GHz as failover
(one active at a time). Supporting 2+4 requires:

1. Both band connections active simultaneously (not failover).
2. Separate SSIDs per band so the router/band-steering can't override the
   assignment.
3. Central node reachable from all cameras regardless of band.
