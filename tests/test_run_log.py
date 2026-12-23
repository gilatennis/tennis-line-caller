import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from linecaller.calls.live_source import LiveSession, live_frames
from linecaller.calls.run_log import RunLog
from linecaller.core import schema
from linecaller.core.calibration import save_calibration
from linecaller.testing import fast_rally_dets, make_cal


def one_call():
    """A real Call the engine produced, from a fast rally on two cameras."""
    df = fast_rally_dets()
    df = df[df.kind == "det"]
    by = {}
    for c, f, x, y, p in df[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
        by[(int(c), int(f))] = [(float(x), float(y), float(p))]
    n = int(df.frame.max()) + 1
    batches = [[{c: SimpleNamespace(camera_id=c, data=(c, s // 2), capture_ns=0) for c in (0, 1)}] for s in range(2 * n + 40)]
    with tempfile.TemporaryDirectory() as d:
        for c in (0, 1):
            save_calibration(make_cal(c), Path(d) / f"cam{c}.json")
        s = LiveSession(Path(d), [0, 1], live_frames(batches, [0, 1], lambda ims: [by.get(k, []) for k in ims]))
        return [a for _, step in s.steps() for a in step][0].call


class TestRunLog(unittest.TestCase):
    def test_never_writes_over_an_earlier_run(self):
        # run ids restart at 1 with a new database, the folder does not
        with tempfile.TemporaryDirectory() as d:
            for take in ("a", "b", "c"):
                log = RunLog({"take": take})
                log.open(Path(d) / "7")
                log.close()
            takes = {p.name: json.loads((p / "run.json").read_text())["take"] for p in Path(d).iterdir()}
            self.assertEqual(takes, {"7": "a", "7-2": "b", "7-3": "c"})

    def test_writes_frames_detections_and_calls(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "7"
            ann = SimpleNamespace(call=one_call(), delay_s=0.5, emit_frame=30)
            log = RunLog({"take": "2026-09-15/11-05-57", "half": "near", "mode": "singles", "fps": 30.0, "cameras": [0, 1, 2]})
            log.open(out)
            log.frame(0, 1_000, True, [0, 1], {0: [(10.0, 20.0, 0.9)]})
            log.frame(1, None, False, [], {})
            log.frame(2, 2_000, True, [0], {0: [(10.123456789012, 0.1 + 0.2, 1 / 3)]})
            log.calls([ann])
            log.close()
            log.close()
            det = schema.read_detections(out / "detections.csv")
            self.assertEqual(det[["camera_id", "frame", "cx", "cy", "conf"]].values.tolist()[0], [0, 0, 10.0, 20.0, 0.9])
            self.assertEqual(det.cx[1], 10.123456789012)
            # the file holds repr precision (pandas' default fast parser may round the last digit when reading back)
            self.assertIn("0.30000000000000004", (out / "detections.csv").read_text())
            self.assertEqual(det.conf[1], 1 / 3)
            fr = pd.read_csv(out / "frames.csv")
            self.assertEqual(fr.searched.tolist(), [1, 0, 1])
            self.assertTrue(pd.isna(fr.capture_ns[1]))
            self.assertEqual(fr.cams[0], "0 1")
            c = pd.read_csv(out / "calls.csv")
            self.assertEqual(c.delay_s.tolist(), [0.5])
            self.assertEqual(c.emit_frame.tolist(), [30])
            self.assertEqual(json.loads((out / "run.json").read_text())["half"], "near")

    def test_frame_before_open_raises(self):
        with self.assertRaises(RuntimeError):
            RunLog({}).frame(0, None, False, [], {})

    def test_close_without_open_is_safe(self):
        RunLog({}).close()


if __name__ == "__main__":
    unittest.main()
