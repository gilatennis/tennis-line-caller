"""Score a take's analysis/calls.csv against human labels (eval/bounces.json).

Labels grade the pipeline; they never tune it.
"""
import argparse
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "processing"))
import eval_labels as el  # noqa: E402
import schema  # noqa: E402
from timebase import scale_window, take_fps  # noqa: E402

TARGET = 0.70


def _flags(row):
    f = row.get("flags", "")
    return set(f.split()) if isinstance(f, str) else set()


def _rejected(row):
    """Reason the pipeline dropped this event ("" if kept). calls.csv without the column keeps all."""
    v = row.get("rejected", "")
    return v.strip() if isinstance(v, str) else ""


def match(calls_df, labels, tol=2.0):
    """Greedy nearest-first one-to-one match within the same half.

    Returns (calls row index | None, label | None) pairs, unmatched on both sides included.
    """
    cands = []
    for i, (t, half) in enumerate(zip(calls_df["t"], calls_df["half"])):
        for j, l in enumerate(labels):
            d = abs(float(t) - l["frame"])
            if l["half"] == half and d <= tol:
                cands.append((d, i, j))
    cands.sort()
    used_i, used_j, pairs = set(), set(), []
    for d, i, j in cands:
        if i in used_i or j in used_j:
            continue
        used_i.add(i)
        used_j.add(j)
        pairs.append((i, labels[j]))
    pairs += [(i, None) for i in range(len(calls_df)) if i not in used_i]
    pairs += [(None, l) for j, l in enumerate(labels) if j not in used_j]
    return pairs


def _precision_acc(items):
    """items: list of (call, label). Returns {"precision": (k, n), "acc": (k, n)}."""
    det = [(c, l) for c, l in items if l in ("IN", "OUT", "NOT_BOUNCE")]
    ino = [(c, l) for c, l in items if l in ("IN", "OUT")]
    return {"precision": (len(ino), len(det)),
            "acc": (sum(c == l for c, l in ino), len(ino))}


PROV = ("n_revised", "n_visible", "n_unknown")


def _provenance(matched):
    """Counts over matched labels: revised after reveal, made with call visible, unknown provenance.

    Labels without blind/first_label (older ones) are unknown. A blind label counts as revised
    when it differs from revealed_label, the label at the first write that revealed the call.
    """
    rev = vis = unk = 0
    for _, l in matched:
        if "blind" not in l:
            unk += 1
        elif not l["blind"]:
            vis += 1
        elif l.get("revealed_label") and l["label"] != l["revealed_label"]:
            rev += 1
    return {"n_revised": rev, "n_visible": vis, "n_unknown": unk}


def calls_mode(calls_df):
    """Match mode the calls were judged under. calls.csv files from before the mode column are singles."""
    if "mode" not in calls_df.columns:
        return "singles"
    modes = sorted(set(calls_df["mode"].dropna().astype(str)))
    if not modes:
        return "singles"
    if len(modes) == 1 and modes[0] in el.MODES:
        return modes[0]
    return "invalid (" + ", ".join(modes) + ")"


