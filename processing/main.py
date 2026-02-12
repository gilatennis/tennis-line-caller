#!/usr/bin/env python3
"""
Tennis Line Caller - Processing Program

Main orchestrator that:
1. Discovers available cameras via ping
2. Sends 'play' command to start streaming
3. Receives RTP/H264 streams via GStreamer
4. Displays all streams in a grid layout
5. Handles graceful shutdown on Ctrl+C

Usage:
  python main.py

Controls:
  q - Quit
  s - Stop all cameras
  p - Play/start all cameras
  d - Toggle discovery status display
  r - Force rediscovery of cameras
  R - Toggle recording (Shift+R)
"""

import os
os.environ['QT_QPA_PLATFORM'] = 'xcb'  # Force X11 backend to avoid Wayland issues

import sys
import signal
import time
import threading #FIXME: not used
from typing import Optional

from camera_discovery import CameraDiscovery, CameraInfo
from camera_controller import CameraController
from stream_receiver import MultiStreamReceiver
from display_manager import DisplayManager
from recorder import RecordingManager


class ProcessingProgram:
  """Main orchestrator for the processing program."""
  
  def __init__(self, 
        discovery_interval: float = 5.0,
        display_fps: int = 30):
    """
    Initialize processing program.
    
    Args:
      discovery_interval: Seconds between camera discovery checks
      display_fps: Target display refresh rate
    """
    self.discovery_interval = discovery_interval
    self.display_fps = display_fps
    self.frame_delay = 1.0 / display_fps
    
    # Components
    self.discovery: Optional[CameraDiscovery] = None
    self.controller: Optional[CameraController] = None
    self.receiver: Optional[MultiStreamReceiver] = None
    self.display: Optional[DisplayManager] = None
    self.recording_manager = RecordingManager()
    
    # State
    self.is_running = False
    self.is_streaming = False
    self.show_discovery_status = False
    self.stopped_by_user = False  # Flag to prevent auto-restart after 's' command
    self.available_cameras: list[CameraInfo] = []
    
    # Setup signal handlers
    signal.signal(signal.SIGINT, self._signal_handler)
    signal.signal(signal.SIGTERM, self._signal_handler)
  
  def _signal_handler(self, signum, frame):
    """Handle shutdown signals gracefully."""
    print(f"\nReceived signal {signum}, shutting down...")
    self.stop()
    sys.exit(0)
  
  def _print_help(self) -> None:
    """Print help message."""
    print("\n" + "="*60)
    print("Tennis Line Caller - Processing Program")
    print("="*60)
    print("\nIMPORTANT: Click on the video window to give it focus")
    print("before using keyboard commands!\n")
    print("Controls:")
    print("  q - Quit")
    print("  s - Stop all cameras")
    print("  p - Play/start all cameras")
    print("  d - Toggle discovery status display")
    print("  r - Force rediscovery of cameras")
    print("  R - Toggle recording (Shift+R)")
    print("  h - Show this help")
    print("\n" + "="*60 + "\n")
  
  def discover_cameras(self) -> None:
    assert self.discovery is not None

    """Perform camera discovery."""
    print("\n--- Discovering cameras ---")
    self.available_cameras = self.discovery.discover()
    
    if self.show_discovery_status:
      self.discovery.print_status()
    else:
      print(f"Found {len(self.available_cameras)} available cameras")
  
  def start_streaming(self) -> None:
    assert self.discovery is not None
    assert self.controller is not None

    """Start streaming from all available cameras."""
    if self.is_streaming:
      print("Already streaming")
      return
    
    if not self.available_cameras:
      print("No cameras available to stream")
      return
    
    print("\n--- Starting streaming ---")
    
    # Stop discovery temporarily to avoid network interference
    self.discovery.set_streaming_state(True)
    
    # Send play command to all cameras
    print("Sending 'play' command to cameras...")
    self.controller.start_streaming(self.available_cameras)
    
    # Wait a moment for cameras to start streaming
    time.sleep(1.0)
    
    # Setup stream receivers
    print("Setting up stream receivers...")
    self.receiver = MultiStreamReceiver()
    self.receiver.add_cameras(self.available_cameras)
    self.receiver.start_all()
    
    # Setup display
    print("Setting up display...")
    self.display = DisplayManager()
    self.display.add_cameras(self.available_cameras)
    
    self.is_streaming = True
    print("Streaming started!")
  
  def stop_streaming(self) -> None:
    """Stop streaming from all cameras."""
    if not self.is_streaming:
      return

    print("\n--- Stopping streaming ---")

    # Stop recording if active
    if self.recording_manager.is_recording:
      self.recording_manager.stop_recording()
      if self.display:
        self.display.set_recording_state(False)

    # Send stop command
    if self.controller and self.available_cameras:
      print("Sending 'stop' command to cameras...")
      self.controller.stop_streaming(self.available_cameras)
    
    # Stop receivers
    if self.receiver:
      print("Stopping stream receivers...")
      self.receiver.stop_all()
      self.receiver = None
    
    # Close display
    if self.display:
      print("Closing display...")
      self.display.close()
      self.display = None
    
    # Resume discovery
    if self.discovery:
      self.discovery.set_streaming_state(False)
    
    self.is_streaming = False
    print("Streaming stopped")
  
  def run_display_loop(self) -> None:
    """Main display loop."""
    print("\nStarting display loop (press 'h' for help, 'q' to quit)...\n")
    
    while self.is_running and self.is_streaming:
      # Update frames from receivers
      if self.receiver:
        self.receiver.update_frames()
        frames = self.receiver.get_all_frames()
      else:
        frames = {}
      
      # Write frames to recorder if active
      if self.recording_manager.is_recording:
        self.recording_manager.write_frames(frames)

      # Display frames
      if self.display:
        recording_elapsed = None
        if self.recording_manager.is_recording:
          recording_elapsed = self.recording_manager.get_elapsed_time()
        key = self.display.show(frames, recording_elapsed=recording_elapsed)

        # Handle keyboard input (key will be 255 if no key pressed)
        if key == ord('q'):
          print("\nQuit requested")
          self.is_running = False  # Signal to quit the entire program
          break
        elif key == ord('s'):
          print("\nStop requested - cameras stopped, waiting for command...")
          self.stopped_by_user = True  # Set flag to prevent auto-restart
          self.stop_streaming()
          return  # Return to main loop in stopped state
        elif key == ord('p'):
          print("\nPlay requested (already playing)")
        elif key == ord('d'):
          self.show_discovery_status = not self.show_discovery_status
          print(f"\nDiscovery status display: {'ON' if self.show_discovery_status else 'OFF'}")
          # Show discovery status immediately
          if self.discovery:
            self.discovery.print_status()
        elif key == ord('r'):
          print("\nRediscovery requested")
          self.stopped_by_user = False  # Clear flag to allow auto-discovery
          self.stop_streaming()
          break
        elif key == ord('R'):
          if self.recording_manager.is_recording:
            self.recording_manager.stop_recording()
            self.display.set_recording_state(False)
          else:
            self.recording_manager.start_recording(
              self.available_cameras, fps=self.display_fps
            )
            self.display.set_recording_state(True)
        elif key == ord('h'):
          self._print_help()
      
      # Maintain frame rate
      time.sleep(self.frame_delay)
  
  def run(self) -> None:
    """Main run loop."""
    print("\n" + "="*60)
    print("Tennis Line Caller - Processing Program")
    print("="*60)
    
    # Initialize components
    print("\nInitializing...")
    self.discovery = CameraDiscovery(discovery_interval=self.discovery_interval)
    self.controller = CameraController()
    
    # Start periodic discovery
    self.discovery.start_periodic_discovery()
    
    self.is_running = True
    self._print_help()
    
    try:
      while self.is_running:
        # Discovery phase (when not streaming)
        if not self.is_streaming:
          self.discover_cameras()
          
          if self.available_cameras:
            # Start streaming
            self.start_streaming()
            
            # Run display loop
            self.run_display_loop()
            
            # After display loop exits, we're not streaming anymore
            # Check if we should quit
            if not self.is_running:
              break
            # Check if we should stay in stopped state (user pressed 's')
            if self.stopped_by_user:
              print("\nCameras stopped. Commands: [r]ediscover, [q]uit")
              # Wait for user input from stdin
              while self.is_running and not self.is_streaming:
                try:
                  cmd = input("Enter command: ").strip().lower()
                  if cmd == 'q':
                    self.is_running = False
                    break
                  elif cmd == 'r':
                    self.stopped_by_user = False  # Clear flag to allow discovery
                    break
                  elif cmd == 'h':
                    print("Commands: [r]ediscover, [q]uit")
                  else:
                    print("Unknown command. Use 'r' to rediscover or 'q' to quit.")
                except EOFError:
                  break
                except KeyboardInterrupt:
                  self.is_running = False
                  break
          else:
            print("No cameras available. Retrying in 5 seconds...")
            print("(Press Ctrl+C to quit)")
            time.sleep(5.0)
        else:
          # Shouldn't reach here normally
          self.stop_streaming()
    
    except KeyboardInterrupt:
      print("\n\nInterrupted by user")
    finally:
      self.stop()
  
  def stop(self) -> None:
    """Clean shutdown."""
    print("\nShutting down...")
    self.is_running = False
    
    # Stop streaming if active
    self.stop_streaming()
    
    # Stop discovery
    if self.discovery:
      self.discovery.stop_periodic_discovery()
      self.discovery = None
    
    # Close controller
    if self.controller:
      self.controller.close()
      self.controller = None
    
    print("Shutdown complete. Goodbye!")


def main():
  """Entry point."""
  program = ProcessingProgram()
  program.run()


if __name__ == "__main__":
  main()
