# Sura source inventory

## Application

| Path | Purpose |
| --- | --- |
| `src/sura/` | Sura's Python CLI and service: config/setup, direct one-shot WAV output, incoming WebSocket text, turn control, CPU Qwen inference, and PCM streaming. |
| `src/sura/prompts/` | Packaged narrator prompt and extensible emotion catalog used by LLM command mode. |
| `sura.example.toml` | Documented starter config; copy it to the ignored local `sura.toml` and set local model paths. Custom voice and persona settings are optional. |
| `tests/` | Focused Python tests. Audio recordings do not belong here. |
| `tools/emotion_voice_fixtures.py` | Lists local emotion voice samples from the catalog. |
| `personas/README.md`, `catalog.json`, `default/LICENSE.md` | Documents persona layout and generic emotion IDs, and defines the separate non-commercial license for the default neutral WAV included in source archives and official application packages. Premade Sura emotion WAVs remain ignored local fixtures. |
| `tools/release_guard.py` | Verifies source, runtime, attestation, and publication requirements. |
| `docs/` | Product architecture, implementation phases, source layout, and release procedure. |

## Local assets

- `models/` links to local GGUF model files and is excluded from Git and source archives.
- `llama.cpp/` links to a local checkout, if present. Sura does not bundle it; CLI access uses the endpoint configured by the user.
- `reference-audio/` links to the user's private voice recording and is excluded from Git and source archives.
- `personas/default/neutral.wav` is the user's explicitly selected default voice asset under `personas/default/LICENSE.md`; Sura discovers it automatically from the source tree or installed package. `personas/sura/*.wav` are local premade fixtures and ignored; provenance and licensing need review before separate release.
- `venv/` is a local Python environment and is excluded from Git and source archives.

## Scope

The source tree contains the Sura application, focused tests and tools,
packaging files, documentation, licensing notices, and the user-authorized
default neutral WAV. Sura accepts text over WebSocket or CLI and uses the
CPU-only Qwen GGUF runtime. Optional CLI LLM adapters use only user-configured
llama.cpp and Ollama endpoints. Sura does not bundle model weights, premade
emotion WAVs, an LLM, or development environments.

## Verification

Phase 0's focused suite passed twelve offline tests. The local CPU smoke
generated audio using configured GGUF files and the private reference
recording; it did not use paths embedded in the application. Current
middleware protocol checks are recorded in the Phase 2 checklist. Phase 3 CPU
runtime observations and outstanding live-network/audio-output checks are
recorded in [`phase-3-runtime-smoke.md`](phase-3-runtime-smoke.md).
