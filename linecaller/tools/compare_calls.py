"""Compare replay calls with the offline calls of the same take.

  compare_calls.py <date>/<time> [<date>/<time> ...]

Reads analysis/calls.csv (offline) and analysis/replay/calls.csv (replay_take.py).
Events match one to one, nearest first, on the same half within 2 frames at 30 fps
(the same time at the take's frame rate). Rally ids, event numbers and the
rally_start flag are not compared: replay numbers events in announcement order.
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

from linecaller.core import schema
from linecaller.core.timebase import scale_window, take_fps
from linecaller.paths import REPO_ROOT as ROOT

ACCEPT_MATCHED = 0.98  # matched / offline events
ACCEPT_EXTRA = 0.02  # replay-only events / offline events
ACCEPT_SAME = 0.98  # same call and same rejection, as a share of matched


def _rej(v):
    return v if isinstance(v, str) else ""


def compare(offline_df, replay_df, fps):
    tol = scale_window(2.0, fps)
    off = offline_df.reset_index(drop=True)
    rep = replay_df.reset_index(drop=True)
    pairs = sorted(
        (abs(o.t - r.t), i, j)
        for i, o in off.iterrows()
        for j, r in rep.iterrows()
        if o.half == r.half and abs(o.t - r.t) <= tol
    )
    used_o, used_r, matches = set(), set(), []
    for _, i, j in pairs:
        if i in used_o or j in used_r:
            continue
        used_o.add(i)
        used_r.add(j)
        matches.append((i, j))
    same_call = sum(off.call[i] == rep.call[j] for i, j in matches)
    same_rej = sum(_rej(off.rejected[i]) == _rej(rep.rejected[j]) for i, j in matches)
    differ = [
        dict(
            t=float(off.t[i]),
            half=off.half[i],
            offline=(off.call[i], _rej(off.rejected[i])),
            replay=(rep.call[j], _rej(rep.rejected[j])),
        )
        for i, j in matches
        if off.call[i] != rep.call[j] or _rej(off.rejected[i]) != _rej(rep.rejected[j])
    ]
    return {
        "n_offline": len(off),
        "n_replay": len(rep),
        "matched": len(matches),
        "same_call": int(same_call),
        "same_rejected": int(same_rej),
        "differ": differ,
        "only_offline": [off.loc[i].to_dict() for i in range(len(off)) if i not in used_o],
        "only_replay": [rep.loc[j].to_dict() for j in range(len(rep)) if j not in used_r],
    }


def accepted(r):
    n = max(r["n_offline"], 1)
    m = max(r["matched"], 1)
    return (
        r["matched"] / n >= ACCEPT_MATCHED
        and len(r["only_replay"]) / n <= ACCEPT_EXTRA
        and r["same_call"] / m >= ACCEPT_SAME
        and r["same_rejected"] / m >= ACCEPT_SAME
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("takes", nargs="+", help="<date>/<time> under recordings/")
    a = ap.parse_args()
    ok_all = True
    for take in a.takes:
        td = ROOT / "recordings" / take
        r = compare(
            schema.read_calls(td / "analysis/calls.csv"),
            schema.read_calls(td / "analysis/replay/calls.csv"),
            take_fps(td),
        )
        ok = accepted(r)
        ok_all &= ok
        n = max(r["n_offline"], 1)
        print(
            f"{take}: offline {r['n_offline']}, replay {r['n_replay']}, matched {r['matched']} "
            f"({r['matched'] / n:.1%}), replay-only {len(r['only_replay'])} "
            f"({len(r['only_replay']) / n:.1%}), same call {r['same_call']}, "
            f"same rejection {r['same_rejected']} -> {'PASS' if ok else 'FAIL'}"
        )
        for x in r["only_offline"]:
            print(f"  offline only: t={x['t']:.1f} {x['half']} {x['call']} {_rej(x.get('rejected'))}")
        for x in r["only_replay"]:
            print(f"  replay only:  t={x['t']:.1f} {x['half']} {x['call']} {_rej(x.get('rejected'))}")
        for x in r["differ"]:
            print(f"  differ:       t={x['t']:.1f} {x['half']} offline {x['offline']} replay {x['replay']}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
