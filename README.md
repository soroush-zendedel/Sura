# Sura — Real-Time LLM Speech

For every CLI option, TOML setting and environment variable, persona rule,
WebSocket field/event, limit, and error code, see the
[complete interface reference](docs/interface-reference.md).

Sura receives text streams from external LLM clients and returns CPU Qwen TTS
audio. Its optional command-line mode can also send a prompt to an explicitly
configured llama.cpp or Ollama endpoint, then stream the response into Qwen
TTS. Sura never searches for or discovers LLM servers. It uses Qwen GGUF model
files. Sura does not bundle model weights or premade emotion recordings. It
includes the user-selected `personas/default/neutral.wav` under its separate
asset license so a user reference WAV is optional.

## Install

Use Python 3.11 or 3.12 and install the CPU-only dependencies:

```bash
python -m venv venv
source venv/bin/activate
python -m pip install -e .
```

The Qwen native CPU runtime supports the platform and CPU requirements
documented by its wheel. Audio travels over the Sura WebSocket connection;
Sura does not need a local audio device.

## GitHub package builds

The `Build Python package` GitHub Actions workflow runs for pushes and pull
requests targeting `main`, and can be started manually. It installs the
project, runs the focused test suite once, builds a wheel and source
distribution, then uploads both as a workflow artifact for 14 days. Download
the artifacts from the completed workflow run in the repository's Actions
tab. This workflow only builds artifacts; it does not publish to PyPI or
create a GitHub Release. Any future PyPI publication must follow
[`docs/releasing.md`](docs/releasing.md) and the release guard.

## Configure and run

Run `sura` to start the WebSocket server. Sura listens on loopback at port
3333 by default. At startup it optionally reads `./.env`, OS environment
variables, and `./sura.toml` when present. Copy `example.env` to `.env` to
customize environment settings. Process environment values override `.env`;
settings take precedence in this order: command-line options, process
environment, `.env`, TOML, then built-in defaults. Pass `--config path.toml`
to select another TOML file.

```bash
cp sura.example.toml sura.toml
cp example.env .env
# Edit sura.toml and set the model and persona directory paths for your machine.
# For optional LLM command mode, add an [llm] section from the example file.
sura --show-config
sura
```

On Linux, use `--background` to detach the WebSocket server. Sura writes its
PID and combined output log to `.sura-runtime/sura.pid` and
`.sura-runtime/sura.log` under the current directory. Run `sura --status` from
that directory to see whether it is running and print the latest 20 log lines.
Use `sura --stop` there to stop it; the model is unloaded when the process
exits. The runtime directory is ignored by Git. Follow the full log with
`tail -f .sura-runtime/sura.log`.
One-shot command history is stored separately in `.sura-runtime/cli.jsonl`.
It records timestamps, mode, configured provider/model for prompt mode,
elapsed time, output selection, and success or failure. It does not record
prompt text, generated text, or exception messages. `sura --status` shows the
latest one-shot history entries as well as the background server log.

```bash
sura --background
sura --status
tail -f .sura-runtime/sura.log
sura --stop
```

When starting the WebSocket server, `--persona-id` and `--emotion-id` set the
defaults for client turns that omit those fields. A turn can still choose its
own values in its `start` or `synthesize` message. Missing recordings use the
configured default persona's neutral WAV.

```bash
sura --persona-id sura --emotion-id cheerful
sura --background --persona-id sura --emotion-id cheerful
```

