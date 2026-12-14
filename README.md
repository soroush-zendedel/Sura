# Sura — CPU Voice Assistant

A small local voice assistant that streams text from a running llama.cpp or
Ollama server into CPU Qwen TTS. Both models use GGUF files. The app does not
bundle or start either server, models, voice recordings, or native binaries.

## Install

Use Python 3.11 or 3.12 and install the CPU-only dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Linux playback needs PortAudio development files before installing PyAudio
(for example, `portaudio19-dev` on Debian/Ubuntu). The Qwen native CPU runtime
supports the platform/CPU requirements documented by its wheel.

## Configure and run

Set paths to the Qwen talker and codec GGUFs and your own reference WAV. The
app checks llama.cpp at `127.0.0.1:8080` and Ollama at `127.0.0.1:11434`; it
uses a responding server and its available model. Set `LLM_BASE_URL` to use a
custom endpoint. No local paths are embedded in the code.

```bash
export QWEN_TALKER_GGUF=/path/to/qwen-talker.gguf
export QWEN_CODEC_GGUF=/path/to/qwen-codec.gguf
export VOICE_REFERENCE_WAV=/path/to/your-voice.wav
export VOICE_REFERENCE_TEXT='Exact words spoken in the recording.'
sura "Tell me a short story."
```

`VOICE_REFERENCE_TEXT` is optional. Accurate text enables Qwen's reference-text
cloning mode. Adjust `QWEN_CPU_THREADS` for your CPU. Use `--help` for all
options.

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
