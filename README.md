# Sura — Real-Time LLM Speech

Sura turns a local LLM response into speech as the text arrives. It connects to
llama.cpp or Ollama and sends the stream to CPU Qwen TTS. The LLM and Qwen
models use GGUF files. Sura does not bundle or start a server or model.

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
# provider = "auto" # or "llama.cpp" / "ollama" for custom ports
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
environment variables include `LLM_BASE_URL`, `LLM_MODEL`, `LLM_PROVIDER`,
`QWEN_TALKER_GGUF`, `QWEN_CODEC_GGUF`, `VOICE_REFERENCE_WAV`,
`VOICE_REFERENCE_TEXT`, `VOICE_LANGUAGE`, `QWEN_CPU_THREADS`, and
`AUDIO_DEVICE_INDEX`. Relative paths in TOML are resolved from that TOML
file's directory; environment and CLI paths are resolved from the working
directory. Set `llm.provider = "ollama"` (or `--llm-provider ollama`) when an
Ollama server uses a non-default port. Use `sura --help` for CLI overrides.

## Local LLM servers

Sura checks llama.cpp's OpenAI-compatible `/v1/models` endpoint on port 8080,
then Ollama's `/api/tags` endpoint on port 11434. To use a non-default endpoint,
set `llm.base_url`; set `llm.provider` when the provider cannot be inferred
from the URL. Sura never starts or manages the server.

For example, start a llama.cpp server in another terminal:

```bash
llama-server -m /path/to/model.gguf --host 127.0.0.1 --port 8080
```

Or start Ollama and make a model available:

```bash
ollama serve
ollama pull your-model-name
```

## Project layout

```text
src/voice_assistant/        application code
tests/                      Python tests only
test-assets/voices/emotions local-only WAV fixtures and catalog
tools/                      fixture listing and release checks
docs/                       architecture, plan, inventory, and release notes
```

The Python package lives under `src/voice_assistant/`, distinct from the
repository root. Install the project, then use the `sura` command.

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