Environment variables can be set by the OS or shell before Sura is installed
or launched. Supported names include `SURA_HOST`, `SURA_PORT`,
`QWEN_TALKER_GGUF`, `QWEN_CODEC_GGUF`, `VOICE_REFERENCE_WAV`,
`VOICE_REFERENCE_TEXT`, `VOICE_LANGUAGE`, `QWEN_CPU_THREADS`,
`QWEN_CPU_CODEC_THREADS`, `QWEN_CPU_STREAM_FRAMES`, `SURA_SEGMENT_MAX_CHARS`,
`SURA_DEFAULT_PERSONA_ID`, `SURA_DEFAULT_EMOTION_ID`, `SURA_PERSONAS_DIR`,
`SURA_SAVE_AUDIO`, `SURA_SAVE_TEXT`, `SURA_BATCH_CPU_THREADS`,
`SURA_BATCH_CPU_CODEC_THREADS`, `SURA_BATCH_CPU_STREAM_FRAMES`,
`SURA_LLM_PROVIDER`, `SURA_LLM_URL`, `SURA_LLM_MODEL`, `SURA_LLM_API_KEY`,
`SURA_LLM_INSTRUCTIONS`, and `SURA_CONFIG`. Relative paths in TOML are
resolved from that file's directory; environment and CLI paths are resolved
from the working directory. If model paths are still missing in an interactive
terminal, Sura asks for local paths when download is declined or unavailable.
The bundled `personas/default/neutral.wav` is found automatically, so a user
does not need to supply a voice reference. Sura saves completed model settings
to `./sura.toml` (or to the path selected by `--config` or `SURA_CONFIG`). In a
non-interactive terminal, it prints missing setting names and how to provide
them instead of waiting for input.

When both GGUF paths are missing in an interactive first run, Sura first checks
the Hugging Face cache. If the tested Qwen3-TTS 0.6B Base Q4_K_M pair is not
cached, it asks before downloading the talker and codec (about 884 MB total)
from the [runtime-compatible Hugging Face repository](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF).
If you decline or the download fails, Sura asks for the two local GGUF paths.
Non-interactive runs never start a download; configure the paths through TOML
or `QWEN_TALKER_GGUF` / `QWEN_CODEC_GGUF` instead.
`segment_max_chars` (environment: `SURA_SEGMENT_MAX_CHARS`, CLI:
`--segment-max-chars`) controls the approximate text size grouped into one
native synthesis segment. The default is 180 characters. Larger values let
long unpunctuated text segments grow before Sura splits them; sentence
punctuation still creates segment boundaries. Audio duration is not exact:
speaking rate, punctuation, and language affect it. Compare settings such as
180, 360, and 540 on the same text and machine. By default, CLI and WebSocket
input is buffered to newline paragraph boundaries. Each completed paragraph
uses a fresh native synthesis call; the CLI writes all calls into one WAV, and
WebSocket audio stays in the same turn. Set `[tts].paragraph_based = false`
(or `SURA_PARAGRAPH_BASED=false`) for sentence segmentation. Paragraph mode
waits for a newline before starting a paragraph and splits oversized
paragraphs at `paragraph_max_chars` (default 1200).
Alternatively, `sura setup` offers the same download choice or collects local
paths, then saves them before the first run. Model weights remain outside the
Sura application package; downloaded files live in the Hugging Face cache.
`sura --show-config` prints effective settings without loading models and
redacts the reference transcript.

## Command-line synthesis

Use `sura say` for direct text-to-speech or a UTF-8 text file. It generates a
uniquely named WAV in the current directory; use `--output` to choose a
specific path. Use a bare quoted prompt to ask a configured LLM; Sura first
asks that model for a short title, then uses a sanitized title as the WAV
filename (adding a number if the name already exists). Title generation is a
separate request and its text is never spoken. If title generation fails, Sura
uses the timestamp filename. You can still override the filename with
`--output`. Sura prints the response as it arrives and feeds sentence chunks
into Qwen while saving the generated speech to WAV.

One-shot commands save both outputs by default: a WAV and a matching `.txt`
file containing the exact text sent to speech synthesis. Set `[tts].save_audio`
or `[tts].save_text` to `false` in TOML, or set `SURA_SAVE_AUDIO=false` or
`SURA_SAVE_TEXT=false`, to disable either output. For one command, use
`--no-save-audio` or `--no-save-text`. Supplying `--output` explicitly saves
audio even if the config disables default audio saving; `--output` cannot be
combined with `--no-save-audio`. Transcript text may be private, so disable
text saving when it should not be written to disk.

