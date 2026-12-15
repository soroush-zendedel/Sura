# Sura — Real-Time LLM Speech

Sura receives text streams from external LLM clients and returns CPU Qwen TTS
audio. Its optional command-line mode can also send a prompt to an explicitly
configured llama.cpp or Ollama endpoint, then stream the response into Qwen
TTS. Sura never searches for or discovers LLM servers. It uses Qwen GGUF model
files and does not bundle model weights or voice recordings.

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

## Configure and run

Run `sura` to start the WebSocket server. Sura listens on loopback at port
3333 by default. It reads OS environment variables at startup and automatically
loads `./sura.toml` when that file exists. Pass `--config path.toml` to select
a different file. Settings take precedence in this order: command-line options,
environment variables, TOML, then built-in defaults.

```bash
cp sura.example.toml sura.toml
# Edit sura.toml and replace the example model and reference-audio paths.
# For optional LLM command mode, add an [llm] section from the example file.
sura --show-config
sura
```

Environment variables can be set by the OS or shell before Sura is installed
or launched. Supported names include `SURA_HOST`, `SURA_PORT`,
`QWEN_TALKER_GGUF`, `QWEN_CODEC_GGUF`, `VOICE_REFERENCE_WAV`,
`VOICE_REFERENCE_TEXT`, `VOICE_LANGUAGE`, `QWEN_CPU_THREADS`,
`QWEN_CPU_CODEC_THREADS`, and `QWEN_CPU_STREAM_FRAMES`. Relative paths in TOML
are resolved from that file's directory; environment and CLI
paths are resolved from the working directory. If required model or voice
paths are still missing in an interactive terminal, Sura asks for them once
and saves the completed settings to `./sura.toml` (or to the path selected by
`--config` or `SURA_CONFIG`). Later commands reuse those saved paths.
Alternatively, `sura setup` collects the paths and saves them before the first
run. The setup command does not bundle model files. `sura --show-config` prints effective
settings without loading models and redacts the reference transcript.

## Command-line synthesis

Use `sura say` for direct text-to-speech or a UTF-8 text file. It generates a
uniquely named WAV in the current directory; use `--output` to choose a
specific path. Use a bare quoted prompt to ask a configured LLM; Sura prints
the response as it arrives and feeds sentence chunks into Qwen while saving
the generated speech to WAV.

```bash
sura say "Hello there."
sura say story.txt
sura say story.txt --output story.wav
sura "Explain what Docker is"
sura --output docker-explanation.wav "Explain what Docker is"
```

One-shot commands play generated audio through `ffplay` when it is installed,
and save the same audio as a WAV in the current directory. LLM text appears as
it streams; complete sentences are spoken in order with a short pause between
them. Use `--no-play` to save a WAV without playback. At the end, Sura prints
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

For example, configure llama.cpp with its server URL and the model name it
serves:

```toml
[llm]
provider = "llama_cpp"
base_url = "http://127.0.0.1:8080"
model = "your-model-name"
```

For Ollama, use `provider = "ollama"`, its server URL (commonly
`http://127.0.0.1:11434`), and the installed model name. These examples are
explicit settings; Sura does not assume or probe those ports.

## Emotions and accents

LLM narration guidance and the emotion palette are kept as separate packaged
resources: [`narrator.md`](src/sura/prompts/narrator.md) contains the spoken-
language rules, and [`emotions.toml`](src/sura/prompts/emotions.toml) defines
stable emotion IDs, descriptions, and future TTS instruction hints. Add a new
emotion by adding a profile to that catalog. Accent and dialect are separate
voice properties and should not be mixed into emotion profiles.

For now, the catalog guides how the LLM phrases its answer. The current native
Qwen adapter does not send an emotion instruction to the audio model, so the
catalog does not guarantee audible emotion changes. Sura's current speech call
passes text, language, and reference voice data only
([`speech.py`](src/sura/speech.py)). Qwen3-TTS instruction support depends on
model type: the official guide lists it for CustomVoice and VoiceDesign, while
the Base voice-cloning model does not list instruction control
([Qwen3-TTS model guide](https://github.com/QwenLM/Qwen3-TTS)). A later audio
backend change can map catalog `tts_instruction` values once the CPU GGUF
runtime supports them. Emotion reference recordings should use the same voice
if they are meant to preserve the speaker's accent and identity.

## Text and audio protocol

Connect to `ws://127.0.0.1:3333/v1/stream`. Sura sends a `ready` JSON message
when connected; it does not synthesize while waiting. An LLM client can start
a streaming turn, send text chunks as they arrive, then end the turn:

```json
{"type":"start","turn_id":"turn-1"}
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
turn ends. One-shot text is limited to 64 KiB.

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
test-assets/voices/emotions local-only WAV fixtures and catalog
tools/                      fixture listing and release checks
docs/                       architecture, plan, inventory, and release notes
```

The Python package lives under `src/sura/`, distinct from the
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

This source supports CPU Qwen TTS through GGUF, incoming text streams over
WebSocket, and optional CLI adapters for explicitly configured local LLM
servers. It intentionally does not include Torch/tensor, ONNX, cloud TTS,
GPU/Vulkan, or unrelated TTS backends. See
[`docs/project-plan.md`](docs/project-plan.md) for the phased plan and
[`AGENTS.md`](AGENTS.md) for contributor and release rules.
