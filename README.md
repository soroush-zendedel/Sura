# Sura — Real-Time LLM Speech

Sura waits for a text stream from an external LLM, sends incoming text to CPU
Qwen TTS, and streams PCM audio back to the client. Sura does not prompt,
connect to, or manage an LLM. It uses Qwen GGUF model files and does not bundle
model weights or voice recordings.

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
sura --show-config
sura
```

Environment variables can be set by the OS or shell before Sura is installed
or launched. Supported names include `SURA_HOST`, `SURA_PORT`,
`QWEN_TALKER_GGUF`, `QWEN_CODEC_GGUF`, `VOICE_REFERENCE_WAV`,
`VOICE_REFERENCE_TEXT`, `VOICE_LANGUAGE`, and `QWEN_CPU_THREADS`. Relative
paths in TOML are resolved from that file's directory; environment and CLI
paths are resolved from the working directory. If required model or voice
paths are still missing in an interactive terminal, Sura asks for them.
`sura setup` collects the paths and saves them to `./sura.toml`. The setup
command does not bundle model files. `sura --show-config` prints effective
settings without loading models and redacts the reference transcript.

## One-shot WAV generation

Pass text directly or give Sura a UTF-8 text file. It generates a uniquely
named WAV in the current directory; use `--output` to choose a specific path.

```bash
sura "Hello there."
sura story.txt
sura story.txt --output story.wav
```

The command uses the same environment variables and TOML settings as the
server. It loads the local Qwen CPU runtime directly and does not start a
WebSocket server for one-shot synthesis.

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
new turn. Sura never launches or manages the LLM.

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

This source supports CPU Qwen TTS through GGUF and incoming text streams over
WebSocket. LLM prompting and generation happen outside Sura. It intentionally
does not include Torch/tensor, ONNX, cloud TTS, GPU/Vulkan, or unrelated TTS
backends. See
[`docs/project-plan.md`](docs/project-plan.md) for the phased plan and
[`AGENTS.md`](AGENTS.md) for contributor and release rules.
