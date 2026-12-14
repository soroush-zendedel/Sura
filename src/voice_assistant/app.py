"""Command-line local LLM to CPU Qwen voice assistant."""

from __future__ import annotations

import argparse
import os
import queue
import threading
from pathlib import Path
from typing import Iterator

from .llm import discover
from .speech import AudioOutput, QwenSpeech, sentence_fragments


def concurrent_chunks(client, prompt: str) -> Iterator[str]:
    """Read the LLM while synthesis consumes earlier sentence fragments."""
    chunks: queue.Queue[object] = queue.Queue(maxsize=16)
    finished = object()

    def produce() -> None:
        try:
            for chunk in client.stream(prompt):
                chunks.put(chunk)
        except Exception as exc:
            chunks.put(exc)
        finally:
            chunks.put(finished)

    threading.Thread(target=produce, name="llm-stream", daemon=True).start()
    while True:
        item = chunks.get()
        if item is finished:
            return
        if isinstance(item, Exception):
            raise item
        yield str(item)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stream a local LLM response to CPU Qwen TTS")
    parser.add_argument("prompt", nargs="?", default="Say hello in one short sentence.")
    parser.add_argument("--llm-base-url", default=os.getenv("LLM_BASE_URL"))
    parser.add_argument("--llm-model", default=os.getenv("LLM_MODEL"))
    parser.add_argument("--talker", type=Path, default=os.getenv("QWEN_TALKER_GGUF"))
    parser.add_argument("--codec", type=Path, default=os.getenv("QWEN_CODEC_GGUF"))
    parser.add_argument("--voice", type=Path, default=os.getenv("VOICE_REFERENCE_WAV"))
    parser.add_argument("--voice-text", default=os.getenv("VOICE_REFERENCE_TEXT", ""))
    parser.add_argument("--language", default=os.getenv("VOICE_LANGUAGE", "english"))
    parser.add_argument("--cpu-threads", type=int, default=int(os.getenv("QWEN_CPU_THREADS", "0")))
    args = parser.parse_args(argv)

    missing = [name for name, value in (("--talker / QWEN_TALKER_GGUF", args.talker),
                                         ("--codec / QWEN_CODEC_GGUF", args.codec),
                                         ("--voice / VOICE_REFERENCE_WAV", args.voice)) if not value]
    if missing:
        parser.error("required configuration missing: " + ", ".join(missing))

    client = discover(args.llm_base_url, args.llm_model)
    print(f"Using {client.provider} at {client.base_url} (model: {client.model})")
    tts = QwenSpeech(args.talker, args.codec, args.voice,
                     reference_text=args.voice_text, language=args.language,
                     cpu_threads=args.cpu_threads)
    try:
        with AudioOutput() as output:
            text_chunks = concurrent_chunks(client, args.prompt)
            for sentence in sentence_fragments(text_chunks):
                print(sentence, flush=True)
                for frame in tts.stream(sentence):
                    output.play(frame)
    finally:
        tts.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
