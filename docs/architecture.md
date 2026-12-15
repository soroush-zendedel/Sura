# Sura architecture

## Runtime shape

Sura is a push-based text-to-speech middleware service. The LLM runs elsewhere
and sends its text stream to Sura. Sura does not create prompts, select an LLM
model, or connect to an LLM service. It waits idle until a client starts a turn
and provides text.

```text
External LLM
    │ text chunks and turn controls
    ▼
Sura WebSocket service ──► sentence queue ──► CPU Qwen GGUF runtime
    ▲                                                   │
    └──────── binary PCM audio frames ──────────────────┘
```

The first protocol uses one WebSocket for streamed text input, PCM audio output,
and control messages. Connections start idle. A client starts a turn, sends
text chunks as they arrive, and ends or stops the turn. Audio is mono,
24 kHz, signed 16-bit little-endian PCM. Model and reference paths come only
from Sura configuration; local checkout symlinks are not runtime settings.

## Turn and stop behavior

Each connection uses unique turn IDs. A turn accepts `start`, `text`, and
`end` messages. `stop` cancels that turn, discards queued text, and prevents
further audio frames from that turn. Sura sends `turn_stopped` only after the
old turn's pending audio has been discarded; the same connection can then
start a new turn with a new ID. Text from a stopped turn is never replayed.

Only one turn uses the CPU Qwen runtime at a time across all connections. This
keeps native model access serialized and bounds memory use. If the runtime is
busy, another client receives a `busy` error. Stop takes effect as the current
native stream yields or returns its next frame; the Qwen binding may not be
able to interrupt work inside a native call.

## Configuration

`src/sura/config.py` merges built-in defaults, an optional TOML
file, environment variables, and command-line overrides in that order. Sura
listens on `127.0.0.1:8765` by default. A config file is selected with
`--config` or `SURA_CONFIG`; there is no implicit machine-specific config
path. Relative model and voice paths in TOML are resolved against the config
file's directory. `sura --show-config` prints effective settings without
loading models and redacts the reference transcript.

## CPU inference boundary

`src/sura/speech.py` loads the configured reference WAV, prepares a
speaker reference, converts generated float frames to PCM16, and exposes
cancellable Qwen frame iteration. `src/sura/service.py` handles
WebSocket sessions, bounded text/audio queues, turn IDs, stop controls, and
back-pressure. Network I/O stays on the asyncio loop; native Qwen work runs in
a worker thread so the server can receive stop messages while audio is being
generated.

The installed `qwentts_cpp_cpu` runtime must report `CPU_ONLY=True`. The app
supports Qwen GGUF models only. NumPy and SoundFile handle audio arrays and
reference WAV loading; no local audio device is required because audio is
returned to the WebSocket client.

## Scope and dependencies

- LLM prompting, endpoint discovery, model selection, and generation belong
  to the external LLM client.
- Sura receives UTF-8 text messages and returns PCM audio frames.
- CPU execution only; no CUDA, Vulkan, or GPU backend selection.
- Keep session, audio, and cancellation contracts small enough to reimplement
  in Go.
- Keep user voice recordings and premade emotion recordings outside public
  source artifacts. Emotion recordings may be offered as a separate optional
  release asset.
- Retain only the Qwen CPU runtime, NumPy, SoundFile, and the small WebSocket
  server dependency needed for this network interface.
