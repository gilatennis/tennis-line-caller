import tempfile
import unittest
from pathlib import Path

import pandas as pd

from linecaller.core import schema
from linecaller.paths import RECORDINGS

TAKE = RECORDINGS / "2026-09-15/11-05-57"


class TestSchema(unittest.TestCase):
    def _csv(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = Path(d.name) / "x.csv"
        p.write_text(text)
        return p

    @unittest.skipUnless((TAKE / "analysis/calls.csv").exists(), "recordings not present")
    def test_calls_columns_match_call_lines_output(self):
        # the real offline output of a labelled take has exactly these columns, in order
        df = pd.read_csv(TAKE / "analysis/calls.csv", nrows=1)
        self.assertEqual(list(df.columns), schema.calls_columns(range(6)))

    def test_missing_column_named(self):
        p = self._csv("rally,start\n0,10\n")
        with self.assertRaisesRegex(schema.SchemaError, r"missing columns \['end'"):
            schema.read_rallies(p)

    def test_empty_file(self):
        p = self._csv("")
        with self.assertRaisesRegex(schema.SchemaError, "empty file"):
            schema.read_rallies(p)

    def test_old_calls_without_mode_load(self):
        p = self._csv("event,rally,t,half,cams,x,z,signed_distance,call,flags\n0,0,10.0,near,0,1,2,-0.5,IN,\n")
        self.assertEqual(len(schema.read_calls(p)), 1)

    def test_t_documented_as_frames(self):
        t = next(c for c in schema.CALLS_BASE if c.name == "t")
        self.assertIn("frames", t.unit)

    def test_detections_and_moving_names(self):
        self.assertEqual(schema.names(schema.DETECTIONS),
                         ["camera_id", "frame", "kind", "cx", "cy", "conf", "track_id"])
        self.assertEqual(schema.MOVING, schema.DETECTIONS)

    def test_read_detections_ok(self):
        p = self._csv("camera_id,frame,kind,cx,cy,conf,track_id\n0,1,det,1.0,2.0,0.5,\n")
        self.assertEqual(len(schema.read_detections(p)), 1)


if __name__ == "__main__":
    unittest.main()