def score(calls_df, labels, tol=2.0):
    mode = calls_mode(calls_df)
    pairs = match(calls_df, labels, tol)
    matched = [(calls_df.iloc[i], l) for i, l in pairs if i is not None and l is not None]
    n_unsure = sum(l["label"] == "UNSURE" for _, l in matched)
    all_scored = [(r, l) for r, l in matched if l["label"] != "UNSURE"]
    scored = [(r, l) for r, l in all_scored if not _rejected(r)]  # what the pipeline announces
    dropped = [(r, l) for r, l in all_scored if _rejected(r)]
    real = ("IN", "OUT")

    confusion = {}
    for r, l in all_scored:
        row = confusion.setdefault("REJECTED" if _rejected(r) else r["call"], {})
        row[l["label"]] = row.get(l["label"], 0) + 1

    def acc(sel):
        s = [(r["call"], l["label"]) for r, l in scored
             if l["label"] in ("IN", "OUT") and sel(l)]
        return (sum(c == x for c, x in s), len(s))

    groups = {
        "suspect_hit": lambda r: "suspect_hit" in _flags(r),
        "not_suspect": lambda r: "suspect_hit" not in _flags(r),
        "single_camera": lambda r: "single_camera" in _flags(r),
        "multi_camera": lambda r: "single_camera" not in _flags(r),
    }
    by_flag = {k: _precision_acc([(r["call"], l["label"]) for r, l in scored if f(r)])
               for k, f in groups.items()}
    return {
        "mode": mode,
        "n_mode_mismatch": (sum("mode" in l and l["mode"] != mode for l in labels)
                            if mode in el.MODES else 0),
        "n_calls": len(calls_df),
        "n_labelled": len(labels),
        "n_matched": len(matched),
        "n_unmatched_labels": sum(i is None for i, _ in pairs),
        "n_unsure": n_unsure,
        "n_rejected": sum(bool(_rejected(r)) for _, r in calls_df.iterrows()),
        "rejected_real": _precision_acc([(r["call"], l["label"]) for r, l in dropped])["precision"],
        "kept_real": (sum(l["label"] in real for _, l in scored),
                      sum(l["label"] in real for _, l in all_scored)),
        **_provenance(matched),
        "precision": _precision_acc([(r["call"], l["label"]) for r, l in scored])["precision"],
        "acc_all": acc(lambda l: True),
        "acc_close": acc(lambda l: l["close"]),
        "acc_clear": acc(lambda l: not l["close"]),
        "confusion": confusion,
        "by_flag": by_flag,
    }


def _kn(kn):
    k, n = kn
    return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "n/a"


def _take_lines(s):
    lines = [f"- mode: {s['mode']}"]
    if s["mode"].startswith("invalid"):
        lines.append("- WARNING: calls.csv mode column is mixed or invalid; re-run call_lines")
    if s["n_mode_mismatch"]:
        lines.append(f"- WARNING: {s['n_mode_mismatch']} labels were made under a different mode than "
                     "these calls (re-run call_lines with the right mode, or relabel)")
    if 0 < s["n_matched"] < 0.9 * s["n_calls"]:
        lines.append(f"- WARNING: only {s['n_matched']} of {s['n_calls']} calls labelled; "
                     "the figures cover the labelled subset, which may not be representative")
    lines += [
        f"- calls: {s['n_calls']}, labels: {s['n_labelled']}, matched: {s['n_matched']}, "
        f"unmatched labels: {s['n_unmatched_labels']}, unsure (excluded): {s['n_unsure']}",
        f"- labels revised after reveal: {s['n_revised']}",
        f"- labels made with call visible: {s['n_visible']}",
        f"- provenance unknown: {s['n_unknown']}",
        f"- detection precision: {_kn(s['precision'])}",
        f"- rejected by the pipeline: {s['n_rejected']} "
        f"(real bounces among them: {_kn(s['rejected_real'])})",
        f"- real bounces kept: {_kn(s['kept_real'])}",
        f"- call accuracy, all: {_kn(s['acc_all'])}; close: {_kn(s['acc_close'])}; "
        f"clear: {_kn(s['acc_clear'])}",
    ]
    lines += ["", "| system call \\ label | IN | OUT | NOT_BOUNCE |", "|---|---|---|---|"]
    for c in ("IN", "OUT") + (("REJECTED",) if s["n_rejected"] else ()):
        row = s["confusion"].get(c, {})
        lines.append(f"| {c} | " + " | ".join(str(row.get(x, 0)) for x in
                                              ("IN", "OUT", "NOT_BOUNCE")) + " |")
    lines += ["", "| subset | precision | accuracy |", "|---|---|---|"]
    for k, v in s["by_flag"].items():
        lines.append(f"| {k} | {_kn(v['precision'])} | {_kn(v['acc'])} |")
    return lines


