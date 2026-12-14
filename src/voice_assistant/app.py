"""Sura command line for real-time local LLM speech."""

from __future__ import annotations

import argparse
import json
import queue
import threading
from pathlib import Path
from typing import Iterator

from .config import ConfigError, load_config, validate_config
from .llm import CancellationToken, LLMError, discover
from .speech import AudioOutput, QwenSpeech, sentence_fragments


def concurrent_chunks(client, prompt: str,
                      cancellation: CancellationToken | None = None) -> Iterator[str]:
    """Read the LLM while synthesis consumes earlier sentence fragments."""
    chunks: queue.Queue[object] = queue.Queue(maxsize=16)
    finished = object()
    cancellation = cancellation or CancellationToken()

    def offer(item: object) -> bool:
        while not cancellation.cancelled:
            try:
                chunks.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def produce() -> None:
        try:
            for chunk in client.stream(prompt, cancellation):
                if not offer(chunk):
                    return
        except Exception as exc:
            offer(exc)
        finally:
            offer(finished)

    producer = threading.Thread(target=produce, name="sura-llm-stream", daemon=True)
    producer.start()
    try:
        while True:
            item = chunks.get()
            if item is finished:
                return
            if isinstance(item, Exception):
                raise item
            yield str(item)
    finally:
        cancellation.cancel()
        producer.join(timeout=1.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sura: real-time speech from local LLMs using CPU Qwen TTS"
    )
    parser.add_argument("prompt", nargs="?", default="Say hello in one short sentence.")
    parser.add_argument("--config", type=Path, help="optional TOML configuration file (or SURA_CONFIG)")
    parser.add_argument("--llm-base-url")
    parser.add_argument("--llm-model")
    parser.add_argument("--llm-provider", choices=("auto", "llama.cpp", "ollama"))
    parser.add_argument("--tts-runtime", choices=("qwen-cpu",))
    parser.add_argument("--talker", type=Path)
    parser.add_argument("--codec", type=Path)
    parser.add_argument("--voice", type=Path)
    parser.add_argument("--voice-text")
    parser.add_argument("--language")
    parser.add_argument("--cpu-threads", type=int)
    parser.add_argument("--audio-device-index", type=int)
    parser.add_argument("--show-config", action="store_true",
                        help="print effective configuration without starting the models")
    args = parser.parse_args(argv)

    overrides = {
        "llm_base_url": args.llm_base_url,
        "llm_model": args.llm_model,
        "llm_provider": args.llm_provider,
        "tts_runtime": args.tts_runtime,
        "talker_gguf": args.talker,
        "codec_gguf": args.codec,
        "voice_reference_wav": args.voice,
        "voice_reference_text": args.voice_text,
        "language": args.language,
        "cpu_threads": args.cpu_threads,
        "audio_device_index": args.audio_device_index,
    }
    try:
        config = load_config(config_path=args.config, overrides=overrides)
        if args.show_config:
            print(json.dumps(config.public_dict(), indent=2))
            return 0
        validate_config(config, require_runtime_paths=True)
    except ConfigError as exc:
        parser.error(str(exc))

    try:
        client = discover(config.llm_base_url, config.llm_model, config.llm_provider)
    except LLMError as exc:
        parser.error(str(exc))
    print(f"Sura connected to {client.provider} at {client.base_url} (model: {client.model})")
    tts = QwenSpeech(config.talker_gguf, config.codec_gguf, config.voice_reference_wav,
                     reference_text=config.voice_reference_text, language=config.language,
                     cpu_threads=config.cpu_threads)
    cancellation = CancellationToken()
    try:
        with AudioOutput(device_index=config.audio_device_index) as output:
            text_chunks = concurrent_chunks(client, args.prompt, cancellation)
            for sentence in sentence_fragments(text_chunks):
                print(sentence, flush=True)
                for frame in tts.stream(sentence):
                    output.play(frame)
    finally:
        cancellation.cancel()
        tts.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
