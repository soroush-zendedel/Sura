# Sura project handoff

Updated: 2026-12-15

Use this note to resume work in Codex. Read [`../AGENTS.md`](../AGENTS.md) for
the project and release rules, then read [`project-plan.md`](project-plan.md)
for the phase checklist. The detailed Phase 3 runtime notes are in
[`phase-3-runtime-smoke.md`](phase-3-runtime-smoke.md).

## Project goal

Sura is a small CPU-only Python middleware that turns text from an explicitly
configured LLM into Qwen TTS audio. It does not generate/manage LLM responses
except for its optional prompt CLI mode, and it does not discover providers.
It should accept streaming text, produce audio incrementally, support stopping
an active turn, and offer simple one-shot speech that saves a WAV. Keep model
weights, private voice recordings, local builds, virtual environments, and
logs out of the source tree. The user makes commits; do not stage or commit.

## Current state

Phase 3 is in progress. Completed work includes CPU GGUF synthesis, live
llama.cpp prompt-to-Qwen CLI flow (confirmed by the user's terminal log),
sentence-by-sentence playback and WAV saving, cleaner terminal output, and
per-turn cancellation coverage through a mocked WebSocket transport. The user
confirmed that streamed chunks now play smoothly with the CPU settings below.

The user's local ignored `sura.toml` contains relative paths to the model and
reference-audio symlinks. The interactive first-run prompt now saves missing
paths there automatically. Do not replace those local paths with machine paths
in tracked files.

## Recent streaming fix

The installed `realtimetts-qwen-native-cpu==0.4.2` binding supports the
settings below. They are defaults, are written into the example config, and
can be overridden in TOML, environment variables, or CLI flags:

```toml
cpu_threads = 6
cpu_codec_threads = 6
cpu_stream_frames = 4
```

Environment names are `QWEN_CPU_THREADS`, `QWEN_CPU_CODEC_THREADS`, and
`QWEN_CPU_STREAM_FRAMES`. The user reports that 6/6/4 removes gaps between
played chunks while the saved WAV remains clean.

Prompt and `say` modes now send generated frames to `ffplay` when available,
save the same audio as a WAV, insert short sentence pauses, suppress native
Qwen diagnostics, and print a final path/duration report. Pass `--no-play` for
file-only output. The agent runner has no `/dev/snd`, so it could not hear or
independently verify the user's output device.

## Remaining Phase 3 work

- Verify a real Sura WebSocket client can connect, stream text, receive ordered
  PCM, and stop a turn.
- Revisit CPU throughput/RAM measurements with controlled comparisons; older
  measurements predate the 6/6/4 settings and showed generation slower than
  real time.
- Keep the tested Base model's emotion limitation clear: its native runtime
  reports no emotion instruction channel. The emotion catalog currently guides
  LLM wording, not audible emotion control.

This runner cannot bind loopback sockets, lacks the `websockets` package, and
cannot resolve the package index. The local llama.cpp server and models exist,
and the user already ran the live LLM CLI outside this runner. Run the real
WebSocket smoke in the user's normal environment when continuing.

## Helpful commands

```bash
sura --show-config
sura "Explain the Linux kernel"
sura --no-play "Explain the Linux kernel"
PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v
```

The current working tree has uncommitted phase work. Preserve it and let the
user decide when to stage or commit.