def _merge(scores):
    tot = {k: 0 for k in ("n_calls", "n_labelled", "n_matched", "n_unmatched_labels",
                          "n_unsure", "n_rejected") + PROV}
    for k in ("precision", "acc_all", "acc_close", "acc_clear", "rejected_real", "kept_real"):
        tot[k] = (0, 0)
    tot["confusion"] = {}
    tot["by_flag"] = {}
    tot["mode"] = ", ".join(sorted({s["mode"] for s in scores}))
    tot["n_mode_mismatch"] = sum(s["n_mode_mismatch"] for s in scores)
    for s in scores:
        for k in ("n_calls", "n_labelled", "n_matched", "n_unmatched_labels", "n_unsure",
                  "n_rejected") + PROV:
            tot[k] += s[k]
        for k in ("precision", "acc_all", "acc_close", "acc_clear", "rejected_real", "kept_real"):
            tot[k] = (tot[k][0] + s[k][0], tot[k][1] + s[k][1])
        for c, row in s["confusion"].items():
            d = tot["confusion"].setdefault(c, {})
            for x, n in row.items():
                d[x] = d.get(x, 0) + n
        for g, v in s["by_flag"].items():
            t = tot["by_flag"].setdefault(g, {"precision": (0, 0), "acc": (0, 0)})
            for m in ("precision", "acc"):
                t[m] = (t[m][0] + v[m][0], t[m][1] + v[m][1])
    return tot


DEFAULT_CALLS = os.path.join("analysis", "calls.csv")


def report(session, per_take, calls_rel=DEFAULT_CALLS):
    lines = [f"# Eval report: {session}", ""]
    if os.path.normpath(calls_rel) != os.path.normpath(DEFAULT_CALLS):
        lines += [f"Scored file: `{calls_rel}` under each take (not the offline calls.csv).", ""]
    lines += [
             f"Roadmap target: {TARGET:.0%} call accuracy.", "",
             "Labels come only from system-detected events, so missed bounces are not counted. "
             "These figures are detection precision and call accuracy only, not recall.", "",
             "Precision and accuracy count only the events the pipeline keeps; events in calls.csv's "
             "rejected column are not announced and appear in the REJECTED row.", ""]
    present, skipped_labels = [], 0
    for take, s in per_take.items():
        lines += [f"## {take}", ""]
        if s is None:
            s = {"skipped": "calls.csv missing, take skipped", "n_labels": 0}
        if "skipped" in s:
            lines.append(f"- {s['skipped']}")
            lines.append(f"- labels not scored (take skipped): {s['n_labels']}")
            skipped_labels += s["n_labels"]
        else:
            present.append(s)
            lines += _take_lines(s)
        lines.append("")
    if present or skipped_labels:
        lines += ["## Total", ""]
        if present:
            lines += _take_lines(_merge(present))
        lines += [f"- labels not scored (take skipped): {skipped_labels}", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--labels", default=el.DEFAULT_PATH)
    ap.add_argument("--session", default="2026-09-15")
    ap.add_argument("--takes", nargs="*")
    ap.add_argument("--out")
    ap.add_argument("--calls", default=DEFAULT_CALLS,
                    help="calls file to score, relative to each take (e.g. analysis/replay/calls.csv)")
    ap.add_argument("--root", default=ROOT, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)

    labels = [l for l in el.load_labels(a.labels) if l["session"] == a.session]
    sdir = os.path.join(a.root, "recordings", a.session)
    takes = a.takes
    if not takes:
        found = set(l["take"] for l in labels)
        if os.path.isdir(sdir):
            found |= {t for t in os.listdir(sdir)
                      if os.path.exists(os.path.join(sdir, t, "analysis", "calls.csv"))}
        takes = sorted(found)
    per_take = {}
    for take in takes:
        path = os.path.join(sdir, take, a.calls)
        tl = [l for l in labels if l["take"] == take]
        if not os.path.exists(path):
            per_take[take] = {"skipped": "calls.csv missing, take skipped", "n_labels": len(tl)}
            continue
        try:
            df = schema.read_calls(path)
        except schema.SchemaError as e:
            if "empty file" not in str(e):
                raise
            per_take[take] = {"skipped": "calls.csv empty, take skipped", "n_labels": len(tl)}
            continue
        # labels match within 2 frames at 30 fps: the same time window at the take's fps
        per_take[take] = score(df, tl, tol=scale_window(2.0, take_fps(os.path.join(sdir, take))))
    txt = report(a.session, per_take, a.calls)
    print(txt)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as f:
            f.write(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
