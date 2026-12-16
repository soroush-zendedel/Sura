import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from sura.service import SpeechWebSocketServer
from sura.speech import WavWriter


class FakeWebSocket:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.sent = []

    def __aiter__(self):
        return self

    async def __anext__(self):
        message = await self.incoming.get()
        if message is None:
            raise StopAsyncIteration
        return message

    async def send(self, payload):
        self.sent.append(payload)

    async def feed(self, message):
        await self.incoming.put(json.dumps(message))

    async def close_input(self):
        await self.incoming.put(None)

    async def wait_for(self, predicate):
        async def wait():
            while not predicate(self.sent):
                await asyncio.sleep(0.002)
        await asyncio.wait_for(wait(), timeout=2)

    def events(self):
        return [json.loads(item) for item in self.sent if isinstance(item, str)]


class FakeSpeech:
    def __init__(self):
        self.started = []
        self.requested = []
        self.persona_ids = {"default", "ravi"}

    def stream(self, text, cancellation, persona_id="sura", emotion_id="neutral"):
        self.requested.append((text, persona_id, emotion_id))
        effective_persona, effective_emotion = self.resolve_selection(persona_id, emotion_id)
        self.started.append((text, effective_persona, effective_emotion))
        for _ in range(4):
            if cancellation.is_set():
                return
            time.sleep(0.003)
            if cancellation.is_set():
                return
            yield np.array([0.25, -0.25], dtype=np.float32)

    def resolve_selection(self, persona_id, emotion_id):
        return ("default", "neutral") if persona_id == "ravi" and emotion_id == "cheerful" else (persona_id, emotion_id)


class SpeechServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self):
        current = asyncio.current_task()
        pending = [task for task in asyncio.all_tasks()
                   if task is not current and not task.done()]
        if pending:
            details = [f"{task!r}: {task.get_stack()}" for task in pending]
            self.fail("service left background tasks running: " + "\n".join(details))

    async def test_server_waits_idle_then_streams_pcm_and_end_event(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        handler = asyncio.create_task(SpeechWebSocketServer(speech).handler(websocket))

        await websocket.wait_for(lambda sent: any(
            isinstance(item, str) and json.loads(item).get("type") == "ready" for item in sent
        ))
        await asyncio.sleep(0.02)
        self.assertEqual(speech.started, [])

        await websocket.feed({"type": "start", "turn_id": "one"})
        await websocket.feed({"type": "text", "turn_id": "one", "text": "Hello."})
        await websocket.feed({"type": "end", "turn_id": "one"})
        await websocket.wait_for(lambda sent: any(
            isinstance(item, str) and json.loads(item).get("type") == "turn_ended" for item in sent
        ))
        await websocket.close_input()
        await handler

        events = websocket.events()
        self.assertEqual(events[0]["type"], "ready")
        self.assertEqual(events[0]["audio"], {
            "encoding": "pcm_s16le", "sample_rate": 24000, "channels": 1,
        })
        self.assertIn(("Hello.", "default", "neutral"), speech.started)
        self.assertTrue(any(isinstance(item, bytes) for item in websocket.sent))
        self.assertIn("turn_ended", [event["type"] for event in events])

    async def test_paragraph_mode_uses_fresh_native_call_per_paragraph_in_one_turn(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        handler = asyncio.create_task(SpeechWebSocketServer(
            speech, paragraph_based=True
        ).handler(websocket))
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("type") == "ready" for item in sent))

        await websocket.feed({"type": "start", "turn_id": "paragraphs"})
        await websocket.feed({"type": "text", "turn_id": "paragraphs",
                              "text": "First. Second."})
        await websocket.feed({"type": "text", "turn_id": "paragraphs",
                              "text": "\nNext paragraph.\n"})
        await websocket.feed({"type": "end", "turn_id": "paragraphs"})
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("type") == "turn_ended" for item in sent))
        await websocket.close_input()
        await handler

        self.assertEqual([item[0] for item in speech.requested],
                         ["First. Second.", "Next paragraph."])
        self.assertEqual({event.get("turn_id") for event in websocket.events()
                          if event.get("type") == "turn_ended"}, {"paragraphs"})

    async def test_server_cli_defaults_apply_when_client_omits_persona_and_emotion(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        handler = asyncio.create_task(SpeechWebSocketServer(
            speech, default_persona_id="ravi", default_emotion_id="calm"
        ).handler(websocket))
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("type") == "ready" for item in sent))

        await websocket.feed({"type": "start", "turn_id": "cli-defaults"})
        await websocket.feed({"type": "text", "turn_id": "cli-defaults", "text": "Hello."})
        await websocket.feed({"type": "end", "turn_id": "cli-defaults"})
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("type") == "turn_ended" for item in sent))
        await websocket.close_input()
        await handler

        started = next(event for event in websocket.events()
                       if event.get("type") == "turn_started")
        self.assertEqual(started["persona_id"], "ravi")
        self.assertEqual(started["emotion_id"], "calm")
        self.assertIn(("Hello.", "ravi", "calm"), speech.started)

    async def test_profile_is_captured_at_start_and_unknown_profile_rejected(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        handler = asyncio.create_task(SpeechWebSocketServer(speech).handler(websocket))
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("type") == "ready" for item in sent))
        await websocket.feed({"type": "start", "turn_id": "bad", "persona_id": "missing"})
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("code") == "unknown_persona" for item in sent))
        self.assertEqual(speech.started, [])
        await websocket.feed({"type": "start", "turn_id": "bad-emotion",
                              "persona_id": "default", "emotion_id": "not-an-emotion"})
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("code") == "unknown_emotion" for item in sent))
        await websocket.feed({"type": "start", "turn_id": "good", "persona_id": "ravi", "emotion_id": "cheerful"})
        await websocket.feed({"type": "text", "turn_id": "good", "text": "Hello."})
        await websocket.feed({"type": "end", "turn_id": "good"})
        await websocket.wait_for(lambda sent: any(isinstance(item, str) and
            json.loads(item).get("type") == "turn_ended" for item in sent))
        started = next(event for event in websocket.events()
                       if event.get("type") == "turn_started" and event.get("turn_id") == "good")
        self.assertEqual(started["effective_persona_id"], "default")
        self.assertEqual(started["effective_emotion_id"], "neutral")
        self.assertTrue(started["emotion_fallback"])
        await websocket.close_input()
        await handler
        self.assertIn(("Hello.", "ravi", "cheerful"), speech.requested)
        self.assertIn(("Hello.", "default", "neutral"), speech.started)

    async def test_stop_drops_old_turn_audio_and_accepts_a_fresh_turn(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        handler = asyncio.create_task(SpeechWebSocketServer(speech).handler(websocket))
        await websocket.wait_for(lambda sent: any(
            isinstance(item, str) and json.loads(item).get("type") == "ready" for item in sent
        ))

        await websocket.feed({"type": "start", "turn_id": "old"})
        await websocket.feed({"type": "text", "turn_id": "old", "text": "Old turn."})
        await websocket.wait_for(lambda sent: any(isinstance(item, bytes) for item in sent))
        await websocket.feed({"type": "stop", "turn_id": "old"})
        await websocket.wait_for(lambda sent: any(
            isinstance(item, str) and json.loads(item).get("type") == "turn_stopped" for item in sent
        ))
        stopped_at = len(websocket.sent) - 1

        await websocket.feed({"type": "start", "turn_id": "new"})
        await websocket.feed({"type": "text", "turn_id": "new", "text": "New turn."})
        await websocket.feed({"type": "end", "turn_id": "new"})
        await websocket.wait_for(lambda sent: any(
            isinstance(item, str) and json.loads(item).get("type") == "turn_ended"
            and json.loads(item).get("turn_id") == "new" for item in sent
        ))
        await websocket.close_input()
        await handler

        between_turns = websocket.sent[stopped_at + 1:]
        first_new_turn = next(index for index, item in enumerate(between_turns)
                              if isinstance(item, str)
                              and json.loads(item).get("type") == "turn_started"
                              and json.loads(item).get("turn_id") == "new")
        self.assertFalse(any(isinstance(item, bytes) for item in between_turns[:first_new_turn]))
        self.assertEqual(speech.started, [("Old turn.", "default", "neutral"), ("New turn.", "default", "neutral")])

    async def test_one_shot_synthesizes_saves_unique_wavs_and_accepts_next_request(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("sura.service.WavWriter", lambda: WavWriter(Path(temp_dir))):
                handler = asyncio.create_task(SpeechWebSocketServer(speech).handler(websocket))
                await websocket.wait_for(lambda sent: any(
                    isinstance(item, str) and json.loads(item).get("type") == "ready"
                    for item in sent
                ))
                for turn_id, text in (("one", "First."), ("two", "Second.")):
                    await websocket.feed({"type": "synthesize", "turn_id": turn_id, "text": text})
                    await websocket.wait_for(lambda sent, turn_id=turn_id: any(
                        isinstance(item, str)
                        and json.loads(item).get("type") == "turn_ended"
                        and json.loads(item).get("turn_id") == turn_id
                        for item in sent
                    ))
                await websocket.close_input()
                await handler

            saved_events = [event for event in websocket.events() if event.get("type") == "audio_saved"]
            self.assertEqual(len(saved_events), 2)
            self.assertNotEqual(saved_events[0]["filename"], saved_events[1]["filename"])
            for event in saved_events:
                path = Path(temp_dir) / event["filename"]
                info = sf.info(path)
                self.assertEqual(info.samplerate, 24000)
                self.assertEqual(info.channels, 1)
                self.assertEqual(info.subtype, "PCM_16")
        self.assertEqual(speech.started, [("First.", "default", "neutral"), ("Second.", "default", "neutral")])

    async def test_stopping_saved_stream_discards_partial_wav(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("sura.service.WavWriter", lambda: WavWriter(Path(temp_dir))):
                handler = asyncio.create_task(SpeechWebSocketServer(speech).handler(websocket))
                await websocket.wait_for(lambda sent: any(
                    isinstance(item, str) and json.loads(item).get("type") == "ready"
                    for item in sent
                ))
                await websocket.feed({"type": "start", "turn_id": "saved", "save_wav": True})
                await websocket.feed({"type": "text", "turn_id": "saved", "text": "Partial."})
                await websocket.wait_for(lambda sent: any(isinstance(item, bytes) for item in sent))
                await websocket.feed({"type": "stop", "turn_id": "saved"})
                await websocket.wait_for(lambda sent: any(
                    isinstance(item, str) and json.loads(item).get("type") == "turn_stopped"
                    for item in sent
                ))
                await websocket.close_input()
                await handler
            self.assertEqual(list(Path(temp_dir).glob("*.wav")), [])

    async def test_malformed_messages_return_protocol_error(self):
        speech = FakeSpeech()
        websocket = FakeWebSocket()
        handler = asyncio.create_task(SpeechWebSocketServer(speech).handler(websocket))
        await websocket.wait_for(lambda sent: any(
            isinstance(item, str) and json.loads(item).get("type") == "ready" for item in sent
        ))
        await websocket.incoming.put("not-json")
        await websocket.wait_for(lambda sent: any(
            isinstance(item, str) and json.loads(item).get("code") == "invalid_message"
            for item in sent
        ))
        await websocket.close_input()
        await handler
        self.assertEqual(speech.started, [])


if __name__ == "__main__":
    unittest.main()
