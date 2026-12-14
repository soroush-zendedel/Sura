# Sura — CPU Voice Assistant

A small local voice assistant that streams text from a running llama.cpp or
Ollama server into CPU Qwen TTS. Both models use GGUF files. The app does not
bundle or start either server, models, voice recordings, or native binaries.

## Install

Use Python 3.11 or 3.12 and install the CPU-only dependencies:

```bash
python -m venv venv
source venv/bin/activate
python -m pip install -e .
```

Linux playback needs PortAudio development files before installing PyAudio
(for example, `portaudio19-dev` on Debian/Ubuntu). The Qwen native CPU runtime
supports the platform/CPU requirements documented by its wheel.

## Configure and run

Set paths to the Qwen talker and codec GGUFs and your own reference WAV. Sura
checks llama.cpp at `127.0.0.1:8080` and Ollama at `127.0.0.1:11434`; it uses
a responding server and its available model. No local paths are embedded in
the code.

```bash
cat > sura.toml <<'EOF'
[llm]
# Optional. Omit to discover llama.cpp on :8080, then Ollama on :11434.
# base_url = "http://127.0.0.1:8080"
# model = "your-model-name"

[tts]
runtime = "qwen-cpu"
talker_gguf = "/path/to/qwen-talker.gguf"
codec_gguf = "/path/to/qwen-codec.gguf"
voice_reference_wav = "/path/to/your-voice.wav"
# Optional; use the exact words spoken in the reference recording.
# voice_reference_text = "Words spoken in the recording."
language = "english"
cpu_threads = 0

[audio]
# Optional output device index. Omit to use the system default.
# device_index = 0
EOF

sura --config sura.toml --show-config
sura --config sura.toml "Tell me a short story."
```

Configuration precedence is command-line options, environment variables, the
selected TOML file, then built-in defaults. Set `SURA_CONFIG` to select a TOML
file without `--config`. `sura --show-config` prints effective settings
without starting the models; it redacts the reference transcript. Available
environment variables include `LLM_BASE_URL`, `LLM_MODEL`,
`QWEN_TALKER_GGUF`, `QWEN_CODEC_GGUF`, `VOICE_REFERENCE_WAV`,
`VOICE_REFERENCE_TEXT`, `VOICE_LANGUAGE`, `QWEN_CPU_THREADS`, and
`AUDIO_DEVICE_INDEX`. Relative paths in TOML are resolved from that TOML
file's directory; environment and CLI paths are resolved from the working
directory. Use `sura --help` for CLI overrides.

## Project layout

```text
src/voice_assistant/        application code
tests/                      Python tests only
test-assets/voices/emotions local-only WAV fixtures and catalog
tools/                      fixture listing and release checks
docs/                       architecture, plan, inventory, and release notes
```

The Python package lives under `src/voice_assistant/`, distinct from the
repository root. Install the project before running `python -m voice_assistant`
from the checkout.

## Local emotion samples

Premade emotion WAVs live separately from Python tests under
`test-assets/voices/emotions/`. They are local development fixtures, excluded
from source distributions, and separate from your own `reference-audio`. Run
`python tools/emotion_voice_fixtures.py` to list available samples. Qwen Base
reflects emotion from the reference recording; these samples do not imply
instruction-based emotion control. A future GitHub release may offer the
samples as a separate optional archive.

## Project scope

This source supports CPU Qwen TTS through GGUF and streamed local LLM HTTP APIs
for llama.cpp and Ollama. It intentionally does not include Torch/tensor,
ONNX, cloud TTS, GPU/Vulkan, or unrelated TTS backends. See
[`docs/project-plan.md`](docs/project-plan.md) for the phased plan and
[`AGENTS.md`](AGENTS.md) for contributor and release rules.
