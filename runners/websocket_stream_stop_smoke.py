"""Exercise Sura's live WebSocket streaming, stop, and connection reuse.

Prerequisites: start the configured Sura server in another terminal with
``venv/bin/sura`` (or the installed ``sura`` command), and run this from the
repository root with ``python3 runners/websocket_stream_stop_smoke.py``.
The server must be reachable at its configured host and port. Success prints
the ready event, a streamed PCM frame, a stop acknowledgement, and the fresh
turn's frame count and completion event.
"""

import asyncio
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sura.config import load_config  # noqa: E402


async def run_smoke() -> None:
    try:
        import websockets
    except ImportError as exc:
        raise SystemExit("Install Sura's dependencies, including websockets>=14.") from exc

    config = load_config()
    url = f"ws://{config.host}:{config.port}/v1/stream"

    async with websockets.connect(url) as websocket:
        async def receive(expected: str):
            while True:
                message = await asyncio.wait_for(websocket.recv(), timeout=120)
                if isinstance(message, bytes):
                    if expected == "audio":
                        return message
                    raise AssertionError(f"Unexpected audio while waiting for {expected}")
                event = json.loads(message)
                if event.get("type") == expected:
                    return event

        print("Connected:", await receive("ready"))

        await websocket.send(json.dumps({"type": "start", "turn_id": "smoke-stop"}))
        await receive("turn_started")
        await websocket.send(json.dumps({
            "type": "text",
            "turn_id": "smoke-stop",
            "text": "This is the first streamed sentence. Here is another sentence.",
        }))
        frame = await receive("audio")
        print(f"Streaming check passed: received {len(frame)} bytes of PCM.")

        await websocket.send(json.dumps({"type": "stop", "turn_id": "smoke-stop"}))
        print("Stop check passed:", await receive("turn_stopped"))

        await websocket.send(json.dumps({"type": "start", "turn_id": "smoke-fresh"}))
        await receive("turn_started")
        await websocket.send(json.dumps({
            "type": "text",
            "turn_id": "smoke-fresh",
            "text": "This fresh turn confirms the connection can be reused.",
        }))
        await websocket.send(json.dumps({"type": "end", "turn_id": "smoke-fresh"}))

        frames = 0
        while True:
            message = await asyncio.wait_for(websocket.recv(), timeout=120)
            if isinstance(message, bytes):
                frames += 1
                continue
            event = json.loads(message)
            if event.get("type") == "turn_ended":
                print(f"Fresh turn passed: received {frames} PCM frames; {event}")
                break


if __name__ == "__main__":
    asyncio.run(run_smoke())
