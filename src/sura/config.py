"""Portable configuration for the Sura TTS server and CLI."""

from __future__ import annotations

import os
import json
import site
import sysconfig
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Invalid or incomplete Sura configuration."""


_EMOTION_CATALOG = Path(__file__).parent / "prompts" / "emotions.toml"
SUPPORTED_EMOTION_IDS = frozenset(tomllib.loads(_EMOTION_CATALOG.read_text(encoding="utf-8"))["emotions"])


def _bundled_personas_dir() -> Path | None:
    """Find personas shipped with the source tree or installed Sura package."""
    candidates = (
        Path(__file__).resolve().parents[2] / "personas",
        Path(sysconfig.get_path("data")) / "share" / "sura" / "personas",
        Path(site.getuserbase()) / "share" / "sura" / "personas",
    )
    for candidate in candidates:
        if (candidate / "default" / "neutral.wav").is_file():
            return candidate.resolve()
    return None


@dataclass(frozen=True)
class VoiceProfile:
    reference_wav: Path
    reference_text: str = ""


@dataclass(frozen=True)
class AppConfig:
    host: str = "127.0.0.1"
    port: int = 3333
    talker_gguf: Path | None = None
    codec_gguf: Path | None = None
    voice_reference_wav: Path | None = None
    voice_reference_text: str = ""
    voice_profiles: dict[str, VoiceProfile] | None = None
    personas_dir: Path | None = None
    default_persona_id: str = "default"
    default_emotion_id: str = "neutral"
    personas: dict[str, dict[str, VoiceProfile]] | None = None
    language: str = "english"
    cpu_threads: int = 6
    cpu_codec_threads: int = 6
    cpu_stream_frames: int = 4
    segment_max_chars: int = 180
    paragraph_based: bool = True
    paragraph_max_chars: int = 1200
    batch_cpu_threads: int | None = None
    batch_cpu_codec_threads: int | None = None
    batch_cpu_stream_frames: int | None = None
    save_audio: bool = True
    save_text: bool = True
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
        values["voice_profiles"] = {
            key: {"reference_wav": str(profile.reference_wav),
                  "reference_text": "<configured>" if profile.reference_text else ""}
            for key, profile in (self.voice_profiles or {}).items()
        }
        values["personas_dir"] = str(self.personas_dir) if self.personas_dir else None
        values["default_persona_id"] = self.default_persona_id
        values["default_emotion_id"] = self.default_emotion_id
        values["personas"] = {
            persona_id: {emotion_id: {"reference_wav": str(profile.reference_wav),
                                      "reference_text": "<configured>" if profile.reference_text else ""}
                         for emotion_id, profile in emotions.items()}
            for persona_id, emotions in (self.personas or {}).items()
        }
        values["llm_api_key"] = "<configured>" if self.llm_api_key else ""
        return values


def _boolean(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError("expected a boolean (true/false)")


_FIELDS = {
    "host": ("server", "host", "SURA_HOST", str, "127.0.0.1"),
    "port": ("server", "port", "SURA_PORT", int, 3333),
    "talker_gguf": ("tts", "talker_gguf", "QWEN_TALKER_GGUF", Path, None),
    "codec_gguf": ("tts", "codec_gguf", "QWEN_CODEC_GGUF", Path, None),
    "voice_reference_wav": ("tts", "voice_reference_wav", "VOICE_REFERENCE_WAV", Path, None),
    "voice_reference_text": ("tts", "voice_reference_text", "VOICE_REFERENCE_TEXT", str, ""),
    "personas_dir": ("tts", "personas_dir", "SURA_PERSONAS_DIR", Path, None),
    "default_persona_id": ("tts", "default_persona_id", "SURA_DEFAULT_PERSONA_ID", str, "default"),
    "default_emotion_id": ("tts", "default_emotion_id", "SURA_DEFAULT_EMOTION_ID", str, "neutral"),
    "language": ("tts", "language", "VOICE_LANGUAGE", str, "english"),
    "cpu_threads": ("tts", "cpu_threads", "QWEN_CPU_THREADS", int, 6),
    "cpu_codec_threads": ("tts", "cpu_codec_threads", "QWEN_CPU_CODEC_THREADS", int, 6),
    "cpu_stream_frames": ("tts", "cpu_stream_frames", "QWEN_CPU_STREAM_FRAMES", int, 4),
    "segment_max_chars": ("tts", "segment_max_chars", "SURA_SEGMENT_MAX_CHARS", int, 180),
    "paragraph_based": ("tts", "paragraph_based", "SURA_PARAGRAPH_BASED", _boolean, True),
    "paragraph_max_chars": ("tts", "paragraph_max_chars", "SURA_PARAGRAPH_MAX_CHARS", int, 1200),
    "batch_cpu_threads": ("tts.batch", "cpu_threads", "SURA_BATCH_CPU_THREADS", int, None),
    "batch_cpu_codec_threads": ("tts.batch", "cpu_codec_threads", "SURA_BATCH_CPU_CODEC_THREADS", int, None),
    "batch_cpu_stream_frames": ("tts.batch", "cpu_stream_frames", "SURA_BATCH_CPU_STREAM_FRAMES", int, None),
    "save_audio": ("tts", "save_audio", "SURA_SAVE_AUDIO", _boolean, True),
    "save_text": ("tts", "save_text", "SURA_SAVE_TEXT", _boolean, True),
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
    """Merge defaults, TOML, .env, process environment, then CLI overrides."""
    process_env = os.environ if environ is None else environ
    env_file = Path.cwd() / ".env"
    env = _read_env_file(env_file)
    env.update(process_env)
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
        root_sections = {section.split(".", 1)[0] for section in _ALLOWED_KEYS}
        unknown_sections = set(file_data) - root_sections
        if unknown_sections:
            raise ConfigError("unknown config section(s): " + ", ".join(sorted(unknown_sections)))
        for section, table in file_data.items():
            if not isinstance(table, dict):
                raise ConfigError(f"config section [{section}] must be a table")
            for key, value in table.items():
                full_section = f"{section}.{key}" if isinstance(value, dict) else section
                if isinstance(value, dict):
                    if section == "tts" and key == "voice_profiles":
                        if not isinstance(value, dict):
                            raise ConfigError("[tts.voice_profiles] must be a table")
                        for profile_id, profile in value.items():
                            if not isinstance(profile_id, str) or not profile_id.strip() or not isinstance(profile, dict):
                                raise ConfigError("each voice profile must have a nonempty ID and table")
                            unknown = set(profile) - {"reference_wav", "reference_text"}
                            if unknown:
                                raise ConfigError(f"unknown voice profile setting(s): {', '.join(sorted(unknown))}")
                            if "reference_wav" not in profile:
                                raise ConfigError(f"voice profile {profile_id!r} requires reference_wav")
                            if not isinstance(profile["reference_wav"], str) or not profile["reference_wav"].strip():
                                raise ConfigError(f"voice profile {profile_id!r} reference_wav must be a nonempty path")
                            if "reference_text" in profile and not isinstance(profile["reference_text"], str):
                                raise ConfigError(f"voice profile {profile_id!r} reference_text must be a string")
                        continue
                    unknown_keys = set(value) - _ALLOWED_KEYS.get(full_section, set())
                else:
                    unknown_keys = {key} - _ALLOWED_KEYS.get(full_section, set())
                if unknown_keys:
                    raise ConfigError(f"unknown setting(s) in [{full_section}]: " +
                                      ", ".join(sorted(unknown_keys)))

    cli = overrides or {}
    values: dict[str, Any] = {}
    for name, (section, file_key, env_key, converter, default) in _FIELDS.items():
        raw = default
        source = "default"
        table: Any = file_data
        for part in section.split("."):
            table = table.get(part, {}) if isinstance(table, dict) else {}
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

    profiles = {}
    tts = file_data.get("tts", {})
    for profile_id, item in tts.get("voice_profiles", {}).items():
        wav = Path(item["reference_wav"])
        if not wav.is_absolute():
            wav = Path(path).parent / wav
        profiles[profile_id] = VoiceProfile(wav, str(item.get("reference_text", "")))
    values["voice_profiles"] = profiles or None
    personas: dict[str, dict[str, VoiceProfile]] = {}
    persona_dir = values["personas_dir"]
    # Explicit custom references remain an opt-in replacement. Otherwise use
    # the project's licensed default voice when the caller supplied no persona
    # directory or profile configuration.
    if (persona_dir is None and not profiles
            and values["voice_reference_wav"] is None):
        # Keep this implicit so generated config does not pin an installation path.
        persona_dir = _bundled_personas_dir()
    if persona_dir is not None:
        if not persona_dir.is_dir():
            raise ConfigError(f"tts.personas_dir is not a directory: {persona_dir}")
        for directory in sorted(persona_dir.iterdir()):
            if not directory.is_dir():
                continue
            wav_files = list(directory.glob("*.wav"))
            if not wav_files:
                continue
            manifest_path = directory / "reference_texts.json"
            try:
                transcripts = {}
                if manifest_path.is_file():
                    transcripts = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ConfigError(f"invalid persona transcript manifest {manifest_path}: {exc}") from exc
            emotions = {wav.stem: VoiceProfile(wav, str(transcripts.get(wav.stem, "")))
                        for wav in wav_files}
            if "neutral" not in emotions:
                raise ConfigError(f"persona {directory.name!r} must contain neutral.wav")
            personas[directory.name] = emotions
    if profiles:
        personas.setdefault(values["default_persona_id"], {}).update(profiles)
    if not personas and values["voice_reference_wav"] is not None:
        personas[values["default_persona_id"]] = {
            "neutral": VoiceProfile(values["voice_reference_wav"], values["voice_reference_text"])}
    values["personas"] = personas or None
    config = AppConfig(**values)
    validate_config(config)
    return config


def _read_env_file(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE entries from optional dotenv-style file."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ConfigError(f"cannot read environment file {path}: {exc}") from exc
    for line_number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[7:].lstrip()
        key, separator, value = stripped.partition("=")
        key = key.strip()
        if not separator or not key or not key.replace("_", "").isalnum():
            raise ConfigError(f"invalid entry in {path} at line {line_number}; expected KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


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
    if config.segment_max_chars < 40:
        raise ConfigError("tts.segment_max_chars must be at least 40 characters")
    if config.paragraph_max_chars < 40:
        raise ConfigError("tts.paragraph_max_chars must be at least 40 characters")
    if config.default_emotion_id not in SUPPORTED_EMOTION_IDS:
        raise ConfigError(f"tts.default_emotion_id must be a supported emotion ID; got {config.default_emotion_id!r}")
    for key in ("batch_cpu_threads", "batch_cpu_codec_threads", "batch_cpu_stream_frames"):
        value = getattr(config, key)
        if value is not None and value < 0:
            raise ConfigError(f"tts.batch.{key.removeprefix('batch_')} must be zero or a positive integer")
    if config.llm_provider not in (None, "llama_cpp", "ollama"):
        raise ConfigError("llm.provider must be 'llama_cpp' or 'ollama'")
    if config.voice_profiles:
        if "neutral" not in config.voice_profiles:
            raise ConfigError("tts.voice_profiles must configure a neutral profile")
        for profile_id, profile in config.voice_profiles.items():
            if (not profile_id.strip() or not profile.reference_wav.is_file()
                    or profile.reference_wav.suffix.lower() != ".wav"):
                raise ConfigError(f"voice profile {profile_id!r} requires a readable reference_wav")
    if config.personas:
        if config.default_persona_id not in config.personas:
            raise ConfigError(f"tts.default_persona_id {config.default_persona_id!r} has no persona directory")
        for persona_id, emotions in config.personas.items():
            if not persona_id.strip() or "neutral" not in emotions:
                raise ConfigError(f"persona {persona_id!r} must contain neutral.wav")
            for emotion_id, profile in emotions.items():
                if (not emotion_id.strip() or not profile.reference_wav.is_file()
                        or profile.reference_wav.suffix.lower() != ".wav"):
                    raise ConfigError(f"persona {persona_id!r} emotion {emotion_id!r} requires a readable WAV")
    if require_runtime_paths:
        missing = [label for label, value in (
            ("tts.talker_gguf / QWEN_TALKER_GGUF", config.talker_gguf),
            ("tts.codec_gguf / QWEN_CODEC_GGUF", config.codec_gguf),
        ) if value is None]
        if not (config.voice_reference_wav or config.personas or config.voice_profiles):
            missing.append("tts.voice_reference_wav / VOICE_REFERENCE_WAV or tts.personas_dir")
        if missing:
            raise ConfigError("required configuration missing: " + ", ".join(missing))
