# Phase 3 runtime smoke (in progress)

## Environment and model

- Native package: `realtimetts-qwen-native-cpu==0.4.2`.
- Native runtime reports `CPU_ONLY=True` and loads the talker on CPU.
- Tested model pair: Qwen3-TTS 0.6B Base, `Q4_K_M`, with the 12 Hz tokenizer
  GGUF; reference input: the local `reference-audio/reference.wav` symlink.
- Smoke paths came from environment variables, not application defaults or
  embedded checkout paths: `QWEN_TALKER_GGUF`, `QWEN_CODEC_GGUF`, and
  `VOICE_REFERENCE_WAV`.
- An earlier benchmark selected six CPU threads when `QWEN_CPU_THREADS=0`
  (automatic), before the streaming settings below were configured.
- The updated CLI and server pass `cpu_threads=6`, `cpu_codec_threads=6`, and
  `cpu_stream_frames=4` by default, matching the user's known-good streaming
  settings. A short no-play synthesis confirmed that the installed native
  runtime accepts these values and produces a valid WAV; audible chunk timing
  remains unverified in this runner because it has no sound device.
- Native output identifies the model as `variant=base` and reports
  `N_instruct=0`. This runtime path does not accept an emotion instruction.

## Offline verification

Command:

```bash
PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v
```

Result: 21 tests passed. The added LLM tests mock both configured provider
protocols and the CLI-to-Qwen sentence boundary; they do not contact an LLM
server.

## Direct synthesis

Both `sura say TEXT` and `sura say file.txt` generated WAV files using the
configured CPU model and local reference audio. `soundfile.info` reported
mono, 24 kHz, PCM16 for both outputs. Smoke WAVs were written under `/tmp`, not
into the source tree.

Representative command (set the three path variables to the local assets):

```bash
QWEN_TALKER_GGUF=/path/to/qwen-talker.gguf \
QWEN_CODEC_GGUF=/path/to/qwen-tokenizer.gguf \
VOICE_REFERENCE_WAV=/path/to/reference.wav \
PYTHONPATH=src venv/bin/python -m sura say "Hello there." \
  --output /tmp/sura-smoke.wav
```

## Streaming and stop observation

The service handler was exercised with a fake WebSocket transport and the real
Qwen runtime. This checks native generation and cancellation through Sura's
handler, but it does not verify a real network socket.

- First binary audio frame after a complete text message: about 321 ms.
- `turn_stopped` acknowledgement after sending stop: about 254 ms.
- Audio frames after the stop acknowledgement: zero.

The stop time includes the mocked transport and this machine's scheduling. The
native call can only stop at a frame boundary; this run observed cancellation
without allowing the next generated frame to be sent.

## CPU timing and memory sample

One earlier automatic-thread CLI run selected six threads and reported:

- Native first-frame latency: 160 ms.
- Native generation time: 3.86 s for 2.72 s of output audio (RTF 1.42).
- Whole-process wall time: 7.52 s.
- Peak resident memory: 3,203,612 KiB (about 3.05 GiB).

One exploratory two-thread run reported RTF 2.76 for 4.40 s of generated audio
and peak resident memory of 3,204,432 KiB. Generated speech lengths differed,
so these are not controlled benchmark comparisons. The current 6/6/4 settings
were selected to prevent gaps in live chunk playback; they have not been
compared in a controlled performance benchmark. The earlier measured
end-to-end generation was slower than real-time, despite producing its first
frame promptly.

## Blockers and remaining checks

- The local llama.cpp CPU build is present at
  `llama.cpp/build-cpu/bin/llama-server`, and the Qwen 0.5B GGUF is present
  under `models/qwen2.5-0.5b/`. Launch attempts on loopback ports 8080 and
  18080 could not bind. A direct Python bind to an OS-selected loopback port
  returned `PermissionError: Operation not permitted`; `llama-cli` also failed
  while trying to obtain a server port. The execution sandbox blocks sockets,
  so no local server could be started here. No existing process was stopped.
- The venv and system Python do not have `websockets` installed. Installing
  `websockets>=14,<18` failed because package-index DNS could not resolve. A
  real Sura WebSocket connect/stream/stop smoke is therefore still outstanding.
- The user's `logs/new-log.log` confirms a live configured llama.cpp response
  streamed through the CLI into Qwen. The native Qwen logs initially cluttered
  the terminal; the CLI now suppresses them during ordinary use.
- The user confirmed smooth audio chunk playback after applying the native
  6/6/4 CPU settings. The agent runner itself cannot verify speaker output
  because it has no `/dev/snd` and denies audio-device access.
- Audible emotion control is unverified and unavailable through the tested
  Base runtime path. The emotion catalog currently guides LLM wording only.

To finish the live checks in an environment that permits loopback sockets,
start the existing CPU server explicitly:

```bash
llama.cpp/build-cpu/bin/llama-server \
  --model "$PWD/models/qwen2.5-0.5b/qwen2.5-0.5b.gguf" \
  --alias sura-local --host 127.0.0.1 --port 18080 \
  --threads 2 --threads-batch 2 --ctx-size 2048 --parallel 1
```

Then configure `SURA_LLM_PROVIDER=llama_cpp`,
`SURA_LLM_URL=http://127.0.0.1:18080`, and
`SURA_LLM_MODEL=sura-local`, alongside the three Qwen TTS environment paths,
and run `sura "Explain the Linux kernel"`. Install the declared `websockets`
dependency in that same runtime before the real WebSocket smoke.

Phase 3 remains in progress until those live checks run successfully.

## CLI audio and terminal follow-up

The user's `logs/new-log.log` confirms that the configured llama.cpp prompt
streamed text into Qwen and generated several sentence segments. It also shows
why the earlier experience looked broken: native Qwen diagnostics were
interleaved with the response, and the CLI only wrote a WAV; it did not attempt
speaker playback. The final turn was stopped with Ctrl+C.

The CLI now sends each generated PCM frame to `ffplay` when available, writes
the same frames to the WAV, inserts a short pause between sentences, hides
native diagnostics during generation, and prints the output path and duration.
`--no-play` keeps file-only behavior. A short local synthesis verified the
updated path and produced a non-silent 24 kHz WAV. Audible output could not be
verified here: `/dev/snd` is absent and this runner's `ffplay` audio backend is
denied access. The playback process is bounded so that unavailable audio
hardware does not prevent WAV generation.
