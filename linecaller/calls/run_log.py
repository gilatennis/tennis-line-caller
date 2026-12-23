"""What a live run's engine saw, saved as it happens so a later check can replay it.

Folder: run.json (the run's settings), detections.csv (ball positions per frame), frames.csv (one row per
frame given to the engine), calls.csv (written at close: everything the engine produced for the run, which can
include calls made after Stop, from the frames already taken and the finish, that were never announced)."""

import csv
import json
from pathlib import Path

from linecaller.calls.call_lines import _rows
from linecaller.core import schema


class RunLog:
    def __init__(self, meta):
        self.meta = meta
        self._files = []
        self._det = self._frames = None
        self._anns = []
        self._folder = None

    def open(self, folder):
        """Start the log in a new folder: `folder`, or folder-2, -3, ... if earlier runs have those names
        (run ids restart at 1 with a new database)."""
        base = Path(folder)
        path, n = base, 1
        while True:
            try:
                path.mkdir(parents=True)
                break
            except FileExistsError:
                n += 1
                path = base.with_name(f"{base.name}-{n}")
        self._folder = path
        (self._folder / "run.json").write_text(json.dumps(self.meta, indent=2))
        self._det = self._writer("detections.csv", schema.names(schema.DETECTIONS))
        self._frames = self._writer("frames.csv", ["frame", "capture_ns", "searched", "cams"])

    def _writer(self, name, header):
        fh = open(self._folder / name, "w", newline="")
        self._files.append(fh)
        w = csv.writer(fh)
        w.writerow(header)
        return w

    def frame(self, f, capture_ns, searched, cams, dets):
        """The `record` callback of live_frames."""
        if self._frames is None:
            raise RuntimeError("RunLog is not open")
        self._frames.writerow([f, "" if capture_ns is None else capture_ns, int(searched), " ".join(map(str, cams))])
        for cam, ds in dets.items():
            for cx, cy, conf in ds:
                self._det.writerow([cam, f, "det", cx, cy, conf, ""])

    def calls(self, anns):
        self._anns = list(anns)

    def close(self):
        if self._folder is None:
            return
        for fh in self._files:
            fh.close()
        self._files = []
        if self._anns is not None:
            df = _rows([a.call for a in self._anns])
            df["emit_frame"] = [a.emit_frame for a in self._anns]
            df["delay_s"] = [a.delay_s for a in self._anns]
            df.to_csv(self._folder / "calls.csv", index=False)
            self._anns = None