For a complete LLM answer as one TTS utterance, add `--batch`. Sura waits for
the LLM to finish before synthesis, then sends the complete response in one
native call rather than splitting at sentence boundaries. It prints simple
collection and frame-count progress, saves one WAV and transcript, and plays
the finished WAV after generation when playback is enabled. This can take
longer before any audio is heard and very long responses may exceed the
selected model/runtime's practical input limits. Without `--batch`, Sura
continues synthesizing and playing sentence segments as response text arrives.
Batch synthesis can use separate CPU settings in TOML:

```toml
[tts.batch]
cpu_threads = 8
cpu_codec_threads = 8
cpu_stream_frames = 4
```

Each value is optional and inherits the matching `[tts]` setting when omitted.
Environment overrides are `SURA_BATCH_CPU_THREADS`,
`SURA_BATCH_CPU_CODEC_THREADS`, and `SURA_BATCH_CPU_STREAM_FRAMES`. These tune
CPU work and native buffering for batch runs; model and voice paths remain
shared, so the model's baseline memory footprint is also shared. Batch mode
prints the complete LLM response after text generation, then reports audio
progress while synthesis runs and prints paths to the finished audio and
transcript. Combine `--batch --background`
to run batch synthesis detached without playing the audio. The command prints
a job ID, expected audio and transcript paths, and log path; follow progress
with the shown `tail -f` command. The title is requested before detaching so
the exact output paths can be reported. `--background` by itself continues to
start the WebSocket server.
WAV and transcript files are first written as hidden `.pending` files next to
their final paths, then published under their normal names only after writing
finishes. Failed synthesis removes the pending WAV and leaves existing files
untouched.

```bash
sura say "Hello there."
sura say story.txt
sura say story.txt --output story.wav
sura say "Hello there." --persona-id sura --emotion-id cheerful
sura "Explain what Docker is"
sura "Explain what Linux is" --batch --persona-id sura --emotion-id calm
sura --output docker-explanation.wav "Explain what Docker is"
```

One-shot commands play generated audio through `ffplay` when it is installed,
and save the same audio as a WAV in the current directory. LLM text appears as
it streams; completed paragraphs are spoken in order when paragraph mode is
enabled. Ask the configured LLM to separate paragraphs with newlines so audio
can start before the full answer is complete. Use `--no-play` to save a WAV
without playback. At the end, Sura prints
the saved path and audio duration. Native Qwen diagnostics are hidden during
normal CLI use so they do not interleave with the streamed text.

The commands use the same environment variables and TOML settings as the
server. Direct `say` mode loads only the Qwen CPU runtime. Prompt mode also
requires an explicitly configured LLM provider, URL, and model. Configure
these in `[llm]` in `sura.toml` or with `SURA_LLM_PROVIDER`, `SURA_LLM_URL`,
and `SURA_LLM_MODEL`. Supported providers are `llama_cpp` (OpenAI-compatible
chat streaming) and `ollama`; `SURA_LLM_API_KEY` optionally supplies a bearer
key to llama.cpp. Keep API keys in the OS environment; `sura setup` does not
copy secrets into TOML. Sura does not probe default ports. `--llm-provider`,
`--llm-url`, and `--llm-model` can override the saved settings for one run.
For safety, `sura --show-config` redacts any configured LLM API key.

Prompt mode adds a built-in narrator system instruction: it asks the LLM for a
focused, conversational answer with short sentences and plain text suitable for
listening. It discourages headings, lists, tables, and other visual formatting.
Add `[llm].instructions` or set `SURA_LLM_INSTRUCTIONS` to add preferences such
as tone or pronunciation; these instructions supplement the narrator defaults.
The `--llm-instructions` option applies extra instructions for one run.

`model` is the model identifier understood by the configured provider, not a
Sura TTS setting or a customizable profile. Sura sends it with the prompt; the
provider uses it to select one of its loaded/available LLMs. Sura does not
discover servers or choose models for you.

For llama.cpp, set the identifier accepted by that server. If you start
`llama-server` with `--alias sura-local`, then `sura-local` is the model ID to
configure. You can ask the running server which IDs it exposes with its
OpenAI-compatible models endpoint (replace the URL with your configured
server URL):

