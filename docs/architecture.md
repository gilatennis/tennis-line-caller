# Tennis Electronic Line Calling – System Design Summary

## 1. High-Level Architecture

The system uses multiple low-latency edge cameras (Raspberry Pi) for capture
and a central GPU machine for analysis and decision making.

Design principle:

  Low latency + selective intelligence beats brute-force processing

---

## 2. Camera & Edge (Raspberry Pi) Configuration

Each Raspberry Pi handles only capture and transport, not heavy vision inference.

### Camera Capture Parameters (Locked In)

Resolution   : 1280×720
Frame rate   : 90 fps
Pixel format : NV12
AWB          : Disabled
Exposure     : 1500 us (1/667s), manual
Gain         : 1x analogue

Rationale:
- 720p provides sufficient spatial detail for ball + line
- 90 fps balances temporal resolution with Pi CPU encoding capacity
- NV12 is native ISP output (zero-copy friendly)
- Disabling AWB removes temporal buffering
- Manual exposure (1/667s) freezes tennis ball motion; global shutter
  eliminates rolling shutter distortion but does NOT eliminate motion blur
- Short exposure time minimizes motion blur; adjust `analogue-gain` to compensate for brightness

> **Note:** These values are based on current experiments. Further testing may lead to adjustments,
> or parameters may need to be dynamic depending on court lighting conditions (indoor vs outdoor,
> time of day, artificial lighting variations).

---

### Raspberry Pi GStreamer Pipeline (Reference)
```sh
libcamerasrc awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 !
video/x-raw,format=NV12,width=1280,height=720,framerate=90/1 !
tee name=t

t. ! queue leaky=downstream max-size-buffers=1 !
     appsink name=decision_sink sync=false drop=true max-buffers=1

t. ! queue leaky=downstream max-size-buffers=2 !
     videoconvert !
     x264enc tune=zerolatency speed-preset=ultrafast \
             key-int-max=45 bframes=0 bitrate=2000 !
     rtph264pay config-interval=1 pt=96 !
     udpsink host=<CENTRAL_IP> port=<PORT> sync=false
```

Key properties:
- Leaky queues on both branches prevent backpressure
- Decision path is never blocked by streaming
- Encoding and network are fully decoupled
- Edge latency is minimized and deterministic

---

## 3. Transport Layer

Protocol : RTP over UDP
Codec    : H.264 (low latency)
Bitrate  : 2 Mbps per camera (x264enc bitrate=2000)
Total BW : ~13 Mbps for 6 cameras (including RTP/UDP overhead)

Network bandwidth is not a bottleneck.
Even 2.4 GHz WiFi 4 (~50 Mbps real-world) has ~4x headroom.

---

## 4. Central Processing Machine

GPU : AMD Radeon RX 6700 XT
OS  : Linux
Decode: Hardware H.264 (VCN / VAAPI)

The RX 6700 XT can easily decode 6× 720p90 streams.
The bottleneck is inference strategy, not raw compute.

---

## 5. Why YOLO Is Not Run on Every Frame

Naive approach:

  6 cameras × 90 fps = 540 YOLO inferences/sec  (not realistic)

Problems:
- Unnecessary GPU load
- Increased latency
- Poor scalability

Instead:

  YOLO is used as a validator, not a trigger

---

## 6. Smart Ball-Candidate Detection (CPU Pre-Filter)

Purpose:
Reduce YOLO workload by detecting ball-like motion before inference.

Why naive motion detection fails:
- Players move constantly
- Background is dynamic
- Shadows and net movement trigger false positives

---

### Ball-Candidate Filter (CPU, <1 ms/frame)

Applied per camera:
- Use luma channel (from NV12)
- Frame differencing or background subtraction
- Blob detection

Filter criteria:
- Small object size (ball-scale)
- High velocity
- Plausible trajectory
- Region-of-interest near court lines

Players:
- Too large
- Too slow
- Rejected early

---

## 7. YOLO Inference Strategy (GPU)

YOLO runs selectively, not continuously.

Capture                : 90 fps
Ball-candidate filter  : 45–90 fps
YOLO inference         : ~10–20 fps per camera (average)

Total YOLO load:
  ~60–120 FPS across 6 cameras

This is well within RX 6700 XT capability.

---

## 8. End-to-End Latency Budget

Camera capture (Pi) : ~11.1 ms (at 90fps)
Network + decode    : ~10 ms
CPU pre-filter      : ~1 ms
YOLO inference      : ~5–10 ms

Total:
  ~40–50 ms end-to-end latency

This is below ball flight times near the line
and well within ALCS requirements.

---

## 9. Key Design Principles (Locked In)

- Temporal precision > spatial precision
- Low-latency capture is sacred
- Streaming never touches the decision path
- YOLO validates events; it does not search blindly
- CPU filters cheap signals, GPU confirms complex ones

---

## 10. Scalability

This architecture:
- Scales cleanly to 6+ cameras
- Avoids exponential GPU growth
- Allows adding cameras by tuning inference rate

---

## 11. Why This Design Works for Tennis ALCS

- Tennis ball motion is fast, small, and predictable
- Line events are temporally sparse
- Most frames do not require ML inference
- Physics + timestamps matter more than raw resolution

---

Status:
- Capture pipeline validated
- Latency optimized and measured
- Hardware constraints understood
- Scalable multi-camera architecture locked


