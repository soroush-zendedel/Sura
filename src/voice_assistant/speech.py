"""Qwen TTS inference through the CPU-only GGUF native runtime."""

from __future__ import annotations

import wave
from pathlib import Path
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

    def stream(self, text: str) -> Iterator[np.ndarray]:
        voice_args = {"ref_spk_emb": self._voice.ref_spk_emb}
        if self._reference_text:
            voice_args.update(ref_codes=self._voice.ref_codes,
                              ref_text=self._reference_text)
        for samples, _rate in self._native.stream(
            text=text,
            lang=self._language,
            **voice_args,
        ):
            yield samples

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


class AudioOutput:
    def __init__(self, *, device_index: int | None = None):
        self._device_index = device_index

    def __enter__(self):
        import pyaudio

        self._audio = pyaudio.PyAudio()
        self._stream = self._audio.open(
            format=pyaudio.paInt16, channels=1, rate=SAMPLE_RATE, output=True,
            output_device_index=self._device_index,
        )
        return self

    def play(self, samples: np.ndarray) -> None:
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
        self._stream.write(pcm.tobytes())

    def __exit__(self, *_exc):
        self._stream.stop_stream()
        self._stream.close()
        self._audio.terminate()
