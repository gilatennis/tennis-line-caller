"""Fan-out of run messages to every connected browser.

publish/publish_preview/register/unregister run on the event loop thread; the worker thread
uses the *_threadsafe variants, which hand over via loop.call_soon_threadsafe. JSON messages
are never dropped; previews keep only the newest frame per camera per client, so a stalled
client costs at most one JPEG per camera plus the (small) JSON backlog.
"""

import asyncio
from collections import deque


class Client:
    def __init__(self):
        self.messages: deque[dict] = deque()
        self.previews: dict[int, bytes] = {}  # cam -> newest JPEG, least recently updated first
        self._wake = asyncio.Event()

    def _push(self, msg: dict) -> None:
        self.messages.append(msg)
        self._wake.set()

    def _push_preview(self, cam: int, jpeg: bytes) -> None:
        self.previews.pop(cam, None)
        self.previews[cam] = jpeg
        self._wake.set()

    async def next(self) -> dict | bytes:
        """The next JSON message, else the next preview as bytes([cam]) + JPEG; waits if none."""
        while True:
            if self.messages:
                return self.messages.popleft()
            if self.previews:
                cam = next(iter(self.previews))
                return bytes([cam]) + self.previews.pop(cam)
            self._wake.clear()
            await self._wake.wait()


class Broadcaster:
    def __init__(self):
        self._clients: set[Client] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def register(self) -> Client:
        c = Client()
        self._clients.add(c)
        return c

    def unregister(self, client: Client) -> None:
        self._clients.discard(client)

    def publish(self, msg: dict) -> None:
        for c in self._clients:
            c._push(msg)

    def publish_preview(self, cam: int, jpeg: bytes) -> None:
        for c in self._clients:
            c._push_preview(cam, jpeg)

    def _hand_over(self, fn, *args) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:  # closed between the check and the call (shutdown)
            pass

    def publish_threadsafe(self, msg: dict) -> None:
        self._hand_over(self.publish, msg)

    def publish_preview_threadsafe(self, cam: int, jpeg: bytes) -> None:
        self._hand_over(self.publish_preview, cam, jpeg)
