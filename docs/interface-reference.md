# Sura interface reference

This document describes supported user-facing functions from the current
source: the `sura` CLI, TOML/environment configuration, persona selection, and
WebSocket protocol. It is not a stable Python library API. Private helpers and
suppressed internal child-process flags are intentionally omitted.

## What Sura does

- Runs a CPU-only Qwen GGUF text-to-speech WebSocket server.
- Speaks supplied text or a UTF-8 `.txt` file with `sura say`.
- Optionally sends a prompt to an explicitly configured llama.cpp or Ollama
  endpoint, then speaks its response. Sura does not discover LLM servers.
- Selects a persona reference recording and emotion profile. A missing
  recording for a known emotion falls back to the configured default persona's
  `neutral.wav`; it does not combine profiles across personas.
- Uses `personas/default/neutral.wav` automatically when no custom persona or
  reference is configured. A user-provided reference remains optional.
- Caches extracted persona voice conditioning in the user's local cache so
  subsequent launches do not decode and profile unchanged WAV files again.
- Returns mono 24 kHz signed 16-bit little-endian PCM to WebSocket clients.

The emotion catalog gives wording guidance to the prompt LLM. The current Base
GGUF speech adapter does not pass catalog emotion instructions into synthesis;
recorded voice profiles are what affect audible voice conditioning.

## Installation and first run

Sura requires Python 3.11 or 3.12 and the CPU native Qwen runtime. Install from
the project root:

```bash
python -m venv venv
. venv/bin/activate
python -m pip install -e .
sura setup
```

Setup reads an existing config when present, locates the bundled default
persona, and obtains the two required GGUF paths. If both model paths are
missing in an interactive terminal, Sura checks its Hugging Face cache and
asks permission before downloading the tested Qwen3-TTS 0.6B Base Q4_K_M pair
(about 884 MB). If declined or unavailable, setup asks for local paths. A
non-interactive run never downloads and reports the environment/config options
instead. Downloaded model files remain in the Hugging Face cache; setup writes
settings to `./sura.toml` by default, with mode 0600.

```bash
sura setup --config ./config/sura.toml
sura --show-config
```

`--show-config` prints effective settings without loading models; secrets and
reference transcripts are redacted.

## CLI commands

| Command | Function |
| --- | --- |
| `sura` | Start the WebSocket server in the foreground. |
| `sura --background` | Start the WebSocket server detached in the current directory. |
| `sura --status` | Show server status, recent server log lines, and recent one-shot run history for the current directory. |
| `sura --stop` | Stop the background server associated with the current directory. |
| `sura --clean-cache` | Remove Sura's cached persona voice conditioning without loading models or reading the config. |
| `sura --cache [--config FILE]` | Load configured personas and create missing `.spk`/`.rvq` cache files. Requires the configured Qwen model. |
| `sura --list-cache` | List cached profile metadata without loading config or models. |
| `sura setup [--config FILE]` | Interactively collect missing model paths and save configuration. |
| `sura say TEXT` | Synthesize supplied text directly, without an LLM. |
| `sura say FILE.txt` | Read UTF-8 text from a `.txt` file and synthesize it. |
| `sura ask PROMPT` or `sura PROMPT` | Ask the configured LLM and speak its answer. |

The main command also accepts `-h` / `--help` to display the installed CLI
usage and option summary. Its optional positional `text_or_file` is a prompt
in bare/`ask` mode, or text/a `.txt` path after `say`.

Common examples:

```bash
sura
sura --background --persona-id sura --emotion-id cheerful
sura --status
sura --stop
sura say "Hello there."
sura say notes.txt --output notes.wav --no-play
sura ask "Explain CPU inference simply" --batch --persona-id default
sura "Explain CPU inference simply" --llm-provider ollama \
  --llm-url http://127.0.0.1:11434 --llm-model my-model
```

Bare prompts and `ask` require configured provider, URL, and model. Direct
`say` does not use or require an LLM. Prompt mode requests a short title for
its output filename (the title is not spoken); if that request fails it uses
a timestamp name. `--batch` waits for the full LLM response and synthesizes it
as one utterance; without it, completed sentence fragments are synthesized as
they arrive. `--batch` is available only in LLM prompt mode. A prompt combined
with `--background` must also use `--batch`. Batch background jobs write logs
and PID files under `.sura-runtime/` in the current directory.

### CLI options

These options apply to the main `sura` command unless stated. One-shot options
are accepted for `say` and LLM prompt synthesis; model/persona defaults also
configure the server.

