"""Portable configuration for the Sura TTS server and CLI."""

from __future__ import annotations

import os
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Invalid or incomplete Sura configuration."""


@dataclass(frozen=True)
class AppConfig:
    host: str = "127.0.0.1"
    port: int = 3333
    talker_gguf: Path | None = None
    codec_gguf: Path | None = None
    voice_reference_wav: Path | None = None
    voice_reference_text: str = ""
    language: str = "english"
    cpu_threads: int = 6
    cpu_codec_threads: int = 6
    cpu_stream_frames: int = 4
    llm_provider: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_instructions: str = ""

    def public_dict(self) -> dict[str, Any]:
        values = asdict(self)
        for key in ("talker_gguf", "codec_gguf", "voice_reference_wav"):
            value = values[key]
            values[key] = str(value) if value is not None else None
        values["voice_reference_text"] = "<configured>" if self.voice_reference_text else ""
        values["llm_api_key"] = "<configured>" if self.llm_api_key else ""
        return values


_FIELDS = {
    "host": ("server", "host", "SURA_HOST", str, "127.0.0.1"),
    "port": ("server", "port", "SURA_PORT", int, 3333),
    "talker_gguf": ("tts", "talker_gguf", "QWEN_TALKER_GGUF", Path, None),
    "codec_gguf": ("tts", "codec_gguf", "QWEN_CODEC_GGUF", Path, None),
    "voice_reference_wav": ("tts", "voice_reference_wav", "VOICE_REFERENCE_WAV", Path, None),
    "voice_reference_text": ("tts", "voice_reference_text", "VOICE_REFERENCE_TEXT", str, ""),
    "language": ("tts", "language", "VOICE_LANGUAGE", str, "english"),
    "cpu_threads": ("tts", "cpu_threads", "QWEN_CPU_THREADS", int, 6),
    "cpu_codec_threads": ("tts", "cpu_codec_threads", "QWEN_CPU_CODEC_THREADS", int, 6),
    "cpu_stream_frames": ("tts", "cpu_stream_frames", "QWEN_CPU_STREAM_FRAMES", int, 4),
    "llm_provider": ("llm", "provider", "SURA_LLM_PROVIDER", str, None),
    "llm_base_url": ("llm", "base_url", "SURA_LLM_URL", str, None),
    "llm_model": ("llm", "model", "SURA_LLM_MODEL", str, None),
    "llm_api_key": ("llm", "api_key", "SURA_LLM_API_KEY", str, None),
    "llm_instructions": ("llm", "instructions", "SURA_LLM_INSTRUCTIONS", str, ""),
}
_ALLOWED_KEYS: dict[str, set[str]] = {}
for _section, _key, _env, _converter, _default in _FIELDS.values():
    _ALLOWED_KEYS.setdefault(_section, set()).add(_key)


def load_config(*, config_path: str | Path | None = None, overrides: dict[str, Any] | None = None,
                environ: dict[str, str] | None = None) -> AppConfig:
    """Merge defaults, TOML, environment, then explicit CLI overrides."""
    env = os.environ if environ is None else environ
    path = config_path or env.get("SURA_CONFIG")
    if path is None and (Path.cwd() / "sura.toml").is_file():
        path = Path.cwd() / "sura.toml"
    file_data: dict[str, Any] = {}
    if path:
        try:
            with Path(path).open("rb") as source:
                file_data = tomllib.load(source)
        except OSError as exc:
            raise ConfigError(f"cannot read config file {path}: {exc}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"invalid TOML config file {path}: {exc}") from exc
        unknown_sections = set(file_data) - set(_ALLOWED_KEYS)
        if unknown_sections:
            raise ConfigError("unknown config section(s): " + ", ".join(sorted(unknown_sections)))
        for section, table in file_data.items():
            if not isinstance(table, dict):
                raise ConfigError(f"config section [{section}] must be a table")
            unknown_keys = set(table) - _ALLOWED_KEYS[section]
            if unknown_keys:
                raise ConfigError(
                    f"unknown setting(s) in [{section}]: " + ", ".join(sorted(unknown_keys))
                )

    cli = overrides or {}
    values: dict[str, Any] = {}
    for name, (section, file_key, env_key, converter, default) in _FIELDS.items():
        raw = default
        source = "default"
        table = file_data.get(section, {})
        if not isinstance(table, dict):
            raise ConfigError(f"config section [{section}] must be a table")
        if file_key in table:
            raw, source = table[file_key], "file"
        if env_key in env:
            raw, source = env[env_key], "environment"
        if name in cli and cli[name] is not None:
            raw, source = cli[name], "command line"
        if raw is not None:
            try:
                raw = converter(raw)
                if converter is Path and source == "file" and not raw.is_absolute():
                    raw = Path(path).parent / raw
            except (TypeError, ValueError) as exc:
                raise ConfigError(f"invalid value for {name}: {raw!r}") from exc
        values[name] = raw

    config = AppConfig(**values)
    validate_config(config)
    return config


def validate_config(config: AppConfig, *, require_runtime_paths: bool = False) -> None:
    if not config.host.strip():
        raise ConfigError("server.host must not be empty")
    if not 1 <= config.port <= 65535:
        raise ConfigError("server.port must be between 1 and 65535")
    if config.cpu_threads < 0:
        raise ConfigError("tts.cpu_threads must be zero (automatic) or a positive integer")
    if config.cpu_codec_threads < 0:
        raise ConfigError("tts.cpu_codec_threads must be zero (automatic) or a positive integer")
    if config.cpu_stream_frames < 0:
        raise ConfigError("tts.cpu_stream_frames must be zero (automatic) or a positive integer")
    if config.llm_provider not in (None, "llama_cpp", "ollama"):
        raise ConfigError("llm.provider must be 'llama_cpp' or 'ollama'")
    if require_runtime_paths:
        missing = [label for label, value in (
            ("tts.talker_gguf / QWEN_TALKER_GGUF", config.talker_gguf),
            ("tts.codec_gguf / QWEN_CODEC_GGUF", config.codec_gguf),
            ("tts.voice_reference_wav / VOICE_REFERENCE_WAV", config.voice_reference_wav),
        ) if value is None]
        if missing:
            raise ConfigError("required configuration missing: " + ", ".join(missing))
