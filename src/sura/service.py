"""WebSocket text-to-audio service with per-turn stop control."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import queue
import threading
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field as dataclass_field
from typing import Any

from .config import SUPPORTED_EMOTION_IDS
from .speech import (SAMPLE_RATE, QwenSpeech, WavWriter, paragraph_fragments,
                     pcm16_bytes, sentence_fragments)


logger = logging.getLogger("sura")
PROTOCOL = "sura.v1"
MAX_TEXT_QUEUE = 256
MAX_TEXT_BUFFER_BYTES = 64 * 1024
MAX_AUDIO_QUEUE = 8


@dataclass
class _Turn:
    turn_id: str
    text: queue.Queue[str]
    cancellation: threading.Event
    input_done: threading.Event
    task: asyncio.Task | None = None
    thread: threading.Thread | None = None
    done: asyncio.Future | None = None
    lock_acquired: bool = True
    one_shot: bool = False
    save_wav: bool = False
    persona_id: str = "default"
    emotion_id: str = "neutral"
    pending_bytes: int = 0
    text_lock: threading.Lock = dataclass_field(default_factory=threading.Lock)


@dataclass
class _Outbound:
    turn_id: str | None
    payload: str | bytes
    cancellation: threading.Event | None = None
    sent: asyncio.Future | None = None


class SpeechWebSocketServer:
    """One active CPU synthesis turn at a time, shared across connections."""

    def __init__(self, speech: QwenSpeech, segment_max_chars: int = 180,
                 default_persona_id: str = "default", default_emotion_id: str = "neutral",
                 paragraph_based: bool = False, paragraph_max_chars: int = 1200):
        self._speech = speech
        self._segment_max_chars = segment_max_chars
        self._paragraph_based = paragraph_based
        self._paragraph_max_chars = paragraph_max_chars
        self._default_persona_id = default_persona_id
        self._default_emotion_id = default_emotion_id
        self._engine_lock = threading.Lock()

    async def handler(self, websocket: Any) -> None:
        outgoing: asyncio.Queue[_Outbound | None] = asyncio.Queue(MAX_AUDIO_QUEUE)
        sender = asyncio.create_task(self._send_loop(websocket, outgoing))
        loop = asyncio.get_running_loop()
        current: _Turn | None = None
        used_turn_ids: set[str] = set()

        def finish_turn(turn: _Turn) -> None:
            nonlocal current
            if current is turn:
                current = None

        request = getattr(websocket, "request", None)
        path = getattr(request, "path", "/v1/stream")
        if path != "/v1/stream":
            await websocket.close(code=1008, reason="connect to /v1/stream")
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sender
            return
        await outgoing.put(_Outbound(None, json.dumps({
            "type": "ready",
            "protocol": PROTOCOL,
            "audio": {"encoding": "pcm_s16le", "sample_rate": SAMPLE_RATE, "channels": 1},
        })))
        try:
            async for raw in websocket:
                message = self._decode_message(raw)
                if message is None:
                    await self._event(outgoing, None, {"type": "error", "code": "invalid_message",
                                                       "message": "send a JSON object"})
                    continue
                kind = message.get("type")

                if kind in ("start", "synthesize"):
                    turn_id = message.get("turn_id")
                    one_shot_text = message.get("text") if kind == "synthesize" else None
                    save_wav = message.get("save_wav", kind == "synthesize")
                    persona_id = message.get("persona_id", self._default_persona_id)
                    emotion_id = message.get("emotion_id", self._default_emotion_id)
                    if not isinstance(turn_id, str) or not turn_id.strip() or len(turn_id) > 128:
                        await self._event(outgoing, None, {"type": "error", "code": "invalid_turn_id",
                                                           "message": "turn requests require a turn_id up to 128 characters"})
                    elif not isinstance(save_wav, bool):
                        await self._event(outgoing, None, {"type": "error", "code": "invalid_save_option",
                                                           "message": "save_wav must be true or false"})
                    elif not isinstance(persona_id, str) or not persona_id.strip():
                        await self._event(outgoing, None, {"type": "error", "code": "invalid_persona_id",
                                                           "message": "persona_id must be a nonempty string"})
                    elif persona_id not in getattr(self._speech, "persona_ids", {self._default_persona_id}):
                        await self._event(outgoing, None, {"type": "error", "code": "unknown_persona",
                                                           "message": f"unknown persona: {persona_id}"})
                    elif not isinstance(emotion_id, str) or not emotion_id.strip():
                        await self._event(outgoing, None, {"type": "error", "code": "invalid_emotion_id",
                                                           "message": "emotion_id must be a nonempty string"})
                    elif emotion_id not in SUPPORTED_EMOTION_IDS:
                        await self._event(outgoing, None, {"type": "error", "code": "unknown_emotion",
                                                           "message": f"unknown emotion: {emotion_id}"})
                    elif kind == "synthesize" and (not isinstance(one_shot_text, str) or not one_shot_text.strip()):
                        await self._event(outgoing, None, {"type": "error", "code": "invalid_text",
                                                           "message": "synthesize requires a non-empty text field"})
                    elif kind == "synthesize" and len(one_shot_text.encode("utf-8")) > MAX_TEXT_BUFFER_BYTES:
                        await self._event(outgoing, None, {"type": "error", "code": "text_too_large",
                                                           "message": "one-shot text exceeds Sura's 64 KiB limit"})
                    elif current is not None:
                        await self._event(outgoing, None, {"type": "error", "code": "turn_active",
                                                           "message": "stop or end the active turn before starting another"})
                    elif turn_id in used_turn_ids:
                        await self._event(outgoing, None, {"type": "error", "code": "turn_id_reused",
                                                           "message": "each turn on a connection needs a new turn_id"})
                    elif not self._engine_lock.acquire(blocking=False):
                        await self._event(outgoing, None, {"type": "error", "code": "busy",
                                                           "message": "another client is using the CPU TTS runtime"})
                    else:
                        used_turn_ids.add(turn_id)
                        state = _Turn(turn_id, queue.Queue(MAX_TEXT_QUEUE), threading.Event(),
                                      threading.Event(), one_shot=kind == "synthesize",
                                      save_wav=save_wav, persona_id=persona_id, emotion_id=emotion_id)
                        if kind == "synthesize":
                            state.text.put_nowait(one_shot_text)
                            state.pending_bytes = len(one_shot_text.encode("utf-8"))
                            state.input_done.set()
                        current = state
                        resolve_selection = getattr(
                            self._speech, "resolve_selection",
                            lambda p, e: (p, getattr(self._speech, "resolve_emotion", lambda _p, x: x)(p, e)))
                        effective_persona_id, resolved_emotion = resolve_selection(persona_id, emotion_id)
                        await self._event(outgoing, turn_id, {
                            "type": "turn_started", "turn_id": turn_id,
                            "mode": "one-shot" if kind == "synthesize" else "stream",
                            "save_wav": save_wav,
                            "persona_id": persona_id,
                            "emotion_id": emotion_id,
                            "effective_persona_id": effective_persona_id,
                            "effective_emotion_id": resolved_emotion,
                            "emotion_fallback": (effective_persona_id != persona_id
                                                 or resolved_emotion != emotion_id),
                        })
                        state.done = loop.create_future()
                        state.thread = threading.Thread(
                            target=self._run_worker,
                            args=(state, loop, outgoing),
                            name=f"sura-tts-{turn_id}",
                            daemon=True,
                        )
                        state.task = asyncio.create_task(
                            self._wait_worker(state, outgoing, finish_turn)
                        )
                        state.thread.start()
                    continue

                if kind in ("text", "end", "stop"):
                    turn_id = message.get("turn_id")
                    if current is None or turn_id != current.turn_id:
                        await self._event(outgoing, None, {"type": "error", "code": "no_active_turn",
                                                           "message": "start a new turn before sending text or control"})
                        continue

                    if kind == "text":
                        text = message.get("text")
                        if current.input_done.is_set():
                            await self._event(outgoing, current.turn_id,
                                              {"type": "error", "code": "turn_ending",
                                               "message": "no more text is accepted after end"})
                        elif not isinstance(text, str):
                            await self._event(outgoing, current.turn_id,
                                              {"type": "error", "code": "invalid_text",
                                               "message": "text messages require a string text field"})
                        elif text:
                            text_size = len(text.encode("utf-8"))
                            with current.text_lock:
                                over_limit = (
                                    current.pending_bytes + text_size > MAX_TEXT_BUFFER_BYTES
                                    or current.text.full()
                                )
                                if not over_limit:
                                    current.text.put_nowait(text)
                                    current.pending_bytes += text_size
                            if over_limit:
                                await self._finish_turn(current, outgoing, stopped=True,
                                                       reason="input_backpressure")
                                current = None
                        continue

                    if kind == "end":
                        current.input_done.set()
                    else:
                        await self._finish_turn(current, outgoing, stopped=True)
                        current = None
                    continue

                await self._event(outgoing, current.turn_id if current else None,
                                  {"type": "error", "code": "unknown_message",
                                   "message": "message type must be synthesize, start, text, end, or stop"})
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Sura WebSocket connection failed")
        finally:
            if current is not None:
                current.cancellation.set()
                current.input_done.set()
                self._clear_text(current)
                if current.task is not None:
                    await asyncio.shield(current.task)
                self._release_engine(current)
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await sender

    async def _finish_turn(self, turn: _Turn, outgoing: asyncio.Queue[_Outbound | None],
                           *, stopped: bool, reason: str | None = None) -> None:
        if stopped:
            turn.cancellation.set()
            self._clear_text(turn)
        turn.input_done.set()
        if turn.task is not None:
            await asyncio.shield(turn.task)
        self._release_engine(turn)
        if stopped:
            if reason:
                await self._event(outgoing, turn.turn_id,
                                  {"type": "error", "code": reason,
                                   "message": "text arrived faster than Sura could synthesize it; turn stopped"})
            await self._event(outgoing, turn.turn_id,
                              {"type": "turn_stopped", "turn_id": turn.turn_id}, wait_sent=True)

    def _synthesize(self, turn: _Turn, loop: asyncio.AbstractEventLoop,
                    outgoing: asyncio.Queue[_Outbound | None]) -> None:
        wav_writer = None
        try:
            if turn.save_wav:
                wav_writer = WavWriter()
            chunks = self._text_chunks(turn)
            if self._paragraph_based:
                segments = paragraph_fragments(chunks, max_chars=self._paragraph_max_chars)
            else:
                segments = sentence_fragments(chunks, max_chars=self._segment_max_chars)
            for sentence in segments:
                if turn.cancellation.is_set():
                    return
                frames = self._speech.stream(sentence, turn.cancellation,
                                              persona_id=turn.persona_id, emotion_id=turn.emotion_id)
                try:
                    for frame in frames:
                        if turn.cancellation.is_set():
                            return
                        if wav_writer is not None:
                            wav_writer.write(frame)
                        if not self._put_from_thread(
                            loop, outgoing,
                            _Outbound(turn.turn_id, pcm16_bytes(frame), turn.cancellation),
                            turn.cancellation,
                        ):
                            return
                finally:
                    close = getattr(frames, "close", None)
                    if close is not None:
                        close()
            if not turn.cancellation.is_set() and wav_writer is not None:
                wav_writer.close()
                if turn.cancellation.is_set():
                    wav_writer.discard()
                    wav_writer = None
                    return
                self._put_from_thread(
                    loop, outgoing,
                    _Outbound(turn.turn_id, json.dumps({"type": "audio_saved",
                                                        "turn_id": turn.turn_id,
                                                        "filename": wav_writer.path.name})),
                    turn.cancellation,
                )
                wav_writer = None
        except Exception as exc:
            if wav_writer is not None:
                with contextlib.suppress(Exception):
                    wav_writer.discard()
            if not turn.cancellation.is_set():
                self._put_from_thread(
                    loop, outgoing,
                    _Outbound(turn.turn_id, json.dumps({"type": "error", "turn_id": turn.turn_id,
                                                        "code": "synthesis_failed", "message": str(exc)})),
                    turn.cancellation,
                )
        finally:
            if wav_writer is not None:
                with contextlib.suppress(Exception):
                    wav_writer.discard()

    def _run_worker(self, turn: _Turn, loop: asyncio.AbstractEventLoop,
                    outgoing: asyncio.Queue[_Outbound | None]) -> None:
        try:
            self._synthesize(turn, loop, outgoing)
        finally:
            if turn.done is not None:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(self._set_done, turn.done)

    @staticmethod
    def _set_done(future: asyncio.Future) -> None:
        if not future.done():
            future.set_result(None)

    async def _wait_worker(self, turn: _Turn,
                           outgoing: asyncio.Queue[_Outbound | None], on_complete) -> None:
        if turn.done is not None:
            await turn.done
        if turn.thread is not None:
            turn.thread.join()
        if not turn.cancellation.is_set():
            await self._event(outgoing, turn.turn_id,
                              {"type": "turn_ended", "turn_id": turn.turn_id})
        self._release_engine(turn)
        on_complete(turn)

    @staticmethod
    def _text_chunks(turn: _Turn):
        while not turn.cancellation.is_set():
            try:
                chunk = turn.text.get(timeout=0.1)
            except queue.Empty:
                if turn.input_done.is_set():
                    return
                continue
            with turn.text_lock:
                turn.pending_bytes = max(0, turn.pending_bytes - len(chunk.encode("utf-8")))
            yield chunk

    @staticmethod
    def _clear_text(turn: _Turn) -> None:
        with turn.text_lock:
            while True:
                try:
                    turn.text.get_nowait()
                except queue.Empty:
                    turn.pending_bytes = 0
                    return

    def _release_engine(self, turn: _Turn) -> None:
        if turn.lock_acquired:
            self._engine_lock.release()
            turn.lock_acquired = False

    @staticmethod
    def _put_from_thread(loop: asyncio.AbstractEventLoop,
                         outgoing: asyncio.Queue[_Outbound | None], item: _Outbound,
                         cancellation: threading.Event) -> bool:
        try:
            pending = asyncio.run_coroutine_threadsafe(outgoing.put(item), loop)
        except RuntimeError:
            return False
        while not cancellation.is_set():
            try:
                pending.result(timeout=0.1)
                return True
            except FutureTimeout:
                continue
            except Exception:
                return False
        pending.cancel()
        return False

    @staticmethod
    async def _event(outgoing: asyncio.Queue[_Outbound | None], turn_id: str | None,
                     event: dict[str, Any], *, wait_sent: bool = False) -> None:
        sent = asyncio.get_running_loop().create_future() if wait_sent else None
        await outgoing.put(_Outbound(turn_id, json.dumps(event), sent=sent))
        if sent is not None:
            await asyncio.wait_for(sent, timeout=3.0)

    @staticmethod
    async def _send_loop(websocket: Any, outgoing: asyncio.Queue[_Outbound | None]) -> None:
        while True:
            item = await outgoing.get()
            if item is None:
                return
            if item.cancellation is not None and item.cancellation.is_set():
                if item.sent is not None and not item.sent.done():
                    item.sent.set_result(False)
                continue
            try:
                await websocket.send(item.payload)
            except Exception as exc:
                if item.sent is not None and not item.sent.done():
                    item.sent.set_exception(exc)
                raise
            if item.sent is not None and not item.sent.done():
                item.sent.set_result(True)

    @staticmethod
    def _decode_message(raw: str | bytes) -> dict[str, Any] | None:
        if not isinstance(raw, str):
            return None
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return message if isinstance(message, dict) else None


async def serve(host: str, port: int, speech: QwenSpeech, server_factory=None,
                *, segment_max_chars: int = 180, default_persona_id: str = "default",
                default_emotion_id: str = "neutral", paragraph_based: bool = False,
                paragraph_max_chars: int = 1200) -> None:
    if server_factory is None:
        from websockets.asyncio.server import serve as server_factory

    service = SpeechWebSocketServer(speech, segment_max_chars=segment_max_chars,
                                    default_persona_id=default_persona_id,
                                    default_emotion_id=default_emotion_id,
                                    paragraph_based=paragraph_based,
                                    paragraph_max_chars=paragraph_max_chars)
    async with server_factory(
        service.handler,
        host,
        port,
        max_size=64 * 1024,
        max_queue=16,
        ping_interval=20,
        ping_timeout=20,
    ) as server:
        logger.info("Sura listening on ws://%s:%d/v1/stream", host, port)
        await server.serve_forever()


def run_server(config, *, default_persona_id: str | None = None,
               default_emotion_id: str | None = None) -> None:
    try:
        from websockets.asyncio.server import serve as websocket_serve
    except ImportError as exc:
        raise RuntimeError("install Sura's server dependency with: pip install 'websockets>=14'") from exc

    import asyncio

    speech = QwenSpeech(
        config.talker_gguf,
        config.codec_gguf,
        config.voice_reference_wav,
        reference_text=config.voice_reference_text,
        voice_profiles={key: (value.reference_wav, value.reference_text)
                        for key, value in (config.voice_profiles or {}).items()},
        personas={persona: {emotion: (profile.reference_wav, profile.reference_text)
                            for emotion, profile in emotions.items()}
                  for persona, emotions in (config.personas or {}).items()},
        default_persona_id=config.default_persona_id,
        language=config.language,
        cpu_threads=config.cpu_threads,
        cpu_codec_threads=config.cpu_codec_threads,
        cpu_stream_frames=config.cpu_stream_frames,
    )
    try:
        asyncio.run(serve(config.host, config.port, speech, websocket_serve,
                          segment_max_chars=config.segment_max_chars,
                          default_persona_id=default_persona_id or config.default_persona_id,
                          default_emotion_id=(default_emotion_id if default_emotion_id is not None
                                              else config.default_emotion_id),
                          paragraph_based=config.paragraph_based,
                          paragraph_max_chars=config.paragraph_max_chars))
    finally:
        speech.close()
