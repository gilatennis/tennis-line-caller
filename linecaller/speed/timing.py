"""Wall-clock timing that waits for the GPU, and percentile summaries."""

import time

import numpy as np
import torch


def _sync():
    if torch.cuda.is_available():
        torch.cuda.synchronize()


class Timer:
    """Context manager; .ms is the elapsed wall time. With sync, GPU work queued inside is included."""

    def __init__(self, sync: bool = True):
        self.sync = sync
        self.ms = 0.0

    def __enter__(self):
        if self.sync:
            _sync()
        self._t0 = time.perf_counter()
        return self

    def __exit__(self, *exc):
        if self.sync:
            _sync()
        self.ms = (time.perf_counter() - self._t0) * 1000.0
        return False


def summarize(ms: list[float]) -> dict:
    if not ms:
        return {"n": 0}
    a = np.asarray(ms, dtype=float)
    r = lambda v: round(float(v), 2)  # noqa: E731
    return {
        "n": len(ms),
        "mean": r(a.mean()),
        "p50": r(np.percentile(a, 50)),
        "p95": r(np.percentile(a, 95)),
        "max": r(a.max()),
    }
