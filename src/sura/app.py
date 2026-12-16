"""Sura command line for the streaming CPU Qwen TTS server and one-shot use."""

from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import datetime, timezone
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from .config import AppConfig, ConfigError, SUPPORTED_EMOTION_IDS, load_config, validate_config

RECOMMENDED_QWEN_MODEL = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
RECOMMENDED_QWEN_QUANT = "Q4_K_M"
RECOMMENDED_QWEN_REPO = "Serveurperso/Qwen3-TTS-GGUF"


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
    parser.add_argument("--background", action="store_true",
                        help="start the WebSocket server in the background")
    parser.add_argument("--stop", action="store_true",
                        help="stop the background server started from this directory")
    parser.add_argument("--status", action="store_true",
                        help="show background server status and recent log output")
    parser.add_argument("--clean-cache", action="store_true",
                        help="remove Sura's cached persona voice conditioning (not model files)")
    parser.add_argument("--cache", action="store_true",
                        help="load the configured personas and create missing .spk/.rvq cache files")
    parser.add_argument("--list-cache", action="store_true",
                        help="list cached persona .spk/.rvq profiles without loading models")
    parser.add_argument("--_background-child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--_batch-child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--_batch-job-id", help=argparse.SUPPRESS)
    parser.add_argument("--_batch-title", help=argparse.SUPPRESS)
    parser.add_argument("--_batch-output-path", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--talker", type=Path)
    parser.add_argument("--codec", type=Path)
    parser.add_argument("--voice", type=Path)
    parser.add_argument("--voice-text")
    parser.add_argument("--persona-id", help="configured persona ID (defaults to tts.default_persona_id)")
    parser.add_argument("--emotion-id", help="emotion ID (defaults to tts.default_emotion_id); missing persona recording falls back to the default neutral voice")
    parser.add_argument("--language")
    parser.add_argument("--cpu-threads", type=int)
    parser.add_argument("--cpu-codec-threads", type=int)
    parser.add_argument("--cpu-stream-frames", type=int)
    parser.add_argument("--segment-max-chars", type=int,
                        help="approximate maximum text characters per native synthesis call")
    parser.add_argument("--output", type=Path, help="output WAV path for one-shot synthesis")
    parser.add_argument("--no-save-audio", action="store_false", dest="save_audio", default=None,
                        help="do not save a WAV for this one-shot command")
    parser.add_argument("--no-save-text", action="store_false", dest="save_text", default=None,
                        help="do not save a transcript for this one-shot command")
    parser.add_argument("--batch", action="store_true",
                        help="wait for the full LLM answer, then synthesize it as one utterance")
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

    if sum((args.background, args.stop, args.status, args.clean_cache,
            args.cache, args.list_cache)) > 1:
        parser.error("choose only one server or cache action")

    if args.clean_cache:
        if one_shot_requested or arguments != ["--clean-cache"]:
            parser.error("--clean-cache must be used by itself: sura --clean-cache")
        from .speech import clean_voice_cache

        try:
            cache_dir, file_count, total_bytes = clean_voice_cache()
        except (OSError, RuntimeError) as exc:
            parser.error(str(exc))
        if file_count:
            print(f"Removed {file_count} cached voice files ({total_bytes} bytes) from {cache_dir}")
        else:
            print(f"Sura voice cache is already empty: {cache_dir}")
        return 0

    if args.list_cache:
        if one_shot_requested or arguments != ["--list-cache"]:
            parser.error("--list-cache must be used by itself: sura --list-cache")
        from .speech import list_voice_cache

        try:
            cache_dir, entries = list_voice_cache()
        except (OSError, RuntimeError) as exc:
            parser.error(str(exc))
        print(f"Sura voice-reference cache: {cache_dir}")
        if not entries:
            print("No cached voice profiles found.")
            return 0
        print(f"{'PERSONA':<16} {'EMOTION':<16} {'REFERENCE WAV':<54} CACHE KEY")
        for entry in entries:
            print(f"{entry['persona_id']:<16} {entry['emotion_id']:<16} "
                  f"{entry['reference_wav']:<54} {entry['cache_key']}")
        print(f"Total: {len(entries)} cached profile(s)")
        return 0

    if args.cache:
        allowed = {"cache", "config"}
        extra_options = [name for name, value in vars(args).items()
                         if name not in allowed and not name.startswith("_")
                         and value not in (None, False)]
        if one_shot_requested or extra_options:
            parser.error("--cache accepts only an optional --config path and must not be combined with synthesis options")

    if one_shot_requested and args.text_or_file is None:
        parser.error("provide text after 'say' or a prompt after 'ask'")
    if args.output is not None and args.text_or_file is None:
        parser.error("--output can only be used with text or a .txt input file")
    if args.batch and one_shot_mode != "ask":
        parser.error("--batch is available for LLM prompt mode, for example: sura 'prompt' --batch")
    if args.background and args.text_or_file is not None and not args.batch:
        parser.error("--background with a prompt requires --batch")

    try:
        config = _load(args)
        if args.show_config:
            print(json.dumps(config.public_dict(), indent=2))
            return 0
        if args.stop:
            return _stop_background_server()
        if args.status:
            return _background_status(config.host, config.port)
        config_path = _config_destination(args)
        if not config_path.is_file() and sys.stdin.isatty() and not args.show_config:
            print(f"No Sura config found at {config_path}.")
            print("Let's configure the required Qwen model files. Sura includes a default voice.\n")
        config = _complete_runtime_config(config, save_to=config_path)
        validate_config(config, require_runtime_paths=True)
        selected_emotion_id = (args.emotion_id if args.emotion_id is not None
                               else config.default_emotion_id)
        if args.text_or_file is None and not (args.stop or args.status or args.cache):
            server_persona_id = args.persona_id or config.default_persona_id
            if server_persona_id not in (config.personas or {}):
                parser.error(f"unknown persona: {server_persona_id}")
            if selected_emotion_id not in SUPPORTED_EMOTION_IDS:
                parser.error(f"unknown emotion: {selected_emotion_id}")
    except KeyboardInterrupt:
        print("Sura setup cancelled.", file=sys.stderr)
        return 130
    except ConfigError as exc:
        parser.error(str(exc))

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if args.cache:
            return _cache_persona_profiles(config)
        if args.text_or_file is not None:
            if args.batch and args.background and not args._batch_child:
                return _start_background_batch(arguments, config, args.text_or_file,
                                               args.output, args.save_audio, args.save_text)
            try:
                return _logged_synthesize(
                    config, args.text_or_file, args.output or args._batch_output_path, parser,
                    mode=one_shot_mode,
                    play_audio=not args.no_play and not args._batch_child,
                    save_audio=(args.save_audio if args.save_audio is not None
                                else config.save_audio or args.output is not None),
                    save_text=(args.save_text if args.save_text is not None else config.save_text),
                    batch=args.batch, preset_title=args._batch_title,
                    persona_id=args.persona_id or config.default_persona_id,
                    emotion_id=selected_emotion_id,
                )
            finally:
                if args._batch_child:
                    _remove_batch_pid(args._batch_job_id)
        if args.background and not args._background_child:
            return _start_background_server(arguments)

        from .service import run_server

        try:
            run_server(config,
                       default_persona_id=args.persona_id or config.default_persona_id,
                       default_emotion_id=selected_emotion_id)
        finally:
            if args._background_child:
                _remove_own_pid_file()
    except KeyboardInterrupt:
        print("Sura stopped.", file=sys.stderr)
        return 130
    except (ImportError, RuntimeError, OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


def _cache_persona_profiles(config: AppConfig) -> int:
    from .speech import QwenSpeech, quiet_native_output, voice_cache_dir

    personas = {persona: {emotion: (profile.reference_wav, profile.reference_text)
                          for emotion, profile in emotions.items()}
                for persona, emotions in (config.personas or {}).items()}
    speech = None
    try:
        with quiet_native_output():
            speech = QwenSpeech(
                config.talker_gguf,
                config.codec_gguf,
                # Cache the persona directory as declared, including a default
                # neutral WAV that a legacy single-reference override may shadow
                # during normal synthesis.
                None,
                voice_profiles={},
                personas=personas,
                default_persona_id=config.default_persona_id,
                language=config.language,
                cpu_threads=config.cpu_threads,
                cpu_codec_threads=config.cpu_codec_threads,
                cpu_stream_frames=config.cpu_stream_frames,
            )
    finally:
        if speech is not None:
            with quiet_native_output():
                speech.close()

    total = sum(len(emotions) for emotions in (config.personas or {}).values())
    if config.voice_profiles:
        total = max(total, len(config.voice_profiles))
    stats = speech.cache_stats
    print(f"Persona voice cache ready: {total} WAV profile(s) at {voice_cache_dir()}")
    print(f"Loaded: {stats['loaded']}  Created: {stats['created']}  Not cached: {stats['uncached']}")
    return 0


def _background_paths() -> tuple[Path, Path]:
    runtime_dir = Path.cwd() / ".sura-runtime"
    return runtime_dir / "sura.pid", runtime_dir / "sura.log"


def _batch_job_paths(job_id: str) -> tuple[Path, Path]:
    runtime_dir = Path.cwd() / ".sura-runtime"
    return runtime_dir / f"batch-{job_id}.pid", runtime_dir / f"batch-{job_id}.log"


def _start_background_batch(arguments: list[str], config: AppConfig, prompt: str,
                            requested_output: Path | None, save_audio_override: bool | None,
                            save_text_override: bool | None) -> int:
    job_id = uuid.uuid4().hex[:10]
    pid_path, log_path = _batch_job_paths(job_id)
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    title = None
    if requested_output is None:
        try:
            from .llm import LlmClient
            title = LlmClient(config).title(prompt)
        except Exception:
            pass
    save_audio = (save_audio_override if save_audio_override is not None
                  else config.save_audio or requested_output is not None)
    save_text = save_text_override if save_text_override is not None else config.save_text
    output_path = requested_output.expanduser().resolve() if requested_output else None
    if output_path is None and title:
        output_path = _title_output_path(title)
    if output_path is None and (save_audio or save_text):
        output_path = Path.cwd() / f"sura-{datetime.now().astimezone():%Y%m%d-%H%M%S}-{job_id}.wav"
    child_args = [arg for arg in arguments if arg != "--background"]
    child_args.extend(("--_batch-child", "--_batch-job-id", job_id, "--no-play"))
    if title:
        child_args.extend(("--_batch-title", title))
    if output_path:
        child_args.extend(("--_batch-output-path", str(output_path)))
    command = [sys.executable, "-c",
               "import sys; from sura.app import main; raise SystemExit(main(sys.argv[1:]))",
               *child_args]
    with log_path.open("ab") as log_file:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log_file,
                                 stderr=subprocess.STDOUT, start_new_session=True)
    pid_path.write_text(f"{child.pid}\n", encoding="ascii")
    print(f"Batch job {job_id} started (PID {child.pid}).")
    if save_audio and output_path:
        print(f"Audio file: {output_path}")
    if save_text and output_path:
        print(f"Text file: {output_path.with_suffix('.txt')}")
    if not title and requested_output is None:
        print("The title request failed; a timestamped output name will be used.")
    print(f"Progress and completed file names: {log_path}")
    print(f"Check progress with: tail -f {log_path}")
    return 0


def _remove_batch_pid(job_id: str | None) -> None:
    if not job_id:
        return
    pid_path, _ = _batch_job_paths(job_id)
    try:
        if int(pid_path.read_text(encoding="ascii").strip()) == os.getpid():
            pid_path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def _cli_log_path() -> Path:
    return Path.cwd() / ".sura-runtime" / "cli.jsonl"


def _append_cli_log(event: dict) -> None:
    path = _cli_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def _logged_synthesize(config: AppConfig, text_or_file: str, output: Path | None,
                       parser: argparse.ArgumentParser, *, mode: str,
                       play_audio: bool, save_audio: bool, save_text: bool,
                       batch: bool, preset_title: str | None = None,
                       persona_id: str | None = None, emotion_id: str = "neutral") -> int:
    run_id = uuid.uuid4().hex[:12]
    started = time.monotonic()
    common = {
        "run_id": run_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "provider": config.llm_provider if mode == "ask" else None,
        "model": config.llm_model if mode == "ask" else None,
        "playback": play_audio,
        "output_requested": str(output) if output else None,
        "save_audio": save_audio,
        "save_text": save_text,
        "batch": batch,
    }
    _append_cli_log({**common, "event": "started"})
    try:
        result = _synthesize_once(config, text_or_file, output, parser,
                                  mode=mode, play_audio=play_audio,
                                  save_audio=save_audio, save_text=save_text, batch=batch,
                                  preset_title=preset_title,
                                  persona_id=persona_id, emotion_id=emotion_id)
    except Exception as exc:
        _append_cli_log({**common, "event": "failed", "elapsed_seconds": round(time.monotonic() - started, 3),
                         "error_type": type(exc).__name__})
        raise
    _append_cli_log({**common, "event": "finished", "elapsed_seconds": round(time.monotonic() - started, 3),
                     "result": "success" if result == 0 else "failed"})
    return result


def _remove_own_pid_file() -> None:
    pid_path, _ = _background_paths()
    try:
        if int(pid_path.read_text(encoding="ascii").strip()) == os.getpid():
            pid_path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def _start_background_server(arguments: list[str]) -> int:
    pid_path, log_path = _background_paths()
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    if pid_path.exists():
        try:
            old_pid = int(pid_path.read_text(encoding="ascii").strip())
            os.kill(old_pid, 0)
        except ProcessLookupError:
            pid_path.unlink(missing_ok=True)
        except (ValueError, PermissionError, OSError) as exc:
            raise RuntimeError(f"cannot verify existing Sura PID file {pid_path}: {exc}") from exc
        else:
            if not _is_sura_background_process(old_pid):
                raise RuntimeError(f"PID file {pid_path} points to a process that is not Sura")
            raise RuntimeError(f"Sura appears to be running with PID {old_pid}; use 'sura --stop'")

    child_args = [arg for arg in arguments if arg != "--background"]
    child_args.append("--_background-child")
    command = [sys.executable, "-c",
               "import sys; from sura.app import main; raise SystemExit(main(sys.argv[1:]))",
               *child_args]
    with log_path.open("ab") as log_file:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log_file,
                                 stderr=subprocess.STDOUT, start_new_session=True)
    pid_path.write_text(f"{child.pid}\n", encoding="ascii")
    print(f"Sura starting in background (PID {child.pid}).")
    print(f"Log: {log_path}\nPID file: {pid_path}")
    return 0


