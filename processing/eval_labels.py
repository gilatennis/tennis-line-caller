"""Label store for reviewed bounces, shared by the review page and the scorer."""
import json
import os
import tempfile

LABELS = ("IN", "OUT", "NOT_BOUNCE", "UNSURE")
HALVES = ("near", "far")
MODES = ("singles", "doubles")  # same as court.MODES
DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval", "bounces.json")


def load_labels(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return json.load(f)["labels"]


def save_labels(path, labels):
    labels = sorted(labels, key=lambda l: (l["session"], l["take"], l["frame"]))
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"version": 1, "labels": labels}, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def validate(label):
    if label.get("label") not in LABELS:
        raise ValueError(f"bad label {label.get('label')!r}")
    if label.get("half") not in HALVES:
        raise ValueError(f"bad half {label.get('half')!r}")
    frame = label.get("frame")
    if isinstance(frame, bool) or not isinstance(frame, (int, float)):
        raise ValueError(f"bad frame {frame!r}")
    if not isinstance(label.get("close"), bool):
        raise ValueError(f"bad close {label.get('close')!r}")
    if "blind" in label and not isinstance(label["blind"], bool):
        raise ValueError(f"bad blind {label['blind']!r}")
    for k in ("first_label", "revealed_label"):
        if k in label and label[k] not in LABELS:
            raise ValueError(f"bad {k} {label[k]!r}")
    if "mode" in label and label["mode"] not in MODES:
        raise ValueError(f"bad mode {label['mode']!r}")


def find(labels, session, take, half, frame, tol=2.0):
    best, best_d = None, None
    for l in labels:
        if (l["session"], l["take"], l["half"]) != (session, take, half):
            continue
        d = abs(l["frame"] - frame)
        if d <= tol and (best_d is None or d < best_d):
            best, best_d = l, d
    return best


def upsert(labels, new, tol=2.0):
    validate(new)
    existing = find(labels, new["session"], new["take"], new["half"], new["frame"], tol)
    out = [l for l in labels if l is not existing]
    out.append(dict(new))
    return out
