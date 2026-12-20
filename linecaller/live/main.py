#!/usr/bin/env python3
"""
Tennis Line Caller - Processing Program

Thin orchestrator coordinating discovery, streaming, display, and recording.
"""

import argparse
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from linecaller.detect.ball_detector import BallDetector
from linecaller.detect.ball_tracker import BallTracker
from linecaller.live import simulation, status_server
from linecaller.live.app_state import AppState
from linecaller.live.camera_controller import CameraController
from linecaller.live.camera_discovery import CameraDiscovery, CameraInfo
from linecaller.live.command_handler import Command, handle_display_key, print_help
from linecaller.live.display_manager import PygameDisplayManager
from linecaller.live.ntp_server import SntpServer
from linecaller.live.recorder import RecordingManager
from linecaller.live.stream_pipeline import StreamPipeline
from linecaller.live.stream_receiver import MultiStreamReceiver
from linecaller.live.synchronizer import make_sync_strategy
from linecaller.paths import MODEL_WEIGHTS

DEFAULT_MODEL_PATH = str(MODEL_WEIGHTS)


@dataclass
class AppConfig:
    discovery_interval: float = 2.0
    display_fps: int = 30
    simulate: bool = False
    session: Optional[str] = None
    detect: bool = False
    track: bool = False
    model_path: str = DEFAULT_MODEL_PATH
    config_path: str = "cameras.json"
    sync_debug: bool = False
    sync_strategy: str = "eager"
    # Live stream fps; sizes the grid slots. None -> receiver default (60).
    stream_fps: Optional[float] = None
    ntp_port: int = 4123
    ntp_host: str = "0.0.0.0"
    # Camera status web page port; 0 disables it.
    status_port: int = 8080

    @property
    def frame_delay(self) -> float:
        return 1.0 / self.display_fps


