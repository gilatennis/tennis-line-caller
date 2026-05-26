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
  elif key == ord("="):
    return Command("gain_up")
  elif key == ord("-"):
    return Command("gain_down")
  elif key == ord("+"):
    return Command("gain_big_up")
  elif key == ord("_"):
    return Command("gain_big_down")
  elif key == ord("]"):
    return Command("exposure_up")
  elif key == ord("["):
    return Command("exposure_down")
  elif key == ord("a"):
    return Command("select_all_cameras")
  elif key == ord("0"):
    return Command("select_camera_0")
  elif key == ord("1"):
    return Command("select_camera_1")
  elif key == ord("2"):
    return Command("select_camera_2")
  elif key == ord("3"):
    return Command("select_camera_3")
  elif key == ord("4"):
    return Command("select_camera_4")
  elif key == ord("5"):
    return Command("select_camera_5")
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
    print("  = / -          - Gain +0.5 / -0.5 on selected camera(s)")
    print("  + / _          - Gain +2.0 / -2.0 (big jump)")
    print("  ] / [          - Exposure +500 / -500 on selected camera(s)")
    print("  0-5            - Select specific camera for tuning")
    print("  a              - Select all cameras")
  print("  h - Show this help")
  print("\n" + "=" * 60 + "\n")