def _stop_background_server() -> int:
    pid_path, _ = _background_paths()
    if not pid_path.exists():
        print("No Sura PID file found in this directory.", file=sys.stderr)
        return 1
    try:
        pid = int(pid_path.read_text(encoding="ascii").strip())
        os.kill(pid, 0)
    except ProcessLookupError:
        pid_path.unlink(missing_ok=True)
        print("Removed stale Sura PID file.")
        return 0
    except (ValueError, PermissionError, OSError) as exc:
        raise RuntimeError(f"cannot verify Sura PID file {pid_path}: {exc}") from exc
    if not _is_sura_background_process(pid):
        raise RuntimeError(f"PID file {pid_path} points to a process that is not Sura; refusing to stop it")
    os.kill(pid, 15)
    import time
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pid_path.unlink(missing_ok=True)
            print(f"Stopped Sura (PID {pid}).")
            return 0
        time.sleep(0.1)
    raise RuntimeError(f"Sura (PID {pid}) did not stop within 10 seconds")


def _background_status(host: str, port: int) -> int:
    pid_path, log_path = _background_paths()
    pid = None
    if pid_path.exists():
        try:
            candidate = int(pid_path.read_text(encoding="ascii").strip())
            os.kill(candidate, 0)
            if _is_sura_background_process(candidate):
                pid = candidate
        except (ValueError, ProcessLookupError, PermissionError, OSError):
            pass
    if pid is None:
        print("Sura background server: not running")
    else:
        print(f"Sura background server: running (PID {pid})")
        print(f"WebSocket: ws://{host}:{port}/v1/stream")
    print(f"PID file: {pid_path}")
    print(f"Background server log: {log_path}")
    if log_path.is_file():
        print("Recent background server output (last 20 lines):")
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in lines[-20:]:
                print(line)
        except OSError as exc:
            print(f"(could not read log: {exc})")
    else:
        print("(log file has not been created yet)")
    cli_log = _cli_log_path()
    print(f"One-shot run history: {cli_log}")
    if cli_log.is_file():
        print("Recent one-shot run events (last 5):")
        try:
            for line in cli_log.read_text(encoding="utf-8", errors="replace").splitlines()[-5:]:
                print(line)
        except OSError as exc:
            print(f"(could not read run history: {exc})")
    return 0 if pid is not None else 1


