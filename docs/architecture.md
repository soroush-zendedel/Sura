# Sura architecture

For the complete supported command, setting, and protocol reference, see
[`interface-reference.md`](interface-reference.md). This note focuses on
runtime structure and boundaries.

## Runtime shape

Sura's WebSocket service is push-based TTS middleware. An LLM client sends its
text stream to Sura, which waits idle until a client starts a turn and provides
text. The CLI also has an optional prompt mode that connects only to a
configured llama.cpp or Ollama endpoint and streams its response into Qwen.
Neither mode discovers LLM servers.

```text
External LLM
    │ text chunks and turn controls
    ▼
Sura WebSocket service ──► paragraph queue ──► CPU Qwen GGUF runtime
    ▲                                                   │
    └──────── binary PCM audio frames ──────────────────┘
```

For CLI use, an explicitly configured local LLM streams text through a small
provider adapter into the same CPU Qwen speech boundary. `sura say TEXT`
bypasses the LLM and sends supplied text directly to Qwen. Prompt requests
include a default narrator system instruction for concise spoken language;
optional user instructions extend that style. The instruction is packaged in
`src/sura/prompts/narrator.md`; the separate `emotions.toml` catalog guides
LLM wording and reserves stable IDs and TTS hints for future backend control.
Accent and dialect remain separate from emotional delivery.

The protocol uses one WebSocket for complete-text or streamed-text input, PCM
audio output, and control messages. Connections start idle. A client can send
one complete sentence with `synthesize`, or start a turn and send text chunks
as they arrive. Audio is mono, 24 kHz, signed 16-bit little-endian PCM. Model
and reference paths come only from Sura configuration; local checkout symlinks
are not runtime settings. One-shot synthesis saves a uniquely named WAV in the
server process's current working directory by default and reports its basename
with `audio_saved`; clients can disable saving with `save_wav: false`.

## Turn and stop behavior

Each connection uses unique turn IDs. A streaming turn accepts `start`,
`text`, and `end`; a one-shot turn accepts `synthesize` with its complete text.
`stop` cancels the active turn, discards queued text and any partial WAV, and
prevents further audio frames from that turn. Sura sends `turn_stopped` only
after the old turn's pending audio has been discarded; the same connection can
then start a new turn with a new ID. Text from a stopped turn is never replayed.

Only one turn uses the CPU Qwen runtime at a time across all connections. This
keeps native model access serialized and bounds memory use. If the runtime is
busy, another client receives a `busy` error. Stop takes effect as the current
native stream yields or returns its next frame; the Qwen binding may not be
able to interrupt work inside a native call.

## Configuration

`src/sura/config.py` merges built-in defaults, an optional TOML file, OS
environment variables, and command-line overrides in increasing precedence.
Sura listens on `127.0.0.1:3333` by default. It automatically reads
`./sura.toml` when present; `--config` or `SURA_CONFIG` selects another file.
Missing model paths are prompted for in an interactive terminal. If both GGUF
paths are missing, Sura offers to download its tested Qwen3-TTS 0.6B Base
Q4_K_M pair from Hugging Face; declining or a failed download returns to local
path entry. `sura setup` saves the resulting settings into a TOML file. Sura
discovers its licensed bundled default voice automatically; a user's own
reference WAV is optional. The CLI also supports one-shot text
and text-file input with `sura say`, plus LLM-backed prompts when a provider,
URL, and model are configured. Both CLI modes write a WAV in the current
working directory. Relative model and voice paths in TOML are resolved against
the config file's directory.
`sura --show-config` prints effective settings without loading models and
redacts the reference transcript.

The server accepts `--persona-id` and `--emotion-id` as defaults for WebSocket
turns that omit those fields. A client's per-turn values take precedence. The
same options select the reference profile for direct `say`, LLM prompt, and
batch synthesis commands.

## CPU inference boundary

`src/sura/speech.py` loads cached extracted voice conditioning when its source
WAV and model identity still match; otherwise it reads the WAV, prepares the
speaker reference, and writes a private local cache entry for the next launch.
It also converts generated float frames to PCM16 and exposes cancellable Qwen
frame iteration. `src/sura/service.py` handles
WebSocket sessions, bounded text/audio queues, turn IDs, stop controls, and
back-pressure. Network I/O stays on the asyncio loop; native Qwen work runs in
a worker thread so the server can receive stop messages while audio is being
generated.

The installed `qwentts_cpp_cpu` runtime must report `CPU_ONLY=True`. The app
supports Qwen GGUF models only. NumPy and SoundFile handle audio arrays and
reference WAV loading; no local audio device is required because audio is
returned to the WebSocket client.

## Scope and dependencies

- WebSocket LLM prompting and model selection remain in external clients.
- CLI LLM access requires explicit `llm.provider`, `llm.base_url`, and
  `llm.model` settings; the CLI never probes default ports.
- Sura receives UTF-8 text messages and returns PCM audio frames.
- CPU execution only; no CUDA, Vulkan, or GPU backend selection.
- Keep session, audio, and cancellation contracts small enough to reimplement
  in Go.
- Keep user voice recordings private unless the user explicitly selects an
  asset for repository inclusion. The user selected
  `personas/default/neutral.wav` for inclusion. Keep premade Sura emotion WAVs
  outside public source artifacts; they may be reviewed for a separate release
  asset.
- Retain only the Qwen CPU runtime, NumPy, SoundFile, and the small WebSocket
  server dependency needed for this network interface.
