# Sura architecture

## Runtime shape

The Python application will connect to an already-running local LLM HTTP
server, normalize its streamed text events, split the text into speakable
fragments, and send those fragments to the CPU Qwen TTS runtime. Audio frames
will be played locally as they arrive. The application does not start or
bundle llama.cpp or Ollama; it probes their documented local endpoints and
allows configuration overrides.

```text
llama.cpp or Ollama process
          │ local HTTP stream
          ▼
small Python client ── text fragments ──► Qwen CPU GGUF runtime
                                               │ PCM frames
                                               ▼
                                        local audio output
```

The LLM service owns its GGUF model loading. The application owns only
configuration for the Qwen talker/codec GGUFs and a user-selected reference
voice. Local development symlinks are not runtime configuration and must not
be required by a clean checkout.

## Configuration

`src/voice_assistant/config.py` merges built-in defaults, an optional TOML
file, environment variables, and command-line overrides in that order. A
config file is selected with `--config` or `SURA_CONFIG`; there is no implicit
machine-specific config path. Relative model and voice paths in TOML are
resolved against the config file's directory. The only supported TTS runtime
is `qwen-cpu`. `sura --show-config` prints effective non-secret settings
without initializing the models and redacts the reference transcript.

## Implementation constraints

- CPU execution only; no CUDA, Vulkan, or GPU backend selection.
- GGML/GGUF-compatible local model workflow only; no Torch tensor or alternate
  neural model implementations.
- Stream text and PCM with small explicit interfaces so the transport and TTS
  boundaries can later be reimplemented in Go.
- Prefer Python standard-library HTTP, configuration, and concurrency
  facilities. Retain only dependencies required for native Qwen CPU GGUF
  inference, audio decoding/resampling, and audio playback.
- Keep user voice recordings and premade emotion recordings outside public
  source artifacts. The latter may be offered as a separately labeled,
  optional GitHub release asset.

## Implemented CPU boundary

`src/voice_assistant/llm.py` checks the conventional llama.cpp and Ollama
endpoints and normalizes their streamed text. `src/voice_assistant/app.py` uses
a bounded producer queue so LLM reads can continue while Qwen speaks earlier
sentence fragments. `src/voice_assistant/speech.py` loads a local WAV, prepares
a speaker reference, streams Qwen PCM frames, and plays them through PyAudio.

The installed `qwentts_cpp_cpu` 0.4.2 binding exposes ABI 5, reports
`CPU_ONLY=True`, accepts the Qwen talker and codec GGUF paths, and yields NumPy
audio arrays. NumPy is needed for audio samples; no Torch/tensor model code is
present. `soundfile` reads reference audio, including common WAV formats, and
NumPy interpolation converts it to 24 kHz mono if needed. The user's current
reference recording is already 24 kHz mono.

The focused CPU TTS smoke produced its first 1,920-sample frame for `Hello.`
using the local Q4_K_M model and six CPU threads. Native logs reported an
approximately 896 MiB talker KV cache and 1.37 RTF in that short run. These
values are machine/model settings to tune later, not quality or speed promises.

Current boundaries to refine in later phases: the server and model paths are
configured by CLI/environment; reference-text cloning is optional; the local
emotion fixtures can be selected as reference WAVs; memory/latency settings
need measurement on the target machine; and provider/TTS interfaces should
remain simple enough to reproduce in Go.

## Service discovery

At startup, Sura probes llama.cpp's OpenAI-compatible `/v1/models` on
`127.0.0.1:8080`, then Ollama's `/api/tags` on `127.0.0.1:11434`. Discovery
requests use a 1.5 second timeout. `llm.base_url` or `LLM_BASE_URL` selects a
custom service. Set `llm.provider` or `LLM_PROVIDER` to `llama.cpp` or
`ollama` when a custom URL or port is ambiguous; otherwise Sura detects Ollama
from its conventional port or `/api/` endpoint and defaults to the
OpenAI-compatible protocol. Model names are discovered from each service or
overridden with `llm.model` / `LLM_MODEL`.

Responses use OpenAI-compatible Server-Sent Events at
`/v1/chat/completions` for llama.cpp and newline-delimited JSON at `/api/chat`
for Ollama. Both become ordered text chunks. Malformed events, server errors,
and unavailable services include the endpoint and provider in the diagnostic.
Closing the speech consumer cancels the HTTP stream and closes its response.
Sura never launches or manages either server.

Example llama.cpp server command:

```bash
llama-server -m /path/to/model.gguf --host 127.0.0.1 --port 8080
```

Example Ollama setup:

```bash
ollama serve
ollama pull your-model-name
```
