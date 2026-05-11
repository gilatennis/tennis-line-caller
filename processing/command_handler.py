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
  elif key == ord("h"):
    return Command("help")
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


def print_help() -> None:
  print("\n" + "=" * 60)
  print("Tennis Line Caller - Processing Program")
  print("=" * 60)
  print("\nIMPORTANT: Click on the video window to give it focus")
  print("before using keyboard commands!\n")
  print("Controls:")
  print("  q - Quit")
  print("  s - Stop all cameras")
  print("  p - Play/start all cameras")
  print("  d - Toggle discovery status display")
  print("  r - Force rediscovery of cameras")
  print("  c - Toggle recording")
  print("  h - Show this help")
  print("\n" + "=" * 60 + "\n")
