"""Make Pi-like 60 fps H.264 files from a take's 30 fps mp4s, for the fake Pis.

  make_fake60.py <date>/<time>

Converts every camera_<id>_<pos>.mp4 of the take to <take>/fake60/camera_<id>_<pos>.h264
(Annex-B, baseline, no B-frames); files already converted are skipped.
"""

import os
import subprocess
import sys
from pathlib import Path

import av

from linecaller.paths import REPO_ROOT


def convert(mp4: Path, out: Path) -> int:
    """Write 60 fps Annex-B H.264 for mp4 to out; return its frame count."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".h264.tmp")  # only a finished file ever gets the final name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4),
             "-vf", "fps=60", "-c:v", "libx264", "-profile:v", "baseline", "-bf", "0",
             "-g", "60", "-b:v", "5M", "-pix_fmt", "yuv420p", "-f", "h264", str(tmp)],
            check=True,
        )
        with av.open(str(tmp), format="h264") as c:
            n = sum(1 for p in c.demux(video=0) if p.size)
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return n


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.exit(__doc__)
    take = REPO_ROOT / "recordings" / args[0]
    for mp4 in sorted(take.glob("camera_*_*.mp4")):
        out = take / "fake60" / (mp4.stem + ".h264")
        if out.exists():
            print(f"{out.name}: already converted")
            continue
        print(f"{out.name}: {convert(mp4, out)} frames")


if __name__ == "__main__":
    main()
