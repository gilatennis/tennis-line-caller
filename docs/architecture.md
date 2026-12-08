# Tennis Electronic Line Calling – System Architecture

## 1. High-Level Architecture

Multiple low-latency edge cameras (Raspberry Pi) handle capture and transport.
A central GPU machine handles analysis and decision making.

Design principle: **low latency + selective intelligence beats brute-force processing.**

## 2. Camera & Edge (Raspberry Pi) Configuration

Capture parameters: 1280×720, **60fps** streamed by `cameras_cpp` (sensor can do 90fps,
the Pi Zero 2 W encoder cannot), NV12, exposure=1500µs, gain=1, manual.
Frame-rate decision and what it means for processing: `docs/roadmap.md` ("Frame rate").
Full GStreamer pipeline and sensor specs: see `docs/camera-settings.md`.

## 3. Transport Layer

Protocol: RTP over UDP. Codec: H.264. Bitrate: 2 Mbps per camera.
Total bandwidth: ~13 Mbps for 6 cameras (with RTP/UDP overhead). Not a bottleneck.

## 4. Central Processing Machine

GPU: AMD Radeon RX 6700 XT. Decode: hardware H.264 (VCN/VAAPI).
Can decode 6× 720p60 easily. Bottleneck is inference strategy, not raw compute.

## 5. YOLO Strategy

YOLO is used as a validator, not a trigger. See `docs/async-detector-refactor.md`
for the current async inference design. Pre-filter design: see
`docs/cpu-pre-filter-plan.md`.

## 6. Key Design Principles

- Temporal precision > spatial precision
- Low-latency capture is sacred
- Streaming never touches the decision path
- YOLO validates events; it does not search blindly
- CPU filters cheap signals, GPU confirms complex ones

## 7. Scalability

Scales cleanly to 6+ cameras. Avoids exponential GPU growth. Adding cameras
means tuning inference rate, not rewriting architecture.

## 8. Why This Design Works for Tennis ALCS

Tennis ball motion is fast, small, predictable. Line events are temporally
sparse. Most frames do not require ML inference. Physics + timestamps matter
more than raw resolution.
