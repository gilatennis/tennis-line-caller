import asyncio

import cv2
import numpy as np
from conftest import TAKE_ID
from lineapp.broadcaster import Broadcaster
from lineapp.previews import PreviewReader, preview_every


async def drain(client):
    """Every message the client holds now, in delivery order."""
    out = []
    while client.messages or client.previews:
        out.append(await asyncio.wait_for(client.next(), 1.0))
    return out


def test_slow_client_does_not_lose_calls():
    async def scenario():
        b = Broadcaster()
        stalled, reader = b.register(), b.register()
        for i in range(1000):
            b.publish_preview(i % 2, b"jpeg%d" % i)
            if i % 20 == 0:
                b.publish({"type": "call", "event": i // 20})
        got = await drain(reader)
        calls = [m for m in got if isinstance(m, dict)]
        assert [m["event"] for m in calls] == list(range(50))
        # calls go before previews, and only the newest preview per camera survives
        assert all(isinstance(m, dict) for m in got[:50])
        assert sorted(got[50:]) == sorted([bytes([0]) + b"jpeg998", bytes([1]) + b"jpeg999"])
        assert len(stalled.messages) == 50
        assert len(stalled.previews) <= 2
        b.unregister(stalled)
        b.publish({"type": "call", "event": 50})
        assert len(stalled.messages) == 50
        assert (await reader.next())["event"] == 50

    asyncio.run(scenario())


def test_next_waits_for_a_message():
    async def scenario():
        b = Broadcaster()
        c = b.register()
        task = asyncio.create_task(c.next())
        await asyncio.sleep(0)
        assert not task.done()
        b.publish_preview(3, b"x")
        assert await asyncio.wait_for(task, 1.0) == b"\x03x"

    asyncio.run(scenario())


def test_threadsafe_publish_skips_when_loop_closed():
    b = Broadcaster()
    b.publish_threadsafe({"type": "x"})  # no loop bound: skipped
    loop = asyncio.new_event_loop()
    b.bind_loop(loop)
    loop.close()
    b.publish_threadsafe({"type": "x"})
    b.publish_preview_threadsafe(0, b"x")


def test_preview_reader_downscales_and_thins(paths):
    take = paths.recordings / TAKE_ID
    every = preview_every(30.0)
    assert every == 3 and preview_every(60.0) == 6 and preview_every(5.0) == 1
    r = PreviewReader(take, 30.0, every)
    try:
        for f in range(10):
            out = r.frame(f)
            if f % every:
                assert out == {}
                continue
            assert sorted(out) == [0, 1]
            for jpeg in out.values():
                img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                assert max(img.shape[:2]) == 640 and img.shape[:2] == (360, 640)
        assert r.frame(120) == {}  # past the end of the 120-frame videos
    finally:
        r.close()


def test_preview_reader_uses_videos_not_detections(paths):
    take = paths.recordings / TAKE_ID
    (take / "camera_0_BASELINE_NEAR.mp4").rename(take / "camera_4_BASELINE_FAR.mp4")
    r = PreviewReader(take, 30.0)
    try:
        assert sorted(r.frame(0)) == [1, 4]
    finally:
        r.close()