def _is_sura_background_process(pid: int) -> bool:
    try:
        command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
    except OSError:
        return False
    return b"sura.app" in command and b"--_background-child" in command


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
        "segment_max_chars": args.segment_max_chars,
        "save_audio": args.save_audio,
        "save_text": args.save_text,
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


def _resolve_recommended_gguf_pair(*, local_files_only: bool) -> tuple[Path, Path]:
    """Use the GGUF resolver shipped with Sura's native CPU runtime."""
    from qwentts_cpp_cpu.models import resolve_gguf_paths

    talker, codec = resolve_gguf_paths(
        RECOMMENDED_QWEN_MODEL,
        quant=RECOMMENDED_QWEN_QUANT,
        repo_id=RECOMMENDED_QWEN_REPO,
        local_files_only=local_files_only,
    )
    return Path(talker), Path(codec)


def _complete_runtime_config(config: AppConfig, *, save_to: Path | None = None) -> AppConfig:
    required = [
        ("Qwen talker GGUF path (QWEN_TALKER_GGUF)", "talker_gguf", config.talker_gguf,
         "Main speech model file, usually named qwen-talker-*.gguf"),
        ("Qwen codec GGUF path (QWEN_CODEC_GGUF)", "codec_gguf", config.codec_gguf,
         "Speech tokenizer/codec file, usually named qwen-tokenizer-*.gguf"),
    ]
    if not config.personas and not config.voice_profiles:
        required.append(("voice reference WAV path (VOICE_REFERENCE_WAV)",
         "voice_reference_wav", config.voice_reference_wav,
         "A short WAV recording of the voice Sura should imitate"))
    missing = []
    hints = {}
    examples = {
        "talker_gguf": "/path/to/qwen-talker.gguf",
        "codec_gguf": "/path/to/qwen-tokenizer.gguf",
        "voice_reference_wav": "/path/to/voice-reference.wav",
    }
    for label, name, value, hint in required:
        hints[name] = hint
        invalid = value is not None and not value.is_file()
        if value is not None and name in ("talker_gguf", "codec_gguf"):
            invalid = invalid or value.suffix.lower() != ".gguf"
        if value is not None and name == "voice_reference_wav":
            invalid = invalid or value.suffix.lower() != ".wav"
        if value is None or invalid:
            missing.append((label, name))
    if not missing:
        return config

    values = {
        "talker_gguf": config.talker_gguf,
        "codec_gguf": config.codec_gguf,
        "voice_reference_wav": config.voice_reference_wav,
    }
    missing_model_names = {name for _, name in missing
                           if name in ("talker_gguf", "codec_gguf")}
    if missing_model_names == {"talker_gguf", "codec_gguf"}:
        model_pair = None
        try:
            model_pair = _resolve_recommended_gguf_pair(local_files_only=True)
        except Exception:
            # The normal first-run prompt below offers to fetch it if needed.
            pass
        if model_pair is not None:
            print(f"Using cached {RECOMMENDED_QWEN_MODEL} ({RECOMMENDED_QWEN_QUANT}).")
        elif sys.stdin.isatty():
            print(f"Sura can download {RECOMMENDED_QWEN_MODEL} ({RECOMMENDED_QWEN_QUANT})")
            print(f"from Hugging Face repository {RECOMMENDED_QWEN_REPO}.")
            print("The files total about 884 MB and are stored in the Hugging Face cache.")
            answer = input("Download the model now? [y/N] ").strip().lower()
            if answer in {"y", "yes"}:
                try:
                    model_pair = _resolve_recommended_gguf_pair(local_files_only=False)
                    print("Qwen model download completed.")
                except Exception as exc:
                    print(f"Model download failed ({exc}). Enter local GGUF paths instead.",
                          file=sys.stderr)
        if model_pair is not None:
            values["talker_gguf"], values["codec_gguf"] = model_pair
            missing = [(label, name) for label, name in missing
                       if name not in ("talker_gguf", "codec_gguf")]

    if missing and not sys.stdin.isatty():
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

    for label, name in missing:
        print(f"{label}\n  {hints[name]}\n  Example: {examples[name]}")
        while True:
            answer = input("  File path: ").strip()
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
        voice_profiles=config.voice_profiles,
        personas_dir=config.personas_dir,
        personas=config.personas,
        default_persona_id=config.default_persona_id,
        default_emotion_id=config.default_emotion_id,
        language=config.language,
        cpu_threads=config.cpu_threads,
        cpu_codec_threads=config.cpu_codec_threads,
        cpu_stream_frames=config.cpu_stream_frames,
        segment_max_chars=config.segment_max_chars,
        paragraph_based=config.paragraph_based,
        paragraph_max_chars=config.paragraph_max_chars,
        batch_cpu_threads=config.batch_cpu_threads,
        batch_cpu_codec_threads=config.batch_cpu_codec_threads,
        batch_cpu_stream_frames=config.batch_cpu_stream_frames,
        save_audio=config.save_audio,
        save_text=config.save_text,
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
    ):
        lines.append(f"{key} = {json.dumps(str(Path(value).resolve()))}")
    if config.personas_dir is not None:
        lines.extend((
            f"personas_dir = {json.dumps(str(config.personas_dir.resolve()))}",
        ))
    elif config.voice_reference_wav is not None:
        lines.extend((
            f"voice_reference_wav = {json.dumps(str(Path(config.voice_reference_wav).resolve()))}",
            f"voice_reference_text = {json.dumps(config.voice_reference_text)}",
        ))
    lines.append(f"default_persona_id = {json.dumps(config.default_persona_id)}")
    lines.append(f"default_emotion_id = {json.dumps(config.default_emotion_id)}")
    lines.extend((
        f"language = {json.dumps(config.language)}",
        f"cpu_threads = {config.cpu_threads}",
        f"cpu_codec_threads = {config.cpu_codec_threads}",
        f"cpu_stream_frames = {config.cpu_stream_frames}",
        f"segment_max_chars = {config.segment_max_chars}",
        f"paragraph_based = {str(config.paragraph_based).lower()}",
        f"paragraph_max_chars = {config.paragraph_max_chars}",
        f"save_audio = {str(config.save_audio).lower()}",
        f"save_text = {str(config.save_text).lower()}",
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
    if any(value is not None for value in (config.batch_cpu_threads,
                                           config.batch_cpu_codec_threads,
                                           config.batch_cpu_stream_frames)):
        lines.extend(("", "[tts.batch]"))
        for key, value in (("cpu_threads", config.batch_cpu_threads),
                           ("cpu_codec_threads", config.batch_cpu_codec_threads),
                           ("cpu_stream_frames", config.batch_cpu_stream_frames)):
            if value is not None:
                lines.append(f"{key} = {value}")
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
                     play_audio: bool = True, save_audio: bool = True,
                     save_text: bool = True, batch: bool = False,
                     preset_title: str | None = None,
                     persona_id: str | None = None, emotion_id: str = "neutral") -> int:
    persona_id = persona_id or config.default_persona_id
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
    if emotion_id not in SUPPORTED_EMOTION_IDS:
        parser.error(f"unknown emotion: {emotion_id}")
    if output is not None and output.suffix.lower() != ".wav":
        parser.error("--output path must use the .wav extension")

    import numpy as np

    from .speech import (AudioPlayer, QwenSpeech, WavWriter, paragraph_fragments,
                         quiet_native_output, sentence_fragments)

    writer = None
    speech = None
    player = AudioPlayer() if play_audio and not batch else None
    sample_count = 0
    generated_title = preset_title
    spoken_text: list[str] = []
    try:
        synthesis_config = config
        if batch:
            synthesis_config = replace(
                config,
                cpu_threads=(config.batch_cpu_threads if config.batch_cpu_threads is not None
                             else config.cpu_threads),
                cpu_codec_threads=(config.batch_cpu_codec_threads
                                   if config.batch_cpu_codec_threads is not None
                                   else config.cpu_codec_threads),
                cpu_stream_frames=(config.batch_cpu_stream_frames
                                   if config.batch_cpu_stream_frames is not None
                                   else config.cpu_stream_frames),
            )
        if mode == "ask":
            from .llm import LlmClient

            llm = LlmClient(config)
            try:
                generated_title = generated_title or llm.title(text_or_file)
            except Exception as exc:
                print(f"Could not generate audio title ({type(exc).__name__}); using timestamp name.",
                      file=sys.stderr)
            chunks = _queued_llm_chunks(llm, text_or_file)
            if batch:
                print("Waiting for the complete LLM response...", file=sys.stderr)
                full_response = "".join(chunks)
                print("\nLLM response ready. Generating audio:", file=sys.stderr)
                print(f"\n{full_response.strip()}\n", flush=True)
                chunks = iter((full_response,))
        with quiet_native_output():
            profiles = {key: (value.reference_wav, value.reference_text)
                        for key, value in (config.voice_profiles or {}).items()}
            speech = QwenSpeech(
                config.talker_gguf,
                config.codec_gguf,
                config.voice_reference_wav,
                reference_text=config.voice_reference_text,
                voice_profiles=profiles,
                personas={persona: {emotion: (profile.reference_wav, profile.reference_text)
                                    for emotion, profile in emotions.items()}
                          for persona, emotions in (config.personas or {}).items()},
                default_persona_id=config.default_persona_id,
                language=config.language,
                cpu_threads=synthesis_config.cpu_threads,
                cpu_codec_threads=synthesis_config.cpu_codec_threads,
                cpu_stream_frames=synthesis_config.cpu_stream_frames,
            )
        output_path = output if output is not None else (
            _title_output_path(generated_title) if generated_title else None
        )
        if save_audio:
            writer = WavWriter(output_path=output_path)
        if mode == "say":
            spoken_text.append(text)
            chunks = iter((text,))
        else:
            chunks = _capture_text(chunks, spoken_text)
        received_text = False
        sentence_count = 0
        display_stream = mode == "ask" and not batch
        if config.paragraph_based:
            segments = paragraph_fragments(_show_chunks(chunks, enabled=display_stream),
                                           max_chars=config.paragraph_max_chars)
        elif batch:
            segments = chunks
        else:
            segments = sentence_fragments(_show_chunks(chunks, enabled=display_stream),
                                          max_chars=config.segment_max_chars)
        frame_count = 0
        for sentence in segments:
            received_text = True
            if sentence_count and not config.paragraph_based:
                pause = np.zeros(round(0.22 * 24_000), dtype=np.float32)
                if writer is not None:
                    writer.write(pause)
                sample_count += len(pause)
                if player is not None:
                    player.write(pause)
            if persona_id not in speech.persona_ids:
                parser.error(f"unknown persona: {persona_id}")
            with quiet_native_output():
                for frame in speech.stream(sentence, persona_id=persona_id, emotion_id=emotion_id):
                    if writer is not None:
                        writer.write(frame)
                    sample_count += len(frame)
                    frame_count += 1
                    if player is not None:
                        player.write(frame)
                    elif batch and frame_count % 10 == 0:
                        print(f"\rGenerated {frame_count} audio frames...", end="", file=sys.stderr,
                              flush=True)
            sentence_count += 1
        if not received_text:
            raise RuntimeError("LLM returned no speech text")
        if writer is not None:
            writer.close()
        if batch and play_audio and writer is not None:
            player_error = _play_wav_file(writer.path)
            if player_error:
                print(f"Audio playback unavailable: {player_error}", file=sys.stderr)
        transcript_path = None
        if save_text:
            transcript_path = _transcript_path(writer.path if writer is not None else output_path)
            _write_text_atomically(transcript_path, "".join(spoken_text).strip() + "\n")
        playback_error = player.close() if player is not None else None
        if mode == "ask":
            print()
        if batch:
            print(f"\rGenerated complete audio: {frame_count} frames.          ",
                  file=sys.stderr)
        if playback_error:
            print(f"Audio playback unavailable: {playback_error}", file=sys.stderr)
        duration = sample_count / 24_000
        if batch:
            print("Batch complete.")
            if writer is not None:
                print(f"Play audio: {writer.path} ({duration:.1f} seconds)")
            if transcript_path is not None:
                print(f"Transcript: {transcript_path}")
            if writer is None and transcript_path is None:
                print("No output files were saved (saving is disabled).")
        elif writer is not None:
            print(f"Saved audio: {writer.path} ({duration:.1f} seconds)")
        if transcript_path is not None and not batch:
            print(f"Saved text: {transcript_path}")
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


def _title_output_path(title: str) -> Path | None:
    normalized = title.encode("ascii", "ignore").decode("ascii").lower()
    words = re.findall(r"[a-z0-9]+", normalized)
    slug = ""
    for word in words[:6]:
        candidate = f"{slug}-{word}" if slug else word
        if len(candidate) > 64:
            break
        slug = candidate
    if not slug:
        return None
    candidate = Path.cwd() / f"{slug}.wav"
    suffix = 2
    while candidate.exists() or candidate.with_suffix(".txt").exists():
        candidate = Path.cwd() / f"{slug}-{suffix}.wav"
        suffix += 1
    return candidate


def _transcript_path(audio_path: Path | None) -> Path:
    if audio_path is not None:
        candidate = audio_path.with_suffix(".txt")
    else:
        candidate = Path.cwd() / f"sura-{datetime.now().astimezone():%Y%m%d-%H%M%S}.txt"
    base = candidate.stem
    suffix = 2
    while candidate.exists():
        candidate = candidate.with_name(f"{base}-{suffix}.txt")
        suffix += 1
    return candidate


def _write_text_atomically(path: Path, text: str) -> None:
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".pending",
                                             dir=path.parent)
    pending = Path(temp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            target.write(text)
            target.flush()
            os.fsync(target.fileno())
        os.link(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def _capture_text(chunks, collected: list[str]):
    for chunk in chunks:
        collected.append(chunk)
        yield chunk


def _play_wav_file(path: Path) -> str | None:
    executable = shutil.which("ffplay")
    if executable is None:
        return "ffplay is not installed"
    try:
        result = subprocess.run([executable, "-nodisp", "-autoexit", "-loglevel", "error",
                                 str(path)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                check=False, text=True)
    except OSError as exc:
        return str(exc)
    if result.returncode:
        return result.stderr.strip() or f"ffplay exited with status {result.returncode}"
    return None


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
