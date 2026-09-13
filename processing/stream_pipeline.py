"""Stream pipeline: receiver → detector → recorder → display chain.

Two read modes, selected by `sync_enabled`:
  - sync enabled  → display/detector read synchronized groups from the
                    FrameSynchronizer (frames aligned to a shared capture time).
  - sync disabled → display/detector eagerly read each camera's latest frame,
                    unsynchronized.

Recording follows the same frame group the display/detector sees: each tick
hands one synchronized group to the recorder, so frame *i* in every camera's
file is the same real-world instant.
"""

import threading
import time
from typing import Optional

from stream_receiver import MultiStreamReceiver
from recorder import RecordingManager
from display_manager import DisplayManager
from ball_detector import BallDetector
from synchronizer import FrameSynchronizer


class StreamPipeline:
  def __init__(
    self,
    receiver: MultiStreamReceiver,
    recorder: RecordingManager,
    display: DisplayManager,
    ball_detector: Optional[BallDetector] = None,
    synchronizer: Optional[FrameSynchronizer] = None,
    sync_debug: bool = False,
    sync_enabled: bool = False,
    live: bool = False,
  ):
    self.receiver = receiver
    self.recorder = recorder
    self.display = display
    self.ball_detector = ball_detector
    self.synchronizer = synchronizer if synchronizer is not None else FrameSynchronizer()
    self.sync_debug = sync_debug
    self.sync_enabled = sync_enabled
    self.live = live
    self._tick = 0
    self._consume_running = False
    self._consume_thread: Optional[threading.Thread] = None

  def start(self) -> None:
    """Start the frame-consumer thread (live mode).

    Drains incoming frames into the cache/synchronizer continuously so they
    stay fresh regardless of the display tick rate.
    """
    if not self.live or self._consume_thread is not None:
      return
    self._consume_running = True
    self._consume_thread = threading.Thread(target=self._consume_loop, daemon=True)
    self._consume_thread.start()

  def _consume_loop(self) -> None:
    while self._consume_running:
      # Drain arrivals into the cache/synchronizer; recording is driven by the
      # synchronized group on each display tick, not by raw arrivals.
      self.receiver.update_frames(
        self.synchronizer if self.sync_enabled else None
      )
      time.sleep(0.001)

  def _current_frame_objs(self) -> dict:
    """Latest frame group: synchronized groups or eager per-camera frames."""
    if self.sync_enabled:
      return self.synchronizer.get_synchronized_frame_objs()
    return self.receiver.get_all_frame_objs()

  def _log_sync_debug(self, frame_objs: dict) -> None:
    report = self.synchronizer.sync_status()
    deltas = report["per_cam_delta_ns"]
    parts = " ".join(
      f"cam{c}={d / 1e6:+.1f}ms" for c, d in sorted(deltas.items())
    )
    # Cameras known to the receiver but with no buffer entry in the
    # synchronizer have never delivered a frame.
    buffered = set(frame_objs.keys())
    no_frames = sorted(set(self.receiver.receivers.keys()) - buffered)
    no_frames += report["no_frames"]
    print(
      f"[sync] maxΔ={report['max_delta_ns'] / 1e6:.1f}ms "
      f"offline={report['offline'] or '[]'} "
      f"no_frames={no_frames or '[]'} {parts}"
    )
    diag = self.receiver.diag_info()
    diag_parts = []
    for cid in sorted(diag):
      offset_ms, fps = diag[cid]
      off = f"{offset_ms / 1e3:+.1f}s" if offset_ms is not None else "?"
      diag_parts.append(f"cam{cid} fps={fps:.0f} off={off}")
    print("[diag] " + " | ".join(diag_parts))

  def tick(self) -> int:
    if not self.live:
      self.receiver.update_frames(
        self.synchronizer if self.sync_enabled else None
      )
    frame_objs = self._current_frame_objs()
    frames = {cid: (f.data if f is not None else None) for cid, f in frame_objs.items()}

    if self.sync_debug and self.sync_enabled and self._tick % 60 == 0:
      self._log_sync_debug(frame_objs)

    detections = None
    if self.ball_detector is not None:
      detections = self.ball_detector.process(frames, self._tick)
    self._tick += 1

    # Record the same synchronized group the display/detector sees, so frame i
    # in every camera's file is the same real-world instant.
    if self.recorder.is_recording:
      self.recorder.write_synced_group(frame_objs)
    return self.display.render_and_poll_key(
      frames,
      recording_elapsed=self.recorder.get_elapsed_time(),
      detections=detections,
    )

  def set_paused(self, paused: bool) -> None:
    self.receiver.set_paused(paused)

  def step_forward(self) -> None:
    self.receiver.step_forward()

  def step_backward(self) -> None:
    self.receiver.step_backward()

  def step_forward_n(self, n: int) -> None:
    self.receiver.step_forward_n(n)

  def step_backward_n(self, n: int) -> None:
    self.receiver.step_backward_n(n)

  def set_recording_state(self, is_recording: bool) -> None:
    self.display.set_recording_state(is_recording)

  def stop(self) -> None:
    self._consume_running = False
    if self._consume_thread is not None and self._consume_thread.is_alive():
      self._consume_thread.join(timeout=2.0)
    self._consume_thread = None
    self.receiver.stop_all()
    self.display.close()
    self.synchronizer.reset()