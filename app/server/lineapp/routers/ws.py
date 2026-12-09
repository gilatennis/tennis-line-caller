from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


@router.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    app = websocket.app
    # register first, so nothing published after the snapshot below is missed
    client = app.state.broadcaster.register()
    try:
        await websocket.send_json({"type": "run_state", **app.state.run_manager.snapshot()})
        while True:
            msg = await client.next()
            if isinstance(msg, bytes):
                await websocket.send_bytes(msg)
            else:
                await websocket.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        app.state.broadcaster.unregister(client)
