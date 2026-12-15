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
    def __init__(self, talker: Path, codec: Path, reference: Path, *,
                 reference_text: str = "", language: str = "english",
                 cpu_threads: int = 6, cpu_codec_threads: int = 6,
                 cpu_stream_frames: int = 4):
        import qwentts_cpp_cpu

        for label, path in (("talker GGUF", talker), ("codec GGUF", codec),
                            ("reference WAV", reference)):
            if not Path(path).is_file():
                raise FileNotFoundError(f"{label} file does not exist: {path}")
        for label, path in (("talker", talker), ("codec", codec)):
            if Path(path).suffix.lower() != ".gguf":
                raise ValueError(f"{label} model must be a GGUF file: {path}")
        audio, rate = sf.read(reference, dtype="float32", always_2d=True)
        if not len(audio) or rate <= 0:
            raise ValueError(f"reference WAV contains no audio samples: {reference}")
        mono = audio.mean(axis=1)
        if rate != SAMPLE_RATE:
            old_x = np.arange(len(mono), dtype=np.float64) / rate
            new_len = round(len(mono) * SAMPLE_RATE / rate)
            new_x = np.arange(new_len, dtype=np.float64) / SAMPLE_RATE
            mono = np.interp(new_x, old_x, mono).astype(np.float32)
        if qwentts_cpp_cpu.CPU_ONLY is not True:
            raise RuntimeError("The installed Qwen native runtime is not CPU-only")
        self._native = qwentts_cpp_cpu.QwenTTS(
            talker, codec, cpu_threads=cpu_threads or None,
            cpu_codec_threads=cpu_codec_threads,
            cpu_stream_frames=cpu_stream_frames,
        )
        self._voice = self._native.extract_voice_ref(mono)
        self._reference_text = reference_text.strip() or None
        self._language = language

    def stream(self, text: str, cancellation: Event | None = None) -> Iterator[np.ndarray]:
        voice_args = {"ref_spk_emb": self._voice.ref_spk_emb}
        if self._reference_text:
            voice_args.update(ref_codes=self._voice.ref_codes,
                              ref_text=self._reference_text)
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
