import torch

from linecaller.speed.timing import Timer, summarize


def test_summarize_percentiles():
    s = summarize([1.0, 2.0, 3.0, 4.0, 100.0])
    assert s["n"] == 5 and s["p50"] == 3.0 and s["max"] == 100.0
    assert s["p95"] > 4.0


def test_summarize_empty():
    assert summarize([]) == {"n": 0}


def test_timer_synchronizes(monkeypatch):
    calls = []
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: calls.append(1))
    with Timer() as t:
        pass
    assert len(calls) == 2 and t.ms >= 0.0