| Option | Meaning / example |
| --- | --- |
| `-h`, `--help` | Display CLI help and exit. |
| `--config FILE` | Read a selected TOML file: `sura --config ./config/sura.toml`. |
| `--host HOST` | Override the WebSocket bind address, e.g. `--host 0.0.0.0`. Default `127.0.0.1`. |
| `--port PORT` | Override the WebSocket port, e.g. `--port 3333`. Valid range 1–65535. |
| `--background` | Detach the server, or detach an LLM batch job when paired with a prompt and `--batch`. |
| `--status` | Show current-directory background status and recent logs/history. |
| `--stop` | Stop the current-directory background server. |
| `--clean-cache` | Remove Sura's cached persona voice conditioning; does not load models or delete model downloads. |
| `--cache` | Load configured persona WAVs and create missing voice cache pairs; requires model paths. Use alone, optionally with `--config`. |
| `--list-cache` | Print cached profile rows without loading configuration or models. |
| `--talker FILE.gguf` | Override the Qwen talker model path. |
| `--codec FILE.gguf` | Override the Qwen codec model path. |
| `--voice FILE.wav` | Supply a legacy single reference WAV, replacing automatic bundled default discovery when used. |
| `--voice-text TEXT` | Transcript matching `--voice`; optional. |
| `--persona-id ID` | Select a configured persona; also sets the server default for turns that omit it. |
| `--emotion-id ID` | Select a supported emotion profile; also sets the server default. |
| `--language NAME` | Synthesis language, default `english`. |
| `--cpu-threads N` | CPU talker worker count; `0` requests automatic selection. |
| `--cpu-codec-threads N` | CPU codec worker count; `0` requests automatic selection. |
| `--cpu-stream-frames N` | Native frame buffering/stream setting; `0` requests automatic selection. |
| `--segment-max-chars N` | Approximate text size per native synthesis segment, minimum 40; default 180. |
| `--output FILE.wav` | Set the one-shot WAV output path. Providing it enables WAV saving; it cannot be combined with `--no-save-audio`. |
| `--no-save-audio` | Do not write a one-shot WAV. |
| `--no-save-text` | Do not write a matching transcript `.txt`. |
| `--batch` | In prompt mode, wait for the full answer and synthesize it as one utterance. |
| `--no-play` | Do not play the one-shot WAV through optional `ffplay`; file output still works. |
| `--llm-provider {llama_cpp,ollama}` | Select an explicit LLM adapter. |
| `--llm-url URL` | Set the selected LLM server base URL. |
| `--llm-model ID` | Set the model identifier accepted by that endpoint. |
| `--llm-instructions TEXT` | Add one-run spoken-response style instructions. |
| `--show-config` | Print merged settings without loading models (secrets/transcripts redacted). |

`--background`, `--stop`, and `--status` are mutually exclusive. One-shot
commands save audio and text according to config defaults; `--output` forces
audio saving. Output files use hidden pending files and are published under
their final names after successful writing. Playback requires `ffplay` and is
optional.

## Configuration

Precedence is command line, process environment, `./.env`, TOML, then built-in
defaults. Sura loads `./.env` when present; copy `example.env` to `.env` to
customize it. Values in the actual process environment override matching `.env`
entries. Sura loads `./sura.toml` when it exists. `--config` selects a file,
and `SURA_CONFIG` selects one when no `--config` is given. TOML relative paths
are resolved relative to the TOML file; environment and command-line paths are
relative to the working directory. Configuration is read at startup.

```toml
[server]
host = "127.0.0.1"
port = 3333

[tts]
talker_gguf = "/models/qwen-talker.gguf"
codec_gguf = "/models/qwen-codec.gguf"
# Omit to locate the project's bundled personas/default/neutral.wav.
# personas_dir = "/voices/personas"
default_persona_id = "default"
default_emotion_id = "neutral"
language = "english"
cpu_threads = 6
cpu_codec_threads = 6
cpu_stream_frames = 4
segment_max_chars = 180
paragraph_based = true
paragraph_max_chars = 1200
save_audio = true
save_text = true

[tts.batch]
# Optional. Each unset value inherits its matching [tts] value.
# cpu_threads = 6
# cpu_codec_threads = 6
# cpu_stream_frames = 4

[llm]
provider = "llama_cpp" # or "ollama"
base_url = "http://127.0.0.1:8080"
model = "your-model-name"
# Keep keys in the OS environment rather than TOML.
# instructions = "Use clear, short sentences."
```

### TOML settings and matching environment names

