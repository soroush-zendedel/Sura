# Sura release contract

- A release must use `tools/release_guard.py publish`; direct `twine upload` is not an accepted release path.
- Build wheel and sdist once from a clean commit. Install that exact wheel in the target runtime, verify the service uses that runtime Python, run the focused runtime smoke, and create a detached Ed25519-signed attestation no more than 30 minutes before publishing those unchanged artifacts.
- The guard must inspect every linked worktree. If any worktree is dirty, stop and reconcile or explicitly preserve its changes; never discard them to make a release pass.
- Do not copy edited Python files directly into `site-packages`. Emergency fixes still go through a locally built wheel and an attestation before deployment is considered complete.
- Run the relevant test suite once before building. The parity guard is intentionally hash-based and fast; do not repeat long suites merely to satisfy it.
- Publication must require the wheel and sdist, a valid `linux-services` signature, matching remote master/tag refs, and an exact PyPI/TestPyPI JSON hash roundtrip. A local publish from Linux evidence must use `--allow-remote-attestation`; never use that option for a local runtime.

# Project goal and implementation rules

Sura is a small, GitHub-ready CPU text-to-speech middleware service. The
current implementation language is Python; keep boundaries and interfaces
simple enough that the application can later be rewritten in Go. Do not treat
this as a general-purpose TTS library.

## Product scope

- Accept text pushed by an external LLM client as a stream and return
  real-time CPU Qwen speech frames to that client. The CLI may also send a
  prompt to an explicitly configured llama.cpp or Ollama endpoint and feed
  its streamed text into Qwen. Never scan for or discover LLM endpoints.
- Keep an idle server connection open while waiting for text. Use per-turn IDs
  and explicit start, text, end, and stop messages. Stopping a turn clears its
  queued text and guarantees no more audio from that turn after the stop
  acknowledgement; the connection can then start a new turn.
- Use GGML/GGUF-compatible model workflows only. TTS must run on CPU. Do not
  add GPU/Vulkan/CUDA or unrelated model-format/backend support.
- Keep machine-specific model paths, local checkout paths, ports beyond
  documented server defaults, and secrets out of source code. Development
  symlinks to models, reference audio, LLM servers, or a virtual environment
  are conveniences only; the app must use configuration.
- Keep LLM adapters optional and isolated from the WebSocket TTS service.
  Bare-prompt CLI mode requires an explicit provider, URL, and model from
  TOML, environment, or command-line options.
- Keep CLI behavior explicit: bare `sura "prompt"` uses the configured LLM;
  `sura say "text"` sends supplied text directly to TTS; no arguments starts
  the WebSocket server. One-shot commands write WAV output in the current
  directory unless `--output` is supplied.
- The packaged narrator prompt and emotion catalog guide LLM wording. The
  current native Qwen adapter does not pass emotion instructions into audio
  synthesis. Do not describe catalog entries as audible emotion controls
  unless the selected CPU GGUF model and native runtime have been verified to
  support them. Keep accent/dialect profiles distinct from emotions.
- Keep dependencies, startup settings, and runtime structure minimal. Avoid
  Python framework coupling where a small standard-library interface suffices.

## Documentation contract

- Treat current source and executable help as authoritative for supported
  behavior. Keep `README.md`, `sura.example.toml`, and
  [`docs/interface-reference.md`](docs/interface-reference.md) in sync with all
  user-visible CLI commands and options, TOML keys, environment variables,
  WebSocket requests/events, limits, and fallbacks.
- When a source change adds, removes, or changes a supported interface, update
  the reference and the relevant quick-start or architecture docs in the same
  work. Include copyable examples and state runtime limitations accurately.
- Document supported product functions (CLI, setup/configuration, and
  WebSocket protocol); private Python helpers and suppressed internal CLI
  flags are implementation details, not public API.
- Keep `docs/project-plan.md` as the phase checklist and update handoff notes
  when the current phase or verification state changes. Do not copy stale
  historical test counts or local paths into current guidance.

## Audio and voice assets

- `reference-audio/` is the user's own voice and is available for local
  development/testing. Keep it out of public source unless the user explicitly
  decides to publish it.
- The explicitly selected `personas/default/neutral.wav` is included with its
  license. Other persona recordings under `personas/` need clear provenance
  and a distribution decision; current Sura emotion recordings are local-only
  and excluded from public source. Keep WAV fixtures out of `tests/`; use the
  fixture catalog/helper where applicable. Do not silently bundle local
  recordings with application/source archives.
- Do not commit model weights, user recordings, virtual environments, compiled
  binaries, build outputs, caches, or local server checkouts as application
  source. Preserve existing user files while auditing; never delete assets
  merely to make the repository smaller without first classifying them.

## Phased work and commit contract

The authoritative checklist, expected deliverables, and acceptance criteria
for each phase are in [`docs/project-plan.md`](docs/project-plan.md). Work one
phase at a time. Complete its checklist, run focused verification once, and
update the phase documentation with the resulting commands, configuration,
and known limits. Read the current plan before choosing the next phase; do not
hardcode a phase status here. The user creates commits; leave completed work
reviewable and do not stage or commit it.

Each phase must leave a usable, understandable state. Prefer moving excluded
assets or obsolete source into a documented quarantine/recovery location
before permanent deletion. Update ignore rules and packaging manifests so
private assets and local symlinks cannot enter source releases by accident.

## Current-workspace caution

Before each phase, inspect `git status` and preserve existing user changes.
Keep the release contract above for any later Python package publication; a
GitHub source/release-asset workflow does not authorize bypassing that
contract for PyPI publication.

## Verification state

The current runtime and phase evidence are recorded in
[`docs/project-plan.md`](docs/project-plan.md),
[`docs/phase-3-runtime-smoke.md`](docs/phase-3-runtime-smoke.md), and
[`docs/emotion-profile-handoff.md`](docs/emotion-profile-handoff.md). Preserve
the distinction between user-reported live checks and checks reproducible in
the current runner. The tested Base GGUF runtime reports no instruction
channel; the emotion catalog does not establish instruction-based audible
emotion control.

## Reusable runners

- Put repeatable local smoke checks, diagnostics, and one-off workflow scripts
  in the root `runners/` directory, with one purpose per script and a clear
  filename. Keep test code in `tests/`; runners are executable user workflows,
  not substitutes for focused unit tests.
- Make Python runners runnable from the project root using `python3
  runners/<script_name>.py`. A runner that imports the source package should
  add the repository's `src/` directory to `sys.path` itself so this command
  works without an editable install.
- Each runner should explain its prerequisites and what success looks like,
  avoid embedding machine-specific asset paths or secrets, and use configured
  defaults or explicit environment/CLI inputs. Record runner commands and
  meaningful results in the relevant phase documentation.
- Preserve existing runner files and user changes; do not stage or commit.