```bash
curl http://127.0.0.1:8080/v1/models
```

Use the returned model ID in Sura's configuration:

```toml
[llm]
provider = "llama_cpp"
base_url = "http://127.0.0.1:8080"
model = "your-model-name"
```

For Ollama, use `provider = "ollama"`, its server URL (commonly
`http://127.0.0.1:11434`), and an installed model tag. List available local
models with:

```bash
curl http://127.0.0.1:11434/api/tags
```

Use one of the returned model names/tags for `model`. These URLs are examples;
Sura does not assume or probe provider ports, and the provider must be running
and reachable at the URL you explicitly configure.

## Emotions and accents

LLM narration guidance and the emotion palette are kept as separate packaged
resources: [`narrator.md`](src/sura/prompts/narrator.md) contains the spoken-
language rules, and [`emotions.toml`](src/sura/prompts/emotions.toml) defines
stable emotion IDs, descriptions, and future TTS instruction hints. Add a new
emotion by adding its generic ID and wording to that catalog. Persona names
and recordings are organized separately under `personas/<persona-id>/`; Sura
discovers its bundled default automatically. Set `tts.personas_dir` or
`SURA_PERSONAS_DIR` to use a custom persona directory. Folder names are persona
IDs, and WAV names are emotion IDs. Set
`tts.default_persona_id` (or `SURA_DEFAULT_PERSONA_ID`) to choose the default
and global neutral fallback. Set `tts.default_emotion_id` or
`SURA_DEFAULT_EMOTION_ID` to select the emotion used when CLI commands or
WebSocket turns omit one; the default is `neutral`. `--emotion-id` overrides
it for one CLI invocation. Accent and dialect are separate voice properties.