| TOML key | Environment variable | Default / notes |
| --- | --- | --- |
| `[server].host` | `SURA_HOST` | `127.0.0.1` |
| `[server].port` | `SURA_PORT` | `3333`, range 1–65535 |
| `[tts].talker_gguf` | `QWEN_TALKER_GGUF` | Required GGUF model path at runtime. |
| `[tts].codec_gguf` | `QWEN_CODEC_GGUF` | Required GGUF model path at runtime. |
| `[tts].voice_reference_wav` | `VOICE_REFERENCE_WAV` | Optional legacy custom reference; otherwise bundled default persona is used. |
| `[tts].voice_reference_text` | `VOICE_REFERENCE_TEXT` | Optional transcript for the custom reference. |
| `[tts].personas_dir` | `SURA_PERSONAS_DIR` | Optional root directory containing persona subdirectories. |
| `[tts].default_persona_id` | `SURA_DEFAULT_PERSONA_ID` | `default`; must identify a discovered persona. |
| `[tts].default_emotion_id` | `SURA_DEFAULT_EMOTION_ID` | `neutral`; must be in the emotion catalog. |
| `[tts].language` | `VOICE_LANGUAGE` | `english` |
| `[tts].cpu_threads` | `QWEN_CPU_THREADS` | `6`; zero means automatic. |
| `[tts].cpu_codec_threads` | `QWEN_CPU_CODEC_THREADS` | `6`; zero means automatic. |
| `[tts].cpu_stream_frames` | `QWEN_CPU_STREAM_FRAMES` | `4`; zero means automatic. |
| `[tts].segment_max_chars` | `SURA_SEGMENT_MAX_CHARS` | `180`; minimum 40. |
| `[tts].paragraph_based` | `SURA_PARAGRAPH_BASED` | `true`; accepts true/false, 1/0, yes/no, on/off. Newlines end paragraphs; each paragraph uses a separate native synthesis call. |
| `[tts].paragraph_max_chars` | `SURA_PARAGRAPH_MAX_CHARS` | `1200`; minimum 40. Oversized paragraphs split at word boundaries where possible. |
| `[tts].save_audio` | `SURA_SAVE_AUDIO` | `true`; accepts true/false, 1/0, yes/no, on/off. |
| `[tts].save_text` | `SURA_SAVE_TEXT` | `true`; same boolean forms. |
| `[tts.batch].cpu_threads` | `SURA_BATCH_CPU_THREADS` | Unset inherits `[tts].cpu_threads`. |
| `[tts.batch].cpu_codec_threads` | `SURA_BATCH_CPU_CODEC_THREADS` | Unset inherits `[tts].cpu_codec_threads`. |
| `[tts.batch].cpu_stream_frames` | `SURA_BATCH_CPU_STREAM_FRAMES` | Unset inherits `[tts].cpu_stream_frames`. |
| `[llm].provider` | `SURA_LLM_PROVIDER` | `llama_cpp` or `ollama`; unset disables prompt mode. |
| `[llm].base_url` | `SURA_LLM_URL` | Explicit configured endpoint; no discovery. |
| `[llm].model` | `SURA_LLM_MODEL` | Provider's model identifier. |
| `[llm].api_key` | `SURA_LLM_API_KEY` | Optional bearer key for llama.cpp; keep in environment. |
| `[llm].instructions` | `SURA_LLM_INSTRUCTIONS` | Optional additions to packaged narrator guidance. |
| n/a | `SURA_CONFIG` | Select config file when `--config` is absent. |

`[tts.voice_profiles]` is also accepted for legacy/custom profile configuration:

```toml
[tts.voice_profiles.neutral]
reference_wav = "./voice/neutral.wav"
reference_text = "Optional words spoken in the recording."

[tts.voice_profiles.cheerful]
reference_wav = "./voice/cheerful.wav"
```

When `personas_dir` is set, each immediate child directory containing WAVs is
a persona; WAV stems are emotion IDs. Every discovered persona must contain
`neutral.wav`. An optional `reference_texts.json` maps WAV stems to transcript
strings. `catalog.json` describes generic emotion IDs and does not list persona
IDs. Unknown persona/emotion IDs are rejected; a known emotion absent from the
selected persona falls back to the global default persona's neutral WAV.

Current stable emotion IDs are: `neutral`, `amused`, `anger`, `anxious`,
`calm`, `cheerful`, `compassionate`, `confident`, `curious`, `determined`,
`disgusted`, `embarassed`, `warm`, `reassuring`, `serious`, `nervous`,
`playfully`, `relieved`, `romantic`, `sarcastic`, `sadness`, `excited`, `sad`,
`surprised`, `terrified`, `tired`, `urgent`, and `whisper`. The catalog is
[`src/sura/prompts/emotions.toml`](../src/sura/prompts/emotions.toml).

## WebSocket protocol (`sura.v1`)

Connect to `ws://HOST:PORT/v1/stream` (default
`ws://127.0.0.1:3333/v1/stream`). Other paths are rejected. The server first
sends:

```json
{"type":"ready","protocol":"sura.v1","audio":{"encoding":"pcm_s16le","sample_rate":24000,"channels":1}}
```

All requests are JSON objects with a `type`. Audio responses are binary PCM
frames interleaved with JSON event strings. One turn at a time is allowed per
connection and one synthesis turn at a time across the server.

### Requests

Start a streaming turn, send text fragments, then end it:

