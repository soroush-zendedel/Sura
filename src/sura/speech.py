"""Qwen TTS inference through the CPU-only GGUF native runtime."""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import Event, Thread
from typing import Iterator

import numpy as np
import soundfile as sf


SAMPLE_RATE = 24_000


@contextmanager
def quiet_native_output():
    """Hide direct C/C++ stdout and stderr while the native runtime runs."""
    import ctypes
    import sys

    sys.stdout.flush()
    sys.stderr.flush()
    saved_stdout = os.dup(1)
    saved_stderr = os.dup(2)
    sink = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(sink, 1)
        os.dup2(sink, 2)
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        try:
            ctypes.CDLL(None).fflush(None)
        except (AttributeError, OSError):
            pass
        os.dup2(saved_stdout, 1)
        os.dup2(saved_stderr, 2)
        os.close(saved_stdout)
        os.close(saved_stderr)
        os.close(sink)


class QwenSpeech:
    def __init__(self, talker: Path, codec: Path, reference: Path | None = None, *,
                 reference_text: str = "", language: str = "english",
                 cpu_threads: int = 6, cpu_codec_threads: int = 6,
                 cpu_stream_frames: int = 4, voice_profiles=None, personas=None,
                 default_persona_id: str = "default"):
        import qwentts_cpp_cpu

        for label, path in (("talker GGUF", talker), ("codec GGUF", codec)):
            if not Path(path).is_file():
                raise FileNotFoundError(f"{label} file does not exist: {path}")
        profiles = dict(voice_profiles or {})
        persona_profiles = {key: dict(value) for key, value in (personas or {}).items()}
        if not profiles:
            if reference is None:
                if not persona_profiles:
                    raise ValueError("a reference WAV or configured personas are required")
            else:
                profiles = {"neutral": (reference, reference_text)}
        if profiles:
            persona_profiles.setdefault(default_persona_id, {}).update(profiles)
        for label, path in (("talker", talker), ("codec", codec)):
            if Path(path).suffix.lower() != ".gguf":
                raise ValueError(f"{label} model must be a GGUF file: {path}")
        if qwentts_cpp_cpu.CPU_ONLY is not True:
            raise RuntimeError("The installed Qwen native runtime is not CPU-only")
        self._native = qwentts_cpp_cpu.QwenTTS(
            talker, codec, cpu_threads=cpu_threads or None,
            cpu_codec_threads=cpu_codec_threads,
            cpu_stream_frames=cpu_stream_frames,
        )
        self._voices = {}
        for persona_id, emotions in persona_profiles.items():
            if "neutral" not in emotions:
                self._native.close()
                raise ValueError(f"persona {persona_id!r} must configure a neutral voice")
            self._voices[persona_id] = {}
            for emotion_id, (profile_path, profile_text) in emotions.items():
                if not Path(profile_path).is_file():
                    self._native.close()
                    raise FileNotFoundError(f"persona {persona_id!r} emotion {emotion_id!r} WAV does not exist: {profile_path}")
                audio, rate = sf.read(profile_path, dtype="float32", always_2d=True)
                if not len(audio) or rate <= 0:
                    self._native.close()
                    raise ValueError(f"persona {persona_id!r} emotion {emotion_id!r} WAV contains no audio samples")
                mono = audio.mean(axis=1)
                if rate != SAMPLE_RATE:
                    old_x = np.arange(len(mono), dtype=np.float64) / rate
                    new_len = round(len(mono) * SAMPLE_RATE / rate)
                    new_x = np.arange(new_len, dtype=np.float64) / SAMPLE_RATE
                    mono = np.interp(new_x, old_x, mono).astype(np.float32)
                self._voices[persona_id][emotion_id] = (self._native.extract_voice_ref(mono), profile_text.strip() or None)
        self._language = language
        if default_persona_id not in self._voices:
            self._native.close()
            raise ValueError(f"default persona {default_persona_id!r} is not configured")
        self._default_persona_id = default_persona_id

    @property
    def persona_ids(self) -> set[str]:
        return set(self._voices)

    def resolve_selection(self, persona_id: str, emotion_id: str) -> tuple[str, str]:
        if persona_id not in self._voices:
            raise ValueError(f"unknown persona: {persona_id}")
        if emotion_id in self._voices[persona_id]:
            return persona_id, emotion_id
        return self._default_persona_id, "neutral"

    def resolve_emotion(self, persona_id: str, emotion_id: str) -> str:
        return self.resolve_selection(persona_id, emotion_id)[1]

    def stream(self, text: str, cancellation: Event | None = None,
               persona_id: str = "default", emotion_id: str = "neutral") -> Iterator[np.ndarray]:
        if persona_id not in self._voices:
            raise ValueError(f"unknown persona: {persona_id}")
        resolved_persona, resolved_emotion = self.resolve_selection(persona_id, emotion_id)
        voice, reference_text = self._voices[resolved_persona][resolved_emotion]
        voice_args = {"ref_spk_emb": voice.ref_spk_emb}
        if reference_text:
            voice_args.update(ref_codes=voice.ref_codes, ref_text=reference_text)
        native_stream = self._native.stream(
            text=text,
            lang=self._language,
            **voice_args,
        )
        try:
            for samples, _rate in native_stream:
                if cancellation is not None and cancellation.is_set():
                    return
                yield samples
        finally:
            close = getattr(native_stream, "close", None)
            if close is not None:
                close()

    def close(self) -> None:
        self._native.close()


