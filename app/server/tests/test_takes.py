import json

from conftest import TAKE_ID, VIDEOS


def make_take(paths, take_id, **files):
    d = paths.recordings / take_id
    d.mkdir(parents=True)
    for name, text in files.items():
        (d / name).write_text(text)
    return d


def test_takes_lists_newest_first_and_skips_excluded(client, paths):
    make_take(paths, "2026-01-01/11-00-00")
    make_take(paths, "2026-02-01/09-00-00")
    make_take(paths, "2026-02-01/12-00-00", **{"take.json": json.dumps({"excluded": True})})
    r = client.get("/api/takes")
    assert r.status_code == 200
    assert [t["id"] for t in r.json()] == ["2026-02-01/09-00-00", "2026-01-01/11-00-00", TAKE_ID]


def test_takes_reports_has_detections(client, paths):
    make_take(paths, "2026-02-01/09-00-00")
    by_id = {t["id"]: t for t in client.get("/api/takes").json()}
    assert by_id[TAKE_ID]["has_detections"] is True
    assert by_id[TAKE_ID]["cameras"] == [0, 1]
    assert by_id[TAKE_ID]["mode"] == "singles"
    assert by_id[TAKE_ID]["duration_s"] > 0
    empty = by_id["2026-02-01/09-00-00"]
    assert empty["has_detections"] is False and empty["cameras"] == [] and empty["duration_s"] is None


def test_takes_lists_invalid_take_json_with_error(client, paths):
    (paths.recordings / TAKE_ID / "take.json").write_text("{bad")
    (t,) = client.get("/api/takes").json()
    assert t["id"] == TAKE_ID and t["error"]
    assert t["cameras"] == [0, 1] and t["has_detections"] is True
