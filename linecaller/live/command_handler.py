"""Keyboard + stdin command dispatch."""

from dataclasses import dataclass


@dataclass
class Command:
  action: str


def handle_display_key(key: int) -> Command:
  if key == ord("q"):
    return Command("quit")
  elif key == ord("s"):
    return Command("stop")
  elif key == ord("p"):
    return Command("play")
  elif key == ord("d"):
    return Command("toggle_discovery")
  elif key == ord("r"):
    return Command("rediscover")
  elif key == ord("c"):
    return Command("toggle_recording")
  elif key == ord("v"):
    return Command("toggle_detection")
  elif key == ord("h"):
    return Command("help")
  elif key == ord(" "):
    return Command("pause_toggle")
  elif key == ord("."):
    return Command("step_forward")
  elif key == ord(","):
    return Command("step_backward")
  elif key == ord(">"):
    return Command("step_forward_10")
  elif key == ord("<"):
    return Command("step_backward_10")
  # NOTE: live exposure/gain tuning keys (= - + _ ] [ a 0-5) are commented out
  # while cameras_cpp does not implement `gain=`/`exposure=` control commands.
  # Re-enable when cameras_cpp supports runtime exposure/gain control.
  return Command("none")


def handle_stdin_cmd(cmd_str: str) -> Command:
  cmd = cmd_str.strip().lower()
  if cmd == "q":
    return Command("quit")
  elif cmd == "r":
    return Command("rediscover")
  elif cmd == "h":
    return Command("help")
  return Command("none")


def print_help(simulate: bool = False) -> None:
  print("\n" + "=" * 60)
  print("Tennis Line Caller - Processing Program")
  print("=" * 60)
  print("\nIMPORTANT: Click on the video window to give it focus")
  print("before using keyboard commands!\n")
  print("Controls:")
  print("  q - Quit")
  print("  p - Play/start playback")
  print("  c - Toggle recording")
  if simulate:
    print("  Space - Pause/resume playback")
    print("  . - Next frame (when paused)")
    print("  ,  - Previous frame (when paused)")
    print("  > (Shift+.)  - Skip 10 frames forward (when paused)")
    print("  < (Shift+,)  - Skip 10 frames backward (when paused)")
  else:
    print("  s - Stop all cameras")
    print("  d - Toggle discovery status display")
    print("  r - Force rediscovery of cameras")
    print("  v - Toggle ball detection (YOLO)")
    # NOTE: exposure/gain tuning keys (= - + _ ] [ 0-5 a) are hidden while
    # cameras_cpp does not implement `gain=`/`exposure=` control commands.
  print("  h - Show this help")
  print("\n" + "=" * 60 + "\n")