def sentence_fragments(chunks: Iterator[str], *, max_chars: int = 180,
                       group_sentences: bool = False) -> Iterator[str]:
    """Turn token fragments into speakable chunks, optionally batching sentences."""
    pending = ""
    grouped = ""

    def emit(piece: str):
        nonlocal grouped
        if not group_sentences:
            yield piece
            return
        if grouped and len(grouped) + 1 + len(piece) > max_chars:
            yield grouped
            grouped = piece
        else:
            grouped = f"{grouped} {piece}".strip()

    def split_long_piece(piece: str):
        while len(piece) > max_chars:
            boundary = piece.rfind(" ", 0, max_chars + 1)
            if boundary < max_chars // 2:
                boundary = max_chars
            yield piece[:boundary].strip()
            piece = piece[boundary:].lstrip()
        if piece:
            yield piece

    for chunk in chunks:
        pending += chunk
        while True:
            boundary = next((i + 1 for i, char in enumerate(pending)
                             if char in ".!?。！？\n"), None)
            if boundary is None:
                break
            piece, pending = pending[:boundary].strip(), pending[boundary:].lstrip()
            if piece:
                for fragment in split_long_piece(piece):
                    yield from emit(fragment)
        while len(pending) >= max_chars:
            boundary = pending.rfind(" ", 0, max_chars + 1)
            if boundary < max_chars // 2:
                break
            yield from emit(pending[:boundary].strip())
            pending = pending[boundary:].lstrip()
    if pending.strip():
        for fragment in split_long_piece(pending.strip()):
            yield from emit(fragment)
    if grouped:
        yield grouped


def pcm16_bytes(samples: np.ndarray) -> bytes:
    """Encode a normalized mono float frame as little-endian PCM16."""
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class AudioPlayer:
    """Stream mono PCM frames to an optional installed ffplay executable."""

    def __init__(self):
        self._process = None
        self._error = None
        self._closed = False
        self._samples_written = 0
        self._frames = None
        self._writer = None
        executable = shutil.which("ffplay")
        if executable is None:
            self._error = "ffplay was not found; install FFmpeg to enable live playback"
            return
        try:
            self._process = subprocess.Popen(
                [executable, "-hide_banner", "-loglevel", "error", "-nodisp",
                 "-autoexit", "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1",
                 "-i", "pipe:0"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            self._frames = queue.Queue(maxsize=32)
            self._writer = Thread(target=self._write_frames, daemon=True,
                                  name="sura-audio-playback")
            self._writer.start()
        except OSError as exc:
            self._error = f"could not start ffplay: {exc}"
            if self._process is not None:
                self._process.kill()

    @property
    def available(self) -> bool:
        return self._process is not None and self._error is None

    def write(self, samples: np.ndarray) -> None:
        if not self.available:
            return
        process = self._process
        if process.poll() is not None:
            self._error = "ffplay stopped before playback finished"
            return
        try:
            self._frames.put_nowait(pcm16_bytes(samples))
            self._samples_written += len(samples)
        except queue.Full:
            self._error = "ffplay could not keep up with the generated audio"
            process.terminate()

    def _write_frames(self) -> None:
        while True:
            payload = self._frames.get()
            if payload is None:
                return
            try:
                self._process.stdin.write(payload)
                self._process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._error = f"ffplay could not accept audio: {exc}"
                self._process.terminate()
                return

    def close(self) -> str | None:
        if self._closed:
            return self._error
        self._closed = True
        process = self._process
        if process is None:
            return self._error
        if self._writer is not None and self._writer.is_alive():
            try:
                self._frames.put(None, timeout=1)
            except queue.Full:
                process.terminate()
            self._writer.join(timeout=2)
            if self._writer.is_alive():
                process.terminate()
                self._writer.join(timeout=1)
        if process.stdin is not None:
            if not process.stdin.closed:
                process.stdin.close()
            process.stdin = None
        try:
            timeout = max(5.0, self._samples_written / SAMPLE_RATE + 3.0)
            _stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                _stdout, stderr = process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                _stdout, stderr = process.communicate()
            self._error = "ffplay did not finish after its audio input closed"
        if process.returncode and self._error is None:
            detail = stderr.decode("utf-8", errors="replace").strip()
            self._error = detail or f"ffplay exited with status {process.returncode}"
        return self._error


class WavWriter:
    """Stream generated float frames into a unique mono PCM16 WAV file."""

    def __init__(self, directory: Path | None = None, *, output_path: Path | None = None):
        if output_path is None:
            target_dir = Path(directory) if directory is not None else Path.cwd()
            stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
            descriptor, name = tempfile.mkstemp(prefix=f"sura-{stamp}-", suffix=".wav",
                                                 dir=target_dir)
            os.close(descriptor)
            self.path = Path(name)
            self.path.unlink()
        else:
            self.path = Path(output_path).expanduser().resolve()
            if self.path.exists():
                raise FileExistsError(self.path)
        descriptor, working_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".pending", dir=self.path.parent
        )
        os.close(descriptor)
        self._working_path = Path(working_name)
        self._closed = False
        try:
            self._file = sf.SoundFile(
                self._working_path,
                mode="w",
                samplerate=SAMPLE_RATE,
                channels=1,
                format="WAV",
                subtype="PCM_16",
            )
        except Exception:
            self._working_path.unlink(missing_ok=True)
            raise

    def write(self, samples: np.ndarray) -> None:
        self._file.write(np.asarray(samples, dtype=np.float32))

    def close(self) -> None:
        if not self._closed:
            self._file.close()
            self._closed = True
            try:
                os.link(self._working_path, self.path)
            except Exception:
                self._working_path.unlink(missing_ok=True)
                raise
            self._working_path.unlink(missing_ok=True)

    def discard(self) -> None:
        if not self._closed:
            try:
                self._file.close()
            finally:
                self._closed = True
        self._working_path.unlink(missing_ok=True)
