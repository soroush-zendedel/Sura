"""Sura command line for the streaming CPU Qwen TTS server."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import ConfigError, load_config, validate_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sura waits for streamed text and returns real-time Qwen audio"
    )
    parser.add_argument("--config", type=Path, help="optional TOML config file (or SURA_CONFIG)")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    parser.add_argument("--talker", type=Path)
    parser.add_argument("--codec", type=Path)
    parser.add_argument("--voice", type=Path)
    parser.add_argument("--voice-text")
    parser.add_argument("--language")
    parser.add_argument("--cpu-threads", type=int)
    parser.add_argument("--show-config", action="store_true",
                        help="print effective settings without loading models")
    args = parser.parse_args(argv)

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
    try:
        config = load_config(config_path=args.config, overrides=overrides)
        if args.show_config:
            print(json.dumps(config.public_dict(), indent=2))
            return 0
        validate_config(config, require_runtime_paths=True)
    except ConfigError as exc:
        parser.error(str(exc))

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        from .service import run_server

        run_server(config)
    except KeyboardInterrupt:
        print("Sura stopped.", file=sys.stderr)
        return 130
    except (ImportError, RuntimeError, OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
