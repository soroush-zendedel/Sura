"""Sura command line for the streaming CPU Qwen TTS server and one-shot use."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import AppConfig, ConfigError, load_config, validate_config


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "setup":
        return _setup(arguments[1:])

    parser = argparse.ArgumentParser(
        description="Run Sura's CPU Qwen TTS server or synthesize text to a WAV file"
    )
    parser.add_argument("text_or_file", nargs="?",
                        help="text to synthesize, or a path to a UTF-8 .txt file")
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
    parser.add_argument("--output", type=Path, help="output WAV path for one-shot synthesis")
    parser.add_argument("--show-config", action="store_true",
                        help="print effective settings without loading models")
    args = parser.parse_args(arguments)

    if args.output is not None and args.text_or_file is None:
        parser.error("--output can only be used with text or a .txt input file")

    try:
        config = _load(args)
        if args.show_config:
            print(json.dumps(config.public_dict(), indent=2))
            return 0
        config = _complete_runtime_config(config)
        validate_config(config, require_runtime_paths=True)
    except KeyboardInterrupt:
        print("Sura setup cancelled.", file=sys.stderr)
        return 130
    except ConfigError as exc:
        parser.error(str(exc))

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if args.text_or_file is not None:
            return _synthesize_once(config, args.text_or_file, args.output, parser)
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
    }
    return load_config(config_path=args.config, overrides=overrides)


def _complete_runtime_config(config: AppConfig) -> AppConfig:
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
        names = ", ".join(name for _, name in missing)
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
    print("Tip: run 'sura setup' to save these paths for future runs.", file=sys.stderr)
    return AppConfig(
        host=config.host,
        port=config.port,
        talker_gguf=values["talker_gguf"],
        codec_gguf=values["codec_gguf"],
        voice_reference_wav=values["voice_reference_wav"],
        voice_reference_text=config.voice_reference_text,
        language=config.language,
        cpu_threads=config.cpu_threads,
    )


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
        "",
    ))
    destination.write_text("\n".join(lines), encoding="utf-8")


def _synthesize_once(config: AppConfig, text_or_file: str, output: Path | None,
                     parser: argparse.ArgumentParser) -> int:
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
    if not text.strip():
        parser.error("input text is empty")
    if output is not None and output.suffix.lower() != ".wav":
        parser.error("--output path must use the .wav extension")

    from .speech import QwenSpeech, WavWriter, sentence_fragments

    writer = None
    speech = None
    try:
        speech = QwenSpeech(
            config.talker_gguf,
            config.codec_gguf,
            config.voice_reference_wav,
            reference_text=config.voice_reference_text,
            language=config.language,
            cpu_threads=config.cpu_threads,
        )
        writer = WavWriter(output_path=output)
        for sentence in sentence_fragments(iter((text,))):
            for frame in speech.stream(sentence):
                writer.write(frame)
        writer.close()
        print(writer.path)
        return 0
    except Exception:
        if writer is not None:
            writer.discard()
        raise
    finally:
        if speech is not None:
            speech.close()


if __name__ == "__main__":
    raise SystemExit(main())