class ProcessingProgram:
    def __init__(self, config: AppConfig):
        self.config = config
        self.state = AppState.INIT
        self.show_discovery_status = False
        self._paused = False

        self.discovery: Optional[CameraDiscovery] = None
        self.controller: Optional[CameraController] = None
        self.pipeline: Optional[StreamPipeline] = None
        self.recorder = RecordingManager()
        self.ntp_server: Optional[SntpServer] = None
        self.status_server = None

        self.cameras: list[CameraInfo] = []

        self.ball_detector: Optional[BallDetector] = None

        if config.detect or config.track:
            model_path = config.model_path
            tracker = BallTracker() if config.track else None
            self.ball_detector = BallDetector(model_path=model_path, tracker=tracker)
            mode = "with tracking" if tracker else "detection only"
            print(f"Ball detector loaded: {model_path} ({mode})")

    def run(self) -> None:
        print("\n" + "=" * 60)
        print("Tennis Line Caller - Processing Program")
        print("=" * 60)

        if self.config.simulate:
            self._run_simulated()
            return

        self._start_ntp_server()

        print("\nInitializing...")
        self.discovery = CameraDiscovery(
            config_path=self.config.config_path, discovery_interval=self.config.discovery_interval
        )
        self.controller = CameraController()
        self.discovery.start_periodic_discovery()
        self._start_status_page()
        self.state = AppState.DISCOVERING
        print_help(simulate=False)

        try:
            while self.state != AppState.QUIT:
                if self.state == AppState.DISCOVERING:
                    self._discover()
                elif self.state == AppState.STREAMING:
                    self._stream_tick()
                elif self.state == AppState.STOPPED:
                    self._wait_stdin()
                else:
                    break
        except KeyboardInterrupt:
            print("\n\nInterrupted by user")
        finally:
            self._shutdown()

    def _run_simulated(self) -> None:
        assert self.config.session is not None
        cameras = simulation.discover_video_files(self.config.session)
        self.cameras = cameras

        receiver = simulation.create_receivers(cameras, self.config.session)
        receiver.start_all()

        display = PygameDisplayManager()
        display.add_cameras(cameras)

        self.pipeline = StreamPipeline(
            receiver,
            self.recorder,
            display,
            make_sync_strategy(self.config.sync_strategy, receiver, live=False),
            ball_detector=self.ball_detector,
            sync_debug=self.config.sync_debug,
        )
        self.state = AppState.STREAMING
        print_help(simulate=True)

        try:
            while self.state == AppState.STREAMING:
                self._stream_tick()
        except KeyboardInterrupt:
            print("\n\nInterrupted by user")

        if self.pipeline:
            self.pipeline.stop()
        print("Simulation ended.")

    def _discover(self) -> None:
        assert self.discovery
        print("\n--- Discovering cameras ---")
        self.discovery.discover()
        self.cameras = list(self.discovery.available_cameras)
        self.discovery.print_status()
        print(f"Found {len(self.cameras)} available cameras")

        if self.cameras:
            self._start_streaming()
        else:
            print("No cameras available. Retrying in 5 seconds...")
            print("(Press Ctrl+C to quit)")
            time.sleep(5.0)

    def _start_streaming(self) -> None:
        assert self.discovery and self.controller and self.cameras

        self.discovery.set_streaming_state(True)
        self.controller.start_streaming(self.cameras)
        time.sleep(1.0)

        receiver = MultiStreamReceiver()
        receiver.add_cameras(self.cameras)
        receiver.start_all()

        display = PygameDisplayManager()
        display.add_cameras(self.cameras)

        self.pipeline = StreamPipeline(
            receiver,
            self.recorder,
            display,
            make_sync_strategy(self.config.sync_strategy, receiver, fps=self.config.stream_fps),
            ball_detector=self.ball_detector,
            sync_debug=self.config.sync_debug,
            live=True,
        )
        self.pipeline.start()
        self.state = AppState.STREAMING
        print("Streaming started!")

    def _stream_tick(self) -> None:
        assert self.pipeline is not None
        key = self.pipeline.tick()
        cmd = handle_display_key(key)
        self._execute_cmd(cmd)
        time.sleep(self.config.frame_delay)

    def _stop_streaming(self, stopped_by_user: bool = False) -> None:
        if self.state != AppState.STREAMING:
            return

        print("\n--- Stopping streaming ---")

        if self.recorder.is_recording:
            self._stop_recording()

        if self.controller and self.cameras:
            print("Sending 'stop' command to cameras...")
            self.controller.stop_streaming(self.cameras)

        if self.pipeline:
            print("Stopping stream receivers...")
            self.pipeline.stop()
            self.pipeline = None

        if self.discovery:
            self.discovery.set_streaming_state(False)

        self.state = AppState.STOPPED if stopped_by_user else AppState.DISCOVERING
        print("Streaming stopped")

    def _toggle_recording(self) -> None:
        if self.config.simulate:
            print("\nRecording needs live camera streams (not available with --simulate)")
            return
        if self.recorder.is_recording:
            self._stop_recording()
        elif self.pipeline:
            self.recorder.start_recording(self.cameras, self.pipeline.receiver)
            self.pipeline.set_recording_state(True)

    def _stop_recording(self) -> None:
        """Close the raw files, then align the take in a background process."""
        path = self.recorder.stop_recording()
        if self.pipeline:
            self.pipeline.set_recording_state(False)
        if path:
            fps = self.config.stream_fps or 60.0
            # Own session: a Ctrl-C in this terminal must not kill the alignment.
            with open(Path(path) / "align.log", "w") as log:
                subprocess.Popen(
                    [sys.executable, "-m", "linecaller.tools.align_take", path, "--fps", str(fps)],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            print(f"  Aligning {path} in the background (writes camera_*.mp4 there, log: align.log)")

    def _execute_cmd(self, cmd: Command) -> None:
        assert self.pipeline is not None
        if self.config.simulate:
            self._handle_simulate_cmd(cmd)
        else:
            self._handle_live_cmd(cmd)

    def _handle_common_cmd(self, cmd: Command) -> bool:
        """Handle actions valid in both simulated and live modes.

        Returns True when the action was recognized, False otherwise so the
        caller can dispatch its mode-specific actions.
        """
        if cmd.action == "quit":
            self.state = AppState.QUIT
        elif cmd.action == "play":
            print("\nPlay started (already playing)")
        elif cmd.action == "toggle_recording":
            self._toggle_recording()
        elif cmd.action == "toggle_detection":
            self._toggle_detection()
        elif cmd.action == "help":
            print_help(simulate=self.config.simulate)
        else:
            return False
        return True

    def _handle_simulate_cmd(self, cmd: Command) -> None:
        assert self.pipeline is not None
        if self._handle_common_cmd(cmd):
            return
        if cmd.action == "pause_toggle":
            self._paused = not self._paused
            self.pipeline.set_paused(self._paused)
            print(f"\n{'Paused' if self._paused else 'Resumed'}")
        elif cmd.action == "step_forward":
            self.pipeline.step_forward()
        elif cmd.action == "step_backward":
            self.pipeline.step_backward()
        elif cmd.action == "step_forward_10":
            self.pipeline.step_forward_n(50)
        elif cmd.action == "step_backward_10":
            self.pipeline.step_backward_n(50)

    def _handle_live_cmd(self, cmd: Command) -> None:
        assert self.pipeline is not None
        if self._handle_common_cmd(cmd):
            return
        if cmd.action == "stop":
            self._stop_streaming(stopped_by_user=True)
        elif cmd.action == "rediscover":
            self._stop_streaming(stopped_by_user=False)
        elif cmd.action == "toggle_discovery":
            self.show_discovery_status = not self.show_discovery_status
            print(f"\nDiscovery status: {'ON' if self.show_discovery_status else 'OFF'}")
            if self.show_discovery_status and self.discovery:
                self.discovery.print_status()
        # NOTE: live exposure/gain tuning (gain_up/down/big_*, exposure_up/down)
        # and camera selection (0-5, a) are commented out while cameras_cpp does
        # not implement the `gain=`/`exposure=` control commands from the legacy
        # C program (cameras/src/input/udp.c). Re-enable when cameras_cpp
        # supports runtime exposure/gain control.

    def _toggle_detection(self) -> None:
        if self.ball_detector is not None:
            enabled = not self.ball_detector.enabled
            self.ball_detector.set_enabled(enabled)
            print(f"\nBall detection: {'ON' if enabled else 'OFF'}")
        else:
            print("\nNo ball detector loaded (use --detect)")

    def _wait_stdin(self) -> None:
        print("\nCameras stopped. Commands: [r]ediscover, [q]uit")
        try:
            cmd_str = input("Enter command: ").strip().lower()
            if cmd_str == "q":
                self.state = AppState.QUIT
            elif cmd_str == "r":
                self.state = AppState.DISCOVERING
            elif cmd_str == "h":
                print("Commands: [r]ediscover, [q]uit")
            else:
                print("Unknown command. Use 'r' to rediscover or 'q' to quit.")
        except EOFError:
            self.state = AppState.QUIT
        except KeyboardInterrupt:
            self.state = AppState.QUIT

    def _start_ntp_server(self) -> None:
        """Start the embedded SNTP server so the Pis' systemd-timesyncd can stay
        synchronized on an offline LAN (no internet NTP pool). Non-fatal on
        failure: the app keeps running, only time-sync is degraded."""
        server = SntpServer(
            host=self.config.ntp_host,
            port=self.config.ntp_port,
            verbose=self.config.sync_debug,
        )
        try:
            server.start()
        except OSError as e:
            print(f"WARNING: could not start SNTP server on {self.config.ntp_host}:{self.config.ntp_port}: {e}")
            print("  Pis will not have a local time reference; cross-camera sync may fail if there is no internet NTP.")
            return
        self.ntp_server = server
        print(f"SNTP server listening on {self.config.ntp_host}:{self.config.ntp_port}")

    def _start_status_page(self) -> None:
        """Serve the camera status page (non-fatal if the port is taken)."""
        if not self.config.status_port or self.discovery is None:
            return
        try:
            self.status_server = status_server.serve(self.discovery, port=self.config.status_port)
        except OSError as e:
            print(f"WARNING: status page not started on port {self.config.status_port}: {e}")
            return
        print(f"Camera status page: http://localhost:{self.config.status_port}")

    def _shutdown(self) -> None:
        print("\nShutting down...")
        self._stop_streaming()
        if self.ntp_server is not None:
            self.ntp_server.stop()
            self.ntp_server = None
        if self.status_server is not None:
            self.status_server.shutdown()
            self.status_server = None
        if self.discovery:
            self.discovery.stop_periodic_discovery()
            self.discovery = None
        if self.controller:
            self.controller.close()
            self.controller = None
        self.state = AppState.QUIT
        print("Shutdown complete. Goodbye!")


def _signal_handler(signum, frame, program=None):
    # Only ask the run loop to quit: its finally-block stops recording and
    # closes every file. Exiting here would cut a take off mid-write.
    print(f"\nReceived signal {signum}, shutting down...")
    if program:
        waiting_for_input = program.state == AppState.STOPPED
        program.state = AppState.QUIT
        if waiting_for_input:
            raise KeyboardInterrupt  # input() would otherwise keep blocking


def main():
    parser = argparse.ArgumentParser(description="Tennis Line Caller Processing Program")
    parser.add_argument("--simulate", action="store_true", help="Use video files instead of real cameras")
    parser.add_argument(
        "--session-date",
        type=str,
        help="Session date directory (e.g. 2026-02-23). Required with --simulate.",
    )
    parser.add_argument(
        "--session-time",
        type=str,
        help="Session time directory (e.g. 13-06-41). Required with --simulate.",
    )
    parser.add_argument("--detect", action="store_true", help="Enable ball detection via YOLO")
    parser.add_argument("--track", action="store_true", help="Enable Kalman filter tracking (implies --detect)")
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help=f"Path to YOLO model weights (default: {DEFAULT_MODEL_PATH})",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="cameras.json",
        help="Path to cameras.json (default: cameras.json)",
    )
    parser.add_argument(
        "--sync-debug",
        action="store_true",
        help="Print sync diagnostics for the active strategy (~1/s)",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Deprecated alias for --sync-strategy median",
    )
    parser.add_argument(
        "--sync-strategy",
        choices=["eager", "median", "grid"],
        default=None,
        help=(
            "Cross-camera sync strategy: eager (latest frame, no sync), "
            "median (tick-paced median target), grid (capture-time grid with "
            "watermark and explicit gaps). Default: eager, or median with --sync."
        ),
    )
    parser.add_argument(
        "--stream-fps",
        type=float,
        default=None,
        help="Live camera stream fps, sets the grid slot length (default: 60, cameras_cpp rate)",
    )
    parser.add_argument(
        "--ntp-port",
        type=int,
        default=4123,
        help="UDP port for the embedded SNTP time server (default: 4123)",
    )
    parser.add_argument(
        "--ntp-host",
        type=str,
        default="0.0.0.0",
        help="Bind address for the embedded SNTP time server (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--status-port",
        type=int,
        default=8080,
        help="Port for the camera status web page (default: 8080, 0 disables)",
    )
    args = parser.parse_args()

    if args.simulate and (not args.session_date or not args.session_time):
        missing = []
        if not args.session_date:
            missing.append("--session-date")
        if not args.session_time:
            missing.append("--session-time")
        print(f"Error: {' and '.join(missing)} required when using --simulate")
        if not args.session_date:
            print("Available dates:")
            recordings_root = Path("recordings")
            if recordings_root.exists():
                for d in sorted(recordings_root.iterdir()):
                    if d.is_dir():
                        print(f"  {d.name}")
        elif not args.session_time:
            print(f"Available times for {args.session_date}:")
            date_dir = Path("recordings") / args.session_date
            if date_dir.exists():
                for d in sorted(date_dir.iterdir()):
                    if d.is_dir():
                        print(f"  {d.name}")
        sys.exit(1)

    sync_strategy = args.sync_strategy or ("median" if args.sync else "eager")

    config = AppConfig(
        simulate=args.simulate,
        session=f"{args.session_date}/{args.session_time}",
        detect=args.detect,
        track=args.track,
        model_path=args.model or DEFAULT_MODEL_PATH,
        config_path=args.config,
        sync_debug=args.sync_debug,
        sync_strategy=sync_strategy,
        stream_fps=args.stream_fps,
        ntp_port=args.ntp_port,
        ntp_host=args.ntp_host,
        status_port=args.status_port,
    )

    program = ProcessingProgram(config)
    signal.signal(signal.SIGINT, lambda sig, fr: _signal_handler(sig, fr, program))
    signal.signal(signal.SIGTERM, lambda sig, fr: _signal_handler(sig, fr, program))
    program.run()


if __name__ == "__main__":
    main()
