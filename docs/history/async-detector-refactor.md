# Async Python Refactor — Ball Detection

> **Note (2026-12-08):** numbers below assume 90 fps. The system now streams **60 fps**
> (tick 16.7 ms; 6 cams × 60 fps = 360 detector runs/s, 7.2× over the measured ~50/s).
> See `docs/roadmap.md` ("Frame rate"). Deferred to Phase 6.

## Benchmark

RX 6700 XT, ROCm 6.3, PyTorch 2.7.0+rocm6.3, best.pt, 100 runs/cell:

| imgsz | mean (ms) | p95 (ms) | fits 11.11ms tick |
|-------|-----------|----------|-------------------|
| 960   | 18.87     | 19.77    | no                |
| 1280  | 19.86     | 20.68    | no                |

1280 only ~5% slower than 960 but recovers ~10-15% small-ball recall. Always 1280.

## GPU Throughput Ceiling

Single GPU runs 1 forward pass at a time. Worker = **50 inf/sec total across all cameras**.

| Scenario | Per-cam rate | Handoff lag |
|----------|--------------|-------------|
| Round-robin, 6 cams | 8.3 Hz | ~120ms |
| Pre-filter candidate-driven, 1 cam | 50 Hz | ~12ms |
| 90fps every-frame, 6 cams | need 540 inf/sec | impossible (10.8× over budget) |

At 12 m/s ball speed, 120ms handoff = 1.5m of travel. **Unacceptable for line-calling.**
This is why `docs/cpu-pre-filter-plan.md` is **REQUIRED** in combination with this refactor.

## Architecture

- Worker thread owns YOLO inference loop
- Per-cam `queue.Queue(maxsize=1)`: always-latest, drop new frame if busy
- Cache dict `cam_id -> latest detections`, guarded by `threading.Lock`
- `process()` enqueues, returns cached dets or tracker predict
- Candidate-driven (post pre-filter): worker pulls from priority queue
  based on pre-filter blob score, not round-robin
- `torch.cuda.synchronize()` in worker after each predict

## Latency after refactor

- Tick: ~1-2ms — fits 11ms budget
- Detection: 20ms off-thread at imgsz=1280
- Capture-to-overlay lag: ~30-40ms
- Per-cam detection rate: 50 Hz (with pre-filter) or 8.3 Hz (round-robin only)
- Camera handoff lag: ~12ms (with pre-filter) or ~120ms (round-robin only)
- Full 1280 recall preserved

## Build order

1. Async refactor (this doc) — 2-3 days
2. Pre-filter integration — see `docs/cpu-pre-filter-plan.md`