```json
{"type":"start","turn_id":"turn-1","persona_id":"sura","emotion_id":"cheerful","save_wav":false}
{"type":"text","turn_id":"turn-1","text":"Hello "}
{"type":"text","turn_id":"turn-1","text":"there."}
{"type":"end","turn_id":"turn-1"}
```

Submit already complete text with `synthesize`:

```json
{"type":"synthesize","turn_id":"turn-2","text":"Hello there.","persona_id":"default","emotion_id":"neutral","save_wav":true}
```

Stop an active turn:

```json
{"type":"stop","turn_id":"turn-1"}
```

Request fields:

| Request | Fields and behavior |
| --- | --- |
| `start` | Required unique nonempty `turn_id` (max 128 characters). Optional `persona_id`, `emotion_id` default to server CLI/config selection. `save_wav` defaults false. |
| `text` | Required active `turn_id`; `text` must be a string. Empty text is ignored. No text accepted after `end`. |
| `end` | Required active `turn_id`; marks input complete and lets queued text finish. |
| `stop` | Required active `turn_id`; clears queued text and partial WAV, then acknowledges only after old audio can no longer be sent. |
| `synthesize` | Required unique `turn_id` and nonempty string `text` no larger than 64 KiB. Optional selection fields; `save_wav` defaults true. |

A connection can reuse after a turn has ended/stopped, but each connection's
`turn_id` must be new for every turn. `save_wav: true` writes a uniquely named
WAV in the server process working directory. Successful synthesis sends
`audio_saved` with its filename; failed or stopped synthesis discards the
partial WAV. Text buffering is bounded to 256 queued fragments and 64 KiB;
audio buffering is bounded to eight frames. Exceeding text backpressure stops
the turn with an error. When another client owns the CPU engine, the new turn
gets `busy`.

### Server events

| Event | Fields / meaning |
| --- | --- |
| `ready` | Protocol version and PCM format, sent once on connect. |
| `turn_started` | `turn_id`, `mode`, `save_wav`, requested `persona_id`/`emotion_id`, effective IDs, and `emotion_fallback`. |
| Binary message | A PCM16 mono 24 kHz audio frame for the current turn. |
| `audio_saved` | `turn_id` and server-side WAV `filename`, after a successfully saved turn. |
| `turn_ended` | Synthesis completed normally. |
| `turn_stopped` | Stop completed; no further audio from that turn follows the acknowledgement. |
| `error` | `code` and human-readable `message`; may include `turn_id`. |

Known protocol error codes: `invalid_message`, `invalid_turn_id`,
`invalid_save_option`, `invalid_persona_id`, `unknown_persona`,
`invalid_emotion_id`, `unknown_emotion`, `invalid_text`, `text_too_large`,
`turn_active`, `turn_id_reused`, `busy`, `turn_ending`, `no_active_turn`,
`unknown_message`, `input_backpressure`, and `synthesis_failed`.

## Runtime limits and operational notes

- CPU GGUF Qwen only; no GPU/Vulkan/CUDA or other model formats.
- The tested Base model/runtime has no instruction channel for catalog-driven
  emotion control. Do not promise that `emotion_id` directly applies an
  instruction-style emotion. It chooses a recorded persona profile or natural
  neutral fallback.
- Stop clears pending text and prevents stale frames after its acknowledgement.
  The native runtime may finish its current call before cancellation takes
  effect.
- The WebSocket service stays idle until a client starts work; it does not
  launch an LLM. Prompt CLI mode is separately configured and uses only
  `llama_cpp` or `ollama`.
- Extracted speaker/codec conditioning is stored under
  `$XDG_CACHE_HOME/sura/voice-references/`, or `~/.cache/sura/voice-references/`
  when `XDG_CACHE_HOME` is unset. The cache is private derived voice data,
  outside the repository, and uses restrictive permissions. It is keyed by
  reference audio content/path, model file metadata, codebook count, and native
  runtime version. Changed WAV content, model files, or runtime version causes
  re-extraction. First use of each configured persona WAV decodes and extracts
  its conditioning, then writes a `.spk`/`.rvq` pair with a hash-named basename;
  a private JSON sidecar records its persona, emotion, and source WAV for
  `--list-cache`. Later launches load that pair without decoding the WAV. Run
  `sura --clean-cache` to remove only this cache and rebuild it on the next
  startup. This command leaves downloaded model files and other caches alone.
- `sura --cache` initializes the configured Qwen model and visits every WAV
  discovered under the configured persona directory, creating only missing
  cache pairs. When `tts.personas_dir`/`SURA_PERSONAS_DIR` is unset, only the
  automatically discovered bundled default persona is available. `sura
  --list-cache` prints persona ID, emotion ID, reference WAV path, and cache
  key for each complete pair; it works offline and does not read the TOML file.
- Background PID/log files and CLI run history are local to the current working
  directory under `.sura-runtime/`; `--status` reports recent entries.
