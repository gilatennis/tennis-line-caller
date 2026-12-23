import subprocess
import sys

from linecaller.live import prepare as prep


def test_lock_survives_in_the_child_until_it_ends(tmp_path, monkeypatch):
    """A take stays 'preparing' while its alignment runs, though the starter has closed its own handle."""
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "camera_0_X.h264").write_bytes(b"v")
    real = subprocess.Popen
    code = "import sys; sys.stdin.read()"
    monkeypatch.setattr(prep.subprocess, "Popen",
                        lambda cmd, **kw: real([sys.executable, "-c", code], stdin=subprocess.PIPE, **kw))
    log = prep.lock_take(tmp_path)
    assert prep.lock_take(tmp_path) is None
    p = prep.prepare(tmp_path, log)
    assert log.closed and prep.video_state(tmp_path) == "preparing"
    p.communicate()
    assert prep.video_state(tmp_path) == "unfinished"
    (tmp_path / "recording_summary.json").write_text("{}")
    assert prep.video_state(tmp_path) == "ready"
