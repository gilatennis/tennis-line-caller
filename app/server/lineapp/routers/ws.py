import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


async def _until_disconnect(websocket: WebSocket) -> None:
    """Read (and ignore) client frames; returns once the client has gone."""
    try:
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                return
    except (WebSocketDisconnect, RuntimeError):
        return


@router.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    app = websocket.app
    # register first, so nothing published after the snapshot below is missed
    client = app.state.broadcaster.register()
    # the reader sees the disconnect (a closed tab, or uvicorn closing sockets on shutdown) and
    # ends this handler; without it the handler would wait on client.next() forever
    reader = asyncio.create_task(_until_disconnect(websocket))
    try:
        await websocket.send_json({"type": "run_state", **app.state.run_manager.snapshot()})
        while not reader.done():
            nxt = asyncio.ensure_future(client.next())
            await asyncio.wait({nxt, reader}, return_when=asyncio.FIRST_COMPLETED)
            if not nxt.done():
                nxt.cancel()
                break
            msg = nxt.result()
            if isinstance(msg, bytes):
                await websocket.send_bytes(msg)
            else:
                await websocket.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        reader.cancel()
        app.state.broadcaster.unregister(client)
