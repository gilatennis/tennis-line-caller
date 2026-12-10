"""Stream pipeline: receiver → detector → recorder → display chain.

The pipeline no longer knows *how* frames are aligned - it owns a
`synchronizer` (a `SyncStrategy`) and always asks it for the next group(s):

  - the receiver feeds every arrival into the synchronizer (`on_frame`),
  - each display tick pulls finalized groups (`get_synchronized_frames`),
  - the recorder writes exactly those groups, so frame *i* in every camera's
    file corresponds to the same real-world instant.

Most strategies emit one group per tick; the timestamp-grid strategy can emit
several (or none while its watermark warms up), so `tick` handles a list.
Every group is recorded, so the recording runs at the grid's slot rate (the
camera rate) regardless of the display tick. Only the newest group per tick
goes to the detector and display, which cannot keep up with every group.
"""

import threading
import time
from typing import Optional

from linecaller.detect.ball_detector import BallDetector
from linecaller.live.display_manager import DisplayManager
from linecaller.live.recorder import RecordingManager
from linecaller.live.stream_receiver import MultiStreamReceiver
from linecaller.live.synchronizer import SyncStrategy


class StreamPipeline:
    def __init__(
        self,
        receiver: MultiStreamReceiver,
        recorder: RecordingManager,
        display: DisplayManager,
        synchronizer: SyncStrategy,
        ball_detector: Optional[BallDetector] = None,
        sync_debug: bool = False,
        live: bool = False,
    ):
        self.receiver = receiver
        self.recorder = recorder
        self.display = display
        self.ball_detector = ball_detector
        self.synchronizer = synchronizer
        self.sync_debug = sync_debug
        self.live = live
        self._tick = 0
        self._consume_running = False
        self._consume_thread: Optional[threading.Thread] = None
        # Last frames rendered, reused on ticks with no finalized group (grid
        # watermark warming up) so the display window stays alive.
        self._last_frames: dict[int, Optional[object]] = {}

    def start(self) -> None:
        """Start the frame-consumer thread (live mode).

        Drains incoming frames into the synchronizer continuously so they stay
        fresh regardless of the display tick rate.
        """
        if not self.live or self._consume_thread is not None:
            return
        self._consume_running = True
        self._consume_thread = threading.Thread(target=self._consume_loop, daemon=True)
        self._consume_thread.start()

    def _consume_loop(self) -> None:
        while self._consume_running:
            # Drain arrivals into the synchronizer; recording is driven by the
            # finalized groups on each display tick, not by raw arrivals.
            self.receiver.update_frames(self.synchronizer)
            time.sleep(0.001)

    def _log_sync_debug(self) -> None:
        for line in self.synchronizer.debug_lines(self._last_frames, self.receiver):
            print(line)

    def tick(self) -> int:
        if not self.live:
            self.receiver.update_frames(self.synchronizer)
        groups = self.synchronizer.get_synchronized_frames()

        if self.sync_debug and self._tick % 60 == 0:
            self._log_sync_debug()

        key = -1
        if not groups:
            # Nothing finalized yet (e.g. grid watermark still warming up). Keep the
            # display responsive with the last known frames.
            key = self.display.render_and_poll_key(
                self._last_frames,
                recording_elapsed=self.recorder.get_elapsed_time(),
                detections=None,
            )

        # Record every finalized group, so frame i in every camera's file is the
        # same real-world instant and the file runs at the full group rate.
        if self.recorder.is_recording:
            for frame_objs in groups:
                self.recorder.write_synced_group(frame_objs)

        if groups:
            frame_objs = groups[-1]
            frames = {cid: (f.data if f is not None else None) for cid, f in frame_objs.items()}

            detections = None
            if self.ball_detector is not None:
                detections = self.ball_detector.process(frames, self._tick)
            self._tick += 1

            self._last_frames = frames
            key = self.display.render_and_poll_key(
                frames,
                recording_elapsed=self.recorder.get_elapsed_time(),
                detections=detections,
            )
        return key

    def recording_fps(self) -> Optional[float]:
        """Rate of recorded groups, or None if tick-paced (eager/median)."""
        return self.synchronizer.output_fps

    def flush_recording(self) -> None:
        """Finalize buffered groups and write them before recording stops.

        The grid strategy holds frames behind a watermark; without this the last
        ~watermark-delay of a recording would be lost.
        """
        if not self.recorder.is_recording:
            return
        for group in self.synchronizer.flush():
            self.recorder.write_synced_group(group)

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
