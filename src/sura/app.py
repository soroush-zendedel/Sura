"""Sura command line for the streaming CPU Qwen TTS server and one-shot use."""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import sys
import threading
from pathlib import Path

from .config import AppConfig, ConfigError, load_config, validate_config


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "setup":
        return _setup(arguments[1:])
    one_shot_mode = "ask"
    one_shot_requested = False
    if arguments and arguments[0] == "say":
        one_shot_requested = True
        one_shot_mode = "say"
        arguments = arguments[1:]
    elif arguments and arguments[0] == "ask":
        one_shot_requested = True
        arguments = arguments[1:]

    parser = argparse.ArgumentParser(
        prog="sura",
        description=("Run Sura's WebSocket TTS server; ask a configured LLM and speak its "
                     "response; or use 'sura say TEXT' for direct speech"),
        epilog=("Examples:\n"
                "  sura                         Start the WebSocket server\n"
                "  sura 'Explain Docker'        Ask the configured LLM and speak its answer\n"
                "  sura say 'Hello there'       Speak supplied text directly\n"
                "  sura say speech.txt         Speak text from a UTF-8 file\n"
                "Configure an LLM explicitly in sura.toml or with SURA_LLM_* variables."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("text_or_file", nargs="?",
                        help="LLM prompt, or text/.txt file after the 'say' command")
    parser.add_argument("--config", type=Path,
                        help="TOML config (default: ./sura.toml if present, or SURA_CONFIG)")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    parser.add_argument("--talker", type=Path)
    parser.add_argument("--codec", type=Path)
    parser.add_argument("--voice", type=Path)
    parser.add_argument("--voice-text")
    parser.add_argument("--language")
    parser.add_argument("--cpu-threads", type=int)
    parser.add_argument("--cpu-codec-threads", type=int)
    parser.add_argument("--cpu-stream-frames", type=int)
    parser.add_argument("--output", type=Path, help="output WAV path for one-shot synthesis")
    parser.add_argument("--no-play", action="store_true",
                        help="save the WAV without playing it through the system audio output")
    parser.add_argument("--llm-provider", choices=("llama_cpp", "ollama"),
                        help="explicit LLM adapter; Sura does not scan for providers")
    parser.add_argument("--llm-url", help="configured llama.cpp or Ollama server base URL")
    parser.add_argument("--llm-model", help="model name served by the configured endpoint")
    parser.add_argument("--llm-instructions", help="extra instructions for spoken response style")
    parser.add_argument("--show-config", action="store_true",
                        help="print effective settings without loading models")
    args = parser.parse_args(arguments)

    if one_shot_requested and args.text_or_file is None:
        parser.error("provide text after 'say' or a prompt after 'ask'")
    if args.output is not None and args.text_or_file is None:
        parser.error("--output can only be used with text or a .txt input file")

    try:
        config = _load(args)
        if args.show_config:
            print(json.dumps(config.public_dict(), indent=2))
            return 0
        config = _complete_runtime_config(config, save_to=_config_destination(args))
        validate_config(config, require_runtime_paths=True)
    except KeyboardInterrupt:
        print("Sura setup cancelled.", file=sys.stderr)
        return 130
    except ConfigError as exc:
        parser.error(str(exc))

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if args.text_or_file is not None:
            return _synthesize_once(config, args.text_or_file, args.output, parser,
                                    mode=one_shot_mode, play_audio=not args.no_play)
        from .service import run_server

        run_server(config)
    except KeyboardInterrupt:
        print("Sura stopped.", file=sys.stderr)
        return 130
    except (ImportError, RuntimeError, OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


def _load(args: argparse.Namespace) -> AppConfig:
    overrides = {
        "host": args.host,
        "port": args.port,
        "talker_gguf": args.talker,
        "codec_gguf": args.codec,
        "voice_reference_wav": args.voice,
        "voice_reference_text": args.voice_text,
        "language": args.language,
        "cpu_threads": args.cpu_threads,
        "cpu_codec_threads": args.cpu_codec_threads,
        "cpu_stream_frames": args.cpu_stream_frames,
        "llm_provider": args.llm_provider,
        "llm_base_url": args.llm_url,
        "llm_model": args.llm_model,
        "llm_api_key": None,
        "llm_instructions": args.llm_instructions,
    }
    return load_config(config_path=args.config, overrides=overrides)


def _config_destination(args: argparse.Namespace) -> Path:
    if args.config is not None:
        return args.config
    configured = os.environ.get("SURA_CONFIG")
    return Path(configured).expanduser() if configured else Path.cwd() / "sura.toml"


def _complete_runtime_config(config: AppConfig, *, save_to: Path | None = None) -> AppConfig:
    required = (
        ("Qwen talker GGUF path (QWEN_TALKER_GGUF)", "talker_gguf", config.talker_gguf),
        ("Qwen codec GGUF path (QWEN_CODEC_GGUF)", "codec_gguf", config.codec_gguf),
        ("voice reference WAV path (VOICE_REFERENCE_WAV)",
         "voice_reference_wav", config.voice_reference_wav),
    )
    missing = []
    for label, name, value in required:
        invalid = value is not None and not value.is_file()
        if value is not None and name in ("talker_gguf", "codec_gguf"):
            invalid = invalid or value.suffix.lower() != ".gguf"
        if value is not None and name == "voice_reference_wav":
            invalid = invalid or value.suffix.lower() != ".wav"
        if value is None or invalid:
            missing.append((label, name))
    if not missing:
        return config
    if not sys.stdin.isatty():
        env_names = {
            "talker_gguf": "QWEN_TALKER_GGUF",
            "codec_gguf": "QWEN_CODEC_GGUF",
            "voice_reference_wav": "VOICE_REFERENCE_WAV",
        }
        names = ", ".join(env_names[name] for _, name in missing)
        raise ConfigError(
            f"required Qwen settings are missing ({names}); set the matching environment "
            "variables, provide a TOML file, or run 'sura setup'"
        )

    values = {
        "talker_gguf": config.talker_gguf,
        "codec_gguf": config.codec_gguf,
        "voice_reference_wav": config.voice_reference_wav,
    }
    for label, name in missing:
        while True:
            answer = input(f"Enter {label}: ").strip()
            if not answer:
                print("A path is required.", file=sys.stderr)
                continue
            path = Path(answer).expanduser().resolve()
            if not path.is_file():
                print(f"File does not exist: {path}", file=sys.stderr)
                continue
            if name in ("talker_gguf", "codec_gguf") and path.suffix.lower() != ".gguf":
                print("Qwen model files must use the .gguf extension.", file=sys.stderr)
                continue
            values[name] = path
            break
    completed = AppConfig(
        host=config.host,
        port=config.port,
        talker_gguf=values["talker_gguf"],
        codec_gguf=values["codec_gguf"],
        voice_reference_wav=values["voice_reference_wav"],
        voice_reference_text=config.voice_reference_text,
        language=config.language,
        cpu_threads=config.cpu_threads,
        cpu_codec_threads=config.cpu_codec_threads,
        cpu_stream_frames=config.cpu_stream_frames,
        llm_provider=config.llm_provider,
        llm_base_url=config.llm_base_url,
        llm_model=config.llm_model,
        llm_api_key=config.llm_api_key,
        llm_instructions=config.llm_instructions,
    )
    if save_to is not None:
        _write_config(save_to, completed)
        print(f"Saved Qwen paths to {save_to}", file=sys.stderr)
    return completed


def _setup(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="sura setup", description="Save Sura's local Qwen settings")
    parser.add_argument("--config", type=Path, default=Path.cwd() / "sura.toml",
                        help="TOML file to write (default: ./sura.toml)")
    args = parser.parse_args(argv)
    try:
        base = load_config(config_path=args.config if args.config.is_file() else None)
        config = _complete_runtime_config(base)
        validate_config(config, require_runtime_paths=True)
        _write_config(args.config, config)
    except KeyboardInterrupt:
        print("Sura setup cancelled.", file=sys.stderr)
        return 130
    except (ConfigError, OSError) as exc:
        parser.error(str(exc))
    print(f"Saved Sura configuration to {args.config}")
    return 0


def _write_config(path: Path, config: AppConfig) -> None:
    destination = path.expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    lines = ["[server]", f"host = {json.dumps(config.host)}", f"port = {config.port}", "", "[tts]"]
    for key, value in (
        ("talker_gguf", config.talker_gguf),
        ("codec_gguf", config.codec_gguf),
        ("voice_reference_wav", config.voice_reference_wav),
    ):
        lines.append(f"{key} = {json.dumps(str(Path(value).resolve()))}")
    lines.extend((
        f"voice_reference_text = {json.dumps(config.voice_reference_text)}",
        f"language = {json.dumps(config.language)}",
        f"cpu_threads = {config.cpu_threads}",
        f"cpu_codec_threads = {config.cpu_codec_threads}",
        f"cpu_stream_frames = {config.cpu_stream_frames}",
    ))
    if any((config.llm_provider, config.llm_base_url, config.llm_model,
            config.llm_instructions)):
        lines.extend(("", "[llm]"))
        for key, value in (("provider", config.llm_provider),
                           ("base_url", config.llm_base_url),
                           ("model", config.llm_model),
                           ("instructions", config.llm_instructions or None)):
            if value is not None:
                lines.append(f"{key} = {json.dumps(value)}")
    lines.append("")
    descriptor = os.open(destination, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as target:
        if hasattr(os, "fchmod"):
            os.fchmod(target.fileno(), 0o600)
        else:
            os.chmod(destination, 0o600)
        target.write("\n".join(lines))


def _synthesize_once(config: AppConfig, text_or_file: str, output: Path | None,
                     parser: argparse.ArgumentParser, *, mode: str,
                     play_audio: bool = True) -> int:
    if mode == "say":
        source = Path(text_or_file).expanduser()
        if source.is_file():
            try:
                text = source.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                parser.error(f"cannot read text file {source}: {exc}")
        elif source.suffix.lower() == ".txt":
            parser.error(f"text file does not exist: {source}")
        else:
            text = text_or_file
        chunks = iter((text,))
    else:
        text = None
    if mode == "say" and not text.strip():
        parser.error("input text is empty")
    if mode == "ask" and not text_or_file.strip():
        parser.error("LLM prompt is empty")
    if output is not None and output.suffix.lower() != ".wav":
        parser.error("--output path must use the .wav extension")

    import numpy as np

    from .speech import AudioPlayer, QwenSpeech, WavWriter, quiet_native_output, sentence_fragments

    writer = None
    speech = None
    player = AudioPlayer() if play_audio else None
    sample_count = 0
    try:
        if mode == "ask":
            from .llm import LlmClient

            chunks = _queued_llm_chunks(LlmClient(config), text_or_file)
        with quiet_native_output():
            speech = QwenSpeech(
                config.talker_gguf,
                config.codec_gguf,
                config.voice_reference_wav,
                reference_text=config.voice_reference_text,
                language=config.language,
                cpu_threads=config.cpu_threads,
                cpu_codec_threads=config.cpu_codec_threads,
                cpu_stream_frames=config.cpu_stream_frames,
            )
        writer = WavWriter(output_path=output)
        received_text = False
        sentence_count = 0
        for sentence in sentence_fragments(_show_chunks(chunks, enabled=mode == "ask")):
            received_text = True
            if sentence_count:
                pause = np.zeros(round(0.22 * 24_000), dtype=np.float32)
                writer.write(pause)
                sample_count += len(pause)
                if player is not None:
                    player.write(pause)
            with quiet_native_output():
                for frame in speech.stream(sentence):
                    writer.write(frame)
                    sample_count += len(frame)
                    if player is not None:
                        player.write(frame)
            sentence_count += 1
        if not received_text:
            raise RuntimeError("LLM returned no speech text")
        writer.close()
        playback_error = player.close() if player is not None else None
        if mode == "ask":
            print()
        if playback_error:
            print(f"Audio playback unavailable: {playback_error}", file=sys.stderr)
        duration = sample_count / 24_000
        print(f"Saved audio: {writer.path} ({duration:.1f} seconds)")
        return 0
    except Exception:
        if writer is not None:
            writer.discard()
        raise
    finally:
        if player is not None:
            player.close()
        if speech is not None:
            with quiet_native_output():
                speech.close()


def _queued_llm_chunks(client, prompt: str):
    items: queue.Queue = queue.Queue(maxsize=32)
    cancelled = threading.Event()
    finished = object()

    def enqueue(item) -> bool:
        while not cancelled.is_set():
            try:
                items.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def produce() -> None:
        try:
            for chunk in client.stream(prompt):
                if not enqueue(chunk):
                    return
        except Exception as exc:
            enqueue(exc)
        finally:
            enqueue(finished)

    worker = threading.Thread(target=produce, name="sura-llm-stream", daemon=True)
    worker.start()
    try:
        while True:
            item = items.get()
            if item is finished:
                return
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        cancelled.set()
        worker.join(timeout=1)


def _show_chunks(chunks, *, enabled: bool):
    for chunk in chunks:
        if enabled:
            print(chunk, end="", flush=True)
        yield chunk


if __name__ == "__main__":
    raise SystemExit(main())
