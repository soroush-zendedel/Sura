"""Qwen TTS inference through the CPU-only GGUF native runtime."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Iterator

import numpy as np
import soundfile as sf


SAMPLE_RATE = 24_000


class QwenSpeech:
    def __init__(self, talker: Path, codec: Path, reference: Path, *,
                 reference_text: str = "", language: str = "english",
                 cpu_threads: int = 0):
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


def sentence_fragments(chunks: Iterator[str], *, max_chars: int = 180) -> Iterator[str]:
    """Turn token fragments into short, speakable chunks."""
    pending = ""
    for chunk in chunks:
        pending += chunk
        while True:
            boundary = next((i + 1 for i, char in enumerate(pending)
                             if char in ".!?。！？\n"), None)
            if boundary is None:
                break
            piece, pending = pending[:boundary].strip(), pending[boundary:].lstrip()
            if piece:
                yield piece
        while len(pending) >= max_chars:
            boundary = pending.rfind(" ", 0, max_chars + 1)
            if boundary < max_chars // 2:
                break
            yield pending[:boundary].strip()
            pending = pending[boundary:].lstrip()
    if pending.strip():
        yield pending.strip()


def pcm16_bytes(samples: np.ndarray) -> bytes:
    """Encode a normalized mono float frame as little-endian PCM16."""
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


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
        else:
            self.path = Path(output_path).expanduser().resolve()
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
            os.close(descriptor)
        self._closed = False
        try:
            self._file = sf.SoundFile(
                self.path,
                mode="w",
                samplerate=SAMPLE_RATE,
                channels=1,
                format="WAV",
                subtype="PCM_16",
            )
        except Exception:
            self.path.unlink(missing_ok=True)
            raise

    def write(self, samples: np.ndarray) -> None:
        self._file.write(np.asarray(samples, dtype=np.float32))

    def close(self) -> None:
        if not self._closed:
            self._file.close()
            self._closed = True

    def discard(self) -> None:
        try:
            self.close()
        finally:
            self.path.unlink(missing_ok=True)
