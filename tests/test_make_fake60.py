import shutil
from fractions import Fraction

import av
import numpy as np
import pytest

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")


def test_convert_doubles_frames_without_b_frames(tmp_path):
    from linecaller.tools import make_fake60

    src = tmp_path / "camera_0_TEST.mp4"
    with av.open(str(src), "w") as c:
        s = c.add_stream("libx264", rate=30)
        s.width, s.height, s.pix_fmt = 160, 120, "yuv420p"
        s.time_base = Fraction(1, 30)
        for k in range(30):
            img = np.full((120, 160), (k * 8) % 256, dtype=np.uint8)
            f = av.VideoFrame.from_ndarray(img, format="gray").reformat(format="yuv420p")
            f.pts = k
            for p in s.encode(f):
                c.mux(p)
        for p in s.encode(None):
            c.mux(p)
    n = make_fake60.convert(src, tmp_path / "out.h264")
    with av.open(str(tmp_path / "out.h264"), format="h264") as c:
        frames = list(c.decode(video=0))
    assert n == len(frames) == 60
    assert all(int(f.pict_type) in (1, 2) for f in frames)  # 1=I, 2=P (3=B)
    assert frames[0].key_frame and sum(f.key_frame for f in frames) == 1


def test_failed_convert_leaves_no_partial_file(tmp_path):
    from linecaller.tools import make_fake60

    bad = tmp_path / "camera_0_TEST.mp4"
    bad.write_bytes(b"not a video")
    out = tmp_path / "out.h264"
    with pytest.raises(Exception):
        make_fake60.convert(bad, out)
    assert not out.exists()
    assert not out.with_suffix(".h264.tmp").exists()
