"""Stream pipeline: receiver → recorder → display chain."""

from stream_receiver import MultiStreamReceiver
from recorder import RecordingManager
from display_manager import DisplayManager


class StreamPipeline:
  def __init__(
    self,
    receiver: MultiStreamReceiver,
    recorder: RecordingManager,
    display: DisplayManager,
  ):
    self.receiver = receiver
    self.recorder = recorder
    self.display = display

  def tick(self) -> int:
    self.receiver.update_frames()
    frames = self.receiver.get_all_frames()
    self.recorder.write_frames(frames)
    return self.display.render_and_poll_key(frames, recording_elapsed=self.recorder.get_elapsed_time())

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
    self.receiver.stop_all()
    self.display.close()
