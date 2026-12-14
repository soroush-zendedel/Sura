# Sura source inventory

## Application

| Path | Purpose |
| --- | --- |
| `src/voice_assistant/` | Sura's Python application: local LLM discovery and streaming, sentence chunking, CPU Qwen inference, and playback. |
| `tests/` | Focused Python tests. Audio recordings do not belong here. |
| `tools/emotion_voice_fixtures.py` | Lists local emotion voice samples from the catalog. |
| `test-assets/voices/emotions/README.md`, `catalog.json` | Documents the local fixture layout. Recordings are ignored and excluded from source archives. |
| `tools/release_guard.py` | Verifies source, runtime, attestation, and publication requirements. |
| `docs/` | Product architecture, implementation phases, source layout, and release procedure. |

## Local assets

- `models/` links to local GGUF model files and is excluded from Git and source archives.
- `llama.cpp/` links to a local server checkout; Sura connects to a running service and does not bundle or start it.
- `reference-audio/` links to the user's private voice recording and is excluded from Git and source archives.
- `test-assets/voices/emotions/` contains local premade samples. They are excluded from source archives and may be packaged separately as an optional asset.
- `venv/` is a local Python environment and is excluded from Git and source archives.

## Scope

The source tree contains the Sura application, its focused tests and tools,
packaging files, documentation, and licensing notices. The application uses
local llama.cpp or Ollama HTTP services and the CPU-only Qwen GGUF runtime. It
does not bundle model weights, voice recordings, a server executable, or
development environments.

## Verification

`PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v` passed twelve
offline tests. `PYTHONPATH=src venv/bin/python -m voice_assistant --help`
completed successfully. A local CPU smoke generated audio using configured
GGUF files and the private reference recording; it did not use paths embedded
in the application.
