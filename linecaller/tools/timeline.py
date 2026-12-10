"""Per-camera fast-ball timeline + rally bands for a take. Usage: timeline.py <sim_dir>"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from linecaller.calls.clean_rallies import fast_frames


def main():
  sim = Path(sys.argv[1]); mov = pd.read_csv(sim / "moving.csv"); r = pd.read_csv(sim / "rallies.csv")
  n = int(pd.read_csv(sim / "detections.csv", usecols=["frame"]).frame.max()) + 1
  cams = sorted(mov.camera_id.unique())
  fig, ax = plt.subplots(figsize=(22, 4))
  for _, x in r.iterrows():
    ax.axvspan(x.start / 30, x.end / 30, color="#cde", zorder=0)
    ax.text(x.start / 30, len(cams) - 0.4, str(x.rally), fontsize=8)
  for i, c in enumerate(cams):
    f = np.array(sorted(fast_frames(mov[mov.camera_id == c])))
    ax.plot(f / 30, np.full(len(f), i), "|", ms=8, color="C%d" % i)
  ax.set_yticks(range(len(cams)), [f"cam{c}" for c in cams]); ax.set_xlabel("s"); ax.set_xlim(0, n / 30)
  ax.set_xticks(np.arange(0, n / 30, 10)); ax.grid(axis="x", alpha=.3); plt.tight_layout()
  plt.savefig(sim / "timeline.png", dpi=80); print(sim / "timeline.png")


if __name__ == "__main__":
  main()
