"""Portable configuration for the Sura command line."""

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
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_provider: str = "auto"
    tts_runtime: str = "qwen-cpu"
    talker_gguf: Path | None = None
    codec_gguf: Path | None = None
    voice_reference_wav: Path | None = None
    voice_reference_text: str = ""
    language: str = "english"
    cpu_threads: int = 0
    audio_device_index: int | None = None

    def public_dict(self) -> dict[str, Any]:
        values = asdict(self)
        for key in ("talker_gguf", "codec_gguf", "voice_reference_wav"):
            value = values[key]
            values[key] = str(value) if value is not None else None
        values["voice_reference_text"] = "<configured>" if self.voice_reference_text else ""
        return values


_FIELDS = {
    "llm_base_url": ("llm", "base_url", "LLM_BASE_URL", str, None),
    "llm_model": ("llm", "model", "LLM_MODEL", str, None),
    "llm_provider": ("llm", "provider", "LLM_PROVIDER", str, "auto"),
    "tts_runtime": ("tts", "runtime", "SURA_TTS_RUNTIME", str, "qwen-cpu"),
    "talker_gguf": ("tts", "talker_gguf", "QWEN_TALKER_GGUF", Path, None),
    "codec_gguf": ("tts", "codec_gguf", "QWEN_CODEC_GGUF", Path, None),
    "voice_reference_wav": ("tts", "voice_reference_wav", "VOICE_REFERENCE_WAV", Path, None),
    "voice_reference_text": ("tts", "voice_reference_text", "VOICE_REFERENCE_TEXT", str, ""),
    "language": ("tts", "language", "VOICE_LANGUAGE", str, "english"),
    "cpu_threads": ("tts", "cpu_threads", "QWEN_CPU_THREADS", int, 0),
    "audio_device_index": ("audio", "device_index", "AUDIO_DEVICE_INDEX", int, None),
}
_ALLOWED_KEYS: dict[str, set[str]] = {}
for _section, _key, _env, _converter, _default in _FIELDS.values():
    _ALLOWED_KEYS.setdefault(_section, set()).add(_key)


def load_config(*, config_path: str | Path | None = None, overrides: dict[str, Any] | None = None,
                environ: dict[str, str] | None = None) -> AppConfig:
    """Merge defaults, TOML, environment, then explicit CLI overrides."""
    env = os.environ if environ is None else environ
    path = config_path or env.get("SURA_CONFIG")
    file_data: dict[str, Any] = {}
    if path:
        try:
            with Path(path).open("rb") as source:
                file_data = tomllib.load(source)
        except OSError as exc:
            raise ConfigError(f"cannot read config file {path}: {exc}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"invalid TOML config file {path}: {exc}") from exc
        if not isinstance(file_data, dict):
            raise ConfigError(f"config file must contain TOML tables: {path}")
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
            raw = table[file_key]
            source = "file"
        if env_key in env:
            raw = env[env_key]
            source = "environment"
        if name in cli and cli[name] is not None:
            raw = cli[name]
            source = "command line"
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
    if config.llm_provider not in ("auto", "llama.cpp", "ollama"):
        raise ConfigError("llm.provider must be 'auto', 'llama.cpp', or 'ollama'")
    if config.tts_runtime != "qwen-cpu":
        raise ConfigError("tts.runtime must be 'qwen-cpu'; Sura supports the CPU Qwen GGUF runtime only")
    if config.cpu_threads < 0:
        raise ConfigError("tts.cpu_threads must be zero (automatic) or a positive integer")
    if config.audio_device_index is not None and config.audio_device_index < 0:
        raise ConfigError("audio.device_index must be a non-negative device index")
    if config.llm_base_url and not config.llm_base_url.startswith(("http://", "https://")):
        raise ConfigError("llm.base_url must start with http:// or https://")
    if require_runtime_paths:
        missing = [label for label, value in (
            ("tts.talker_gguf / QWEN_TALKER_GGUF", config.talker_gguf),
            ("tts.codec_gguf / QWEN_CODEC_GGUF", config.codec_gguf),
            ("tts.voice_reference_wav / VOICE_REFERENCE_WAV", config.voice_reference_wav),
        ) if value is None]
        if missing:
            raise ConfigError("required configuration missing: " + ", ".join(missing))
