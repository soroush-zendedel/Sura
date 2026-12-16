# Sura project handoff

Updated: 2026-12-16

Start with [`../AGENTS.md`](../AGENTS.md) for product, documentation, and
release rules. The authoritative phase checklist is
[`project-plan.md`](project-plan.md); supported user interfaces are listed in
[`interface-reference.md`](interface-reference.md). Runtime evidence is in
[`phase-3-runtime-smoke.md`](phase-3-runtime-smoke.md), and persona decisions
are in [`emotion-profile-handoff.md`](emotion-profile-handoff.md).

## Project goal and interface

Sura is a small CPU-only Python service that accepts text from external clients
and returns Qwen TTS audio. It also offers direct `sura say` synthesis and
optional prompt mode for explicitly configured llama.cpp or Ollama endpoints.
It does not discover LLM servers. The server protocol is `sura.v1` at
`/v1/stream`; turns have explicit IDs and can be stopped. See the interface
reference for every supported CLI flag, setting, protocol field, event, and
error code.

## Current documented behavior

- GGUF model paths are required; interactive first run can offer consent-based
  download of the tested Qwen pair or collect local paths. Non-interactive
  runs do not download.
- `personas/default/neutral.wav` is included with its own license and is
  discovered automatically. A personal reference WAV is optional. Other
  persona directories require `neutral.wav`; missing emotion recordings use
  the default persona's neutral recording.
- CLI/environment/TOML precedence is command line, environment, TOML, then
  built-in defaults.
- The current tested Base runtime does not accept catalog instruction hints
  for synthesis. Emotion names select voice reference recordings and guide LLM
  phrasing; do not describe them as direct instruction controls.
- User-reported live audio and WebSocket checks are recorded in the Phase 3
  smoke note. Keep that evidence distinct from checks run in a restricted
  environment.

## Work status

Read `docs/project-plan.md` before selecting work. It currently tracks Phase 3
runtime tuning and release-layout work separately from the completed persona
selection feature. The user owns commits: preserve workspace changes and do
not stage or commit.

## Helpful commands

```bash
sura --help
sura --show-config
sura setup
sura say "Hello there." --no-play
sura --status
```