For now, the catalog guides how the LLM phrases its answer. The current native
Qwen adapter does not send catalog emotion instructions to the model. Audible
delivery comes from the configured persona reference recording, not catalog
labels. Sura's speech call passes text, language, and reference voice data only
([`speech.py`](src/sura/speech.py)). Qwen3-TTS instruction support depends on
model type: the official guide lists it for CustomVoice and VoiceDesign, while
the Base voice-cloning model does not list instruction control
([Qwen3-TTS model guide](https://github.com/QwenLM/Qwen3-TTS)). A later audio
backend change can map catalog `tts_instruction` values once the CPU GGUF
runtime supports them. Emotion reference recordings should use the same voice
if they are meant to preserve the speaker's accent and identity.

## Text and audio protocol

This section is a quick example; the full request, event, field, limit, and
error-code reference is in
[docs/interface-reference.md](docs/interface-reference.md#websocket-protocol-sura-v1).

Connect to `ws://127.0.0.1:3333/v1/stream`. Sura sends a `ready` JSON message
when connected; it does not synthesize while waiting. An LLM client can start
a streaming turn, send text chunks as they arrive, then end the turn:

```json
{"type":"start","turn_id":"turn-1","persona_id":"sura","emotion_id":"cheerful"}
{"type":"text","turn_id":"turn-1","text":"Hello there."}
{"type":"end","turn_id":"turn-1"}
```

Sura returns binary, mono, 24 kHz `pcm_s16le` audio frames. To stop the current
turn, send `{"type":"stop","turn_id":"turn-1"}`. Sura clears queued text,
stops that turn's audio, acknowledges `turn_stopped`, and remains ready for a
new turn with a new ID. Audio from the stopped turn will not follow the stop
acknowledgement. Only one turn can use the CPU TTS runtime at a time.

An LLM client can keep its WebSocket open while it waits for text or starts a
new turn. This WebSocket service does not launch or discover an LLM; the
optional configured LLM adapter is used only by the command-line prompt mode.

For complete text that is already available, send a one-shot `synthesize`
request instead. By default, Sura streams the PCM frames and saves a WAV in
the directory where the Sura server process was started. The filename is
unique (`sura-<timestamp>-<random>.wav`); the `audio_saved` response gives its
basename. Set `save_wav` to `false` to skip saving, or set it to `true` on a
streaming `start` request to save that turn too. Stopped or failed turns do not
leave partial WAV files.

```json
{"type":"synthesize","turn_id":"sentence-1","text":"Hello there.","save_wav":true}
```

Sura returns `turn_started`, binary PCM audio frames, `audio_saved`, and then
`turn_ended`. It accepts another request on the same connection after that
turn ends. One-shot text is limited to 64 KiB. Both `start` and `synthesize` accept an
optional `persona_id` and `emotion_id`. Persona IDs come from configured
persona folders; omitted values use `tts.default_persona_id` (default `default`)
and `tts.default_emotion_id` (default `neutral`).
Each persona folder must have `neutral.wav`. A missing emotion recording uses
the default persona's neutral WAV; `turn_started` reports the effective
persona and emotion.
Unknown personas or emotion IDs return a protocol error before synthesis.

```bash
python - <<'PY'
import asyncio
import json
import websockets

async def send_text():
    async with websockets.connect("ws://127.0.0.1:3333/v1/stream") as ws:
        print(await ws.recv())  # ready message
        await ws.send(json.dumps({"type": "synthesize", "turn_id": "turn-1", "text": "Hello."}))
        while True:
            message = await ws.recv()
            if isinstance(message, bytes):
                print("received audio frame:", len(message), "bytes")
            else:
                event = json.loads(message)
                if event.get("type") == "audio_saved":
                    print("saved:", event["filename"])
                elif event.get("type") == "turn_ended":
                    break

asyncio.run(send_text())
PY
```

## Project layout

```text
src/sura/                   application code
tests/                      Python tests only
personas/                   configured persona audio and generic emotion catalog
tools/                      fixture listing and release checks
docs/                       architecture, plan, inventory, and release notes
```

The Python package lives under `src/sura/`, distinct from the
repository root. Install the project, then use the `sura` command.

## Personas and emotion samples

Persona WAVs live under `personas/<persona-id>/`; `personas/catalog.json`
contains generic emotion IDs only. The explicitly selected
`personas/default/neutral.wav` is included in the repository and official Sura
application packages as the default fallback voice under its own
[non-commercial license](personas/default/LICENSE.md).
Premade Sura emotion recordings remain local fixtures and are
excluded from source control pending separate release review. Run
`python tools/emotion_voice_fixtures.py` to list available samples. Qwen Base
reflects emotion from the reference recording; these samples do not imply
instruction-based emotion control. A future GitHub release may offer the
samples as a separate optional archive. Extracted speaker/codec conditioning
is cached privately in `~/.cache/sura/voice-references/` (or under
`$XDG_CACHE_HOME`) so unchanged persona WAVs are not decoded and profiled on
every launch. The cache is derived local voice data and should not be committed.

On the first launch after adding a persona or clearing the cache, Sura hashes
each configured WAV and, for each cache miss, decodes/resamples it, extracts
the speaker and codec conditioning, then writes a `.spk`/`.rvq` pair with a
hash-named basename and a private JSON sidecar for `--list-cache`. Later
launches load those files and skip WAV decoding and voice extraction. The cache
is keyed to the WAV content, model
file metadata, and native runtime version, so changed references or models
are reprocessed. To rebuild all cached profiles, run:

```bash
sura --clean-cache
```

This removes only Sura's `voice-references` cache directory. It does not remove
downloaded Qwen models, personas, config, or other application caches. The next
server or synthesis startup rebuilds entries for the configured persona WAVs.
To prepare all configured persona WAVs in advance, run `sura --cache`; it loads
the configured Qwen model and creates any missing profile pairs. Use
`sura --list-cache` to print the cached persona, emotion, reference WAV, and
cache key. Listing and cleaning do not load the Qwen model.

## Project scope

This source supports CPU Qwen TTS through GGUF, incoming text streams over
WebSocket, and optional CLI adapters for explicitly configured local LLM
servers. It intentionally does not include Torch/tensor, ONNX, cloud TTS,
GPU/Vulkan, or unrelated TTS backends. See
[`docs/project-plan.md`](docs/project-plan.md) for the phased plan and
[`AGENTS.md`](AGENTS.md) for contributor and release rules.
