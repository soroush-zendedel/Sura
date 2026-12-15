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

Set paths to the Qwen talker and codec GGUFs and your own reference WAV. Sura
listens on loopback at port 8765 by default. No machine-specific paths are
embedded in the code.

```bash
cat > sura.toml <<'EOF'
[server]
host = "127.0.0.1"
port = 8765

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
sura --config sura.toml
```

Configuration precedence is command-line options, environment variables, the
selected TOML file, then built-in defaults. Set `SURA_CONFIG` to select a TOML
file without `--config`. `sura --show-config` prints effective settings
without loading models; it redacts the reference transcript. Available
environment variables include `SURA_HOST`, `SURA_PORT`, `QWEN_TALKER_GGUF`,
`QWEN_CODEC_GGUF`, `VOICE_REFERENCE_WAV`, `VOICE_REFERENCE_TEXT`,
`VOICE_LANGUAGE`, and `QWEN_CPU_THREADS`. Relative paths in TOML are resolved
from that file's directory; environment and CLI paths are resolved from the
working directory. Use `sura --help` for overrides.

## Text and audio stream protocol

Connect to `ws://127.0.0.1:8765/v1/stream`. Sura sends a `ready` JSON message
when connected; it does not synthesize while waiting. The LLM client starts a
turn, sends text chunks as they arrive, then ends the turn:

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

```bash
python - <<'PY'
import asyncio
import json
import websockets

async def send_text():
    async with websockets.connect("ws://127.0.0.1:8765/v1/stream") as ws:
        print(await ws.recv())  # ready message
        await ws.send(json.dumps({"type": "start", "turn_id": "turn-1"}))
        await ws.send(json.dumps({"type": "text", "turn_id": "turn-1", "text": "Hello."}))
        await ws.send(json.dumps({"type": "end", "turn_id": "turn-1"}))
        while True:
            message = await ws.recv()
            if isinstance(message, bytes):
                print("received audio frame:", len(message), "bytes")
            elif json.loads(message).get("type") == "turn_ended":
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
