# Sura: phased implementation plan

## Goal

Build Sura as a minimal, GitHub-ready CPU text-to-speech middleware service in
Python that can later be rewritten in Go. An external LLM can push streamed
text to Sura; Sura returns CPU Qwen TTS audio and supports stopping individual
turns. The CLI also offers optional adapters for configured llama.cpp and
Ollama endpoints. Sura never discovers LLM servers or depends on checkout
symlinks or hardcoded machine paths.

The source repository should contain only the code, configuration, docs, and
small focused tests needed to build and use this application. Keep the user's
voice recordings private unless the user explicitly selects an asset for
inclusion. The user has selected `personas/default/neutral.wav` as a repository
asset. Premade Sura emotion recordings remain local fixtures
and must be excluded from public source; they may be distributed separately
only after release review. `tests/` is reserved for test code.

## Working rules

- Complete phases in order and leave each phase's work reviewable.
- The user creates commits. Do not stage or commit files; report suggested
  commit messages only when asked.
- Do not commit the current untracked baseline wholesale. Do not include
  private voice recordings, model weights, local virtual environments,
  symlinks, binaries, build products, or caches in source commits.
- Preserve files while auditing. Classify them as required source, focused
  test, private/local asset, optional release asset, or removable project
  material before moving or deleting anything.
- Add and run only focused verification relevant to the phase. Run it once,
  record the command and result in that phase's docs, and avoid repeated long
  suites. For PyPI publication, follow the stricter release contract in
  `AGENTS.md`.
- Keep the implementation transport- and engine-facing boundaries explicit
  and small. Document interfaces in plain terms so a future Go port can
  reproduce them without inheriting Python framework choices.
- Keep [`interface-reference.md`](interface-reference.md), `README.md`, and
  `sura.example.toml` synchronized with source. The reference covers every
  supported CLI option, configuration/environment parameter, and WebSocket
  request/event, including examples and known runtime limits.

## Phase 0 — inventory and initial source reduction (complete)

**Purpose:** establish what exists, preserve the assets that matter, and reduce
the oversized general-purpose project before making the first project commit.

- [x] Inspect Git status, linked worktrees, file sizes, symlink targets, and
  package/import structure.
- [x] Classify project files and assets as required for Sura's CPU/GGUF TTS,
  useful local fixture, optional future release asset, private/local asset, or
  unrelated project material.
- [x] Remove or relocate unrelated engines, model formats, GPU/Vulkan backends,
  their tests/examples/dependencies, and large binaries/build artifacts that
  are not needed for the planned workflow.
- [x] Keep premade emotion recordings organized and usable for local tests, but
  relocate them outside the public source tree or otherwise ensure they cannot
  enter source archives. Preserve their provenance for a possible separate
  GitHub release asset.
- [x] Keep the user's `reference-audio` private and available locally; ensure
  it and its symlink are excluded from source and release archives.
- [x] Record the current successful LLM-to-Qwen workflow and its required
  settings without hardcoding development paths into the application.
- [x] Write an architecture note, a source inventory/removal record, and a list
  of open compatibility decisions.
- [x] Confirm that the reduced project and packaging rules exclude private user
  audio, premade emotion fixtures, models, symlinks, environments, and generated
  binaries. The explicitly licensed default neutral WAV is a documented asset
  exception.

**Deliverables:** a reduced source tree containing only the current Sura entry
point, the minimum code needed to build the CPU/GGUF TTS workflow,
focused tests/docs, and updated ignore/package rules. Also create
`docs/architecture.md` and `docs/source-inventory.md`; the latter records what
was removed or relocated and where preserved local/release assets live.

**Phase 0 verification:** twelve offline `unittest` cases pass; the module help
command runs; a local CPU Qwen GGUF smoke emitted audio from the user's
reference WAV; source/dependency scans found no Torch, ONNX Runtime, CUDA,
Vulkan, or tensor backend imports/configuration in the application package.

**Historical initial-commit gate:** this cleanup had to be complete before the
first project commit. The gate is complete. The user owns all commits.

## Phase 1 — minimal Python application and configuration

**Purpose:** provide a small launchable application shell with portable
configuration.

- [x] Create a minimal entry point and configuration model for listen address,
  model locations, voice reference, and CPU options.
- [x] Read configuration from CLI/environment/config file in a documented
  precedence order; do not bake in local checkout or home-directory paths.
- [x] Keep the default server bound to loopback, with explicit host/port
  overrides and no machine-specific paths.
- [x] Keep dependencies minimal and avoid importing unrelated engines during
  application startup.
- [x] Add focused config/CLI tests and quick-start documentation.

**Acceptance:** `sura --show-config` prints effective non-secret
configuration, and missing runtime paths produce an actionable diagnostic.
The focused offline suite passes 17 tests:
`PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v`.

## Phase 2 — text-to-audio service, CLI, and turn control

**Purpose:** make the WebSocket service wait for text pushed by an external
LLM client and return audio over a duplex connection. The CLI may also send
prompts to explicitly configured providers; Sura does not discover LLM
servers.

- [x] Define a WebSocket protocol with start, text, end, stop, and turn IDs.
- [x] Accept complete text in one request and optionally save its audio as a
  uniquely named WAV in the server's current working directory.
- [x] Add direct `sura say` and configured LLM prompt CLI modes; stream
  generated response text into Qwen without endpoint discovery.
- [x] Start with portable defaults, load environment/TOML settings, and offer
  interactive setup plus direct text and text-file WAV commands.
- [x] Keep connections idle without synthesizing until a client starts a turn
  and sends text.
- [x] Return bounded mono PCM16 audio frames over the same connection.
- [x] Make stop cancel the active turn, clear queued text, and accept a new
  unique turn ID after acknowledging that no old audio will follow.
- [x] Serialize native TTS access and return a clear busy response to other
  clients rather than loading duplicate model instances.
- [x] Remove automatic LLM endpoint discovery. The WebSocket service remains
  text-in/audio-out; optional CLI adapters use only explicitly configured
  llama.cpp or Ollama endpoints.
- [x] Add a packaged spoken-language narrator prompt and separate emotion
  catalog, with stable IDs and future TTS instruction hints.
- [x] Add mocked protocol, idle, stop, and restart tests; document client use.

**Acceptance:** a WebSocket client can stream text or submit a complete
sentence, receive ordered PCM frames, optionally save a WAV, stop a turn, and
start a fresh turn without a live LLM or model. `sura say` performs direct
one-shot synthesis; a bare prompt uses only an explicitly configured LLM;
no arguments starts the WebSocket server. The focused offline suite passed 17
tests before the CLI LLM adapter and packaged prompt/catalog were added:
`PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v`.
The protocol handler is covered with a mocked WebSocket. Phase 3 subsequently
ran the updated 21-test suite successfully. Live socket binding and live
LLM-provider streaming remain unverified.

## Phase 3 — CPU Qwen GGUF runtime and end-to-end streaming

**Purpose:** verify Sura's real CPU Qwen runtime, configured voice, service
streaming, optional CLI LLM adapters, and stop behavior. This is the next
phase. Keep automatic LLM discovery out of scope.

- [x] Confirm the installed native runtime reports CPU-only operation and
  accepts the configured GGUF model pair; keep GPU/Vulkan execution out.
- [x] Load model and voice paths only from explicit configuration; the smoke
  supplied environment paths and the application contains no developer paths.
- [x] Verify `sura say TEXT` and `sura say file.txt` generate valid WAV files
  using the configured voice and CPU runtime.
- [x] Exercise active-turn cancellation through the WebSocket handler with the
  real Qwen runtime and record first-audio/stop-ack timings.
- [x] Verify a real WebSocket client can stream partial text into Qwen, receive
  ordered PCM frames, and use stop to cancel the active turn. The user's live
  run received PCM before ending the first turn, acknowledged stop, then
  completed a fresh turn on the same connection; see
  [`phase-3-runtime-smoke.md`](phase-3-runtime-smoke.md).
- [x] Verify mocked llama.cpp and Ollama streams and the CLI-to-Qwen sentence
  boundary without probing endpoint ports.
- [x] Add newline-delimited paragraph synthesis as the default CLI and server
  segmentation mode. Each paragraph uses its own native synthesis call while
  preserving one combined CLI WAV or WebSocket turn; document the TOML and
  environment overrides and test long-paragraph safety splitting.
- [x] Verify an explicitly configured live llama.cpp endpoint through the CLI.
  The user's terminal log confirms streamed LLM text reached Qwen and produced
  multiple sentence audio segments; the last turn was stopped with Ctrl+C.
- [x] Add CLI speaker playback, clean streamed text output, native log
  suppression, sentence pauses, and a final WAV/duration report.
- [x] Verify audible playback on a real output device. The user confirmed
  smooth chunk playback after setting the native CPU options to 6/6/4; this
  runner itself has no `/dev/snd` and cannot independently hear output.
- [x] Support the user's `reference-audio` locally for voice cloning tests;
  keep voice setup replaceable for later recordings and emotions.
- [x] Record a CPU thread/quantization performance baseline and current model
  instruction-control capability.
- [ ] Tune thread count and buffering for acceptable realtime factor and
  resource use; current measured generation is slower than real-time.
- [x] Run the focused offline suite once for current changes, including mocked
  configured-LLM stream and prompt-resource boundaries.
- [x] Install the declared server dependency and verify a real WebSocket client
  can connect, stream text, receive PCM, and stop a turn. The local runtime
  has `websockets 17.4` and the user's live run passed; this runner cannot
  open loopback connections.
- [x] Measure first-audio and stop acknowledgement, and record a process
  wall-time/RSS sample plus the exact local smoke commands.
- [x] Document the tested Qwen Base model's lack of emotion instruction input;
  do not mark audible emotion control complete without a compatible model and
  native runtime.

**Acceptance:** configured GGUF/reference assets produce valid CPU audio;
streaming text begins synthesis before the client finishes sending; stop
prevents further frames after its acknowledgement; configured CLI LLM text
flows into TTS; and missing assets/endpoints fail with actionable guidance.
Record verified model-specific emotion limitations instead of implying that
the emotion catalog controls audio.

**Phase 3 progress:** the offline suite and local CPU synthesis checks pass.
The user's terminal log additionally confirms a live llama.cpp-to-Qwen CLI
run, and the user's live WebSocket smoke confirmed streaming, stop, and
same-connection turn reuse. This runner cannot open loopback connections.
This runner has no usable speaker device, so the new CLI playback path could
not be heard here; the same path successfully generated and saved a valid WAV.
Paragraph segmentation is covered by the focused offline tests; real CPU audio
latency and continuity across paragraph calls still depend on the configured
native Qwen runtime and should be checked in a local listening smoke.
See [`phase-3-runtime-smoke.md`](phase-3-runtime-smoke.md) for measurements,
logs, and commands. Phase 3 remains open for physical audio output validation
and performance tuning.

## Phase 4 — source and dependency reduction

**Purpose:** reduce the public source and install footprint after the minimum
workflow is proven; this phase removes any remaining unused material found
after the pipeline implementation. The large initial cleanup must already be
complete in Phase 0.

- [ ] Remove or isolate unrelated engines, model formats, GPU backends,
  examples, tests, and dependencies that are not required by Phases 1–3.
- [ ] Move premade emotion fixtures out of public source while preserving an
  organized local test option and documented replacement path.
- [ ] Exclude private voice samples, model files, symlinks, local servers,
  virtual environments, binaries, caches, and benchmark dumps from source
  distributions.
- [ ] Reduce packaging to the minimal app and runtime requirements; verify a
  clean environment can install and launch it.
- [ ] Update architecture, installation, test, and asset documentation.

**Acceptance:** a clean source checkout contains only the explicitly licensed
default neutral voice and no private user recordings, model weights, local
binaries, or premade emotion recordings; the focused CPU workflow remains
usable without a user-provided voice reference.

## Persona and emotion selection — scoped feature task

**Placement:** scoped after the Phase 3 runtime/API experiment. This feature
work does not reorder Phase 4; source reduction remains independently tracked.

- [x] Discover configured persona folders and their emotion WAVs; require a
  `neutral.wav` for every persona and use optional `reference_texts.json`.
- [x] Extract configured references once from one CPU Qwen model. Use an
  independent reference when that persona has the requested emotion; otherwise
  fall back to `default/neutral.wav` for natural delivery.
- [x] Persist extracted speaker/codec conditioning in a private local cache;
  reuse it across launches and invalidate it when the reference WAV content,
  model file metadata, codebook count, or native runtime version changes.
- [x] Use `persona_id` and `emotion_id` on WebSocket `start`/`synthesize`, and
  `--persona-id`/`--emotion-id` in one-shot CLI commands and as WebSocket server
  defaults. Client fields override server defaults. Capture both IDs for the
  turn.
- [x] Support `tts.default_emotion_id` and `SURA_DEFAULT_EMOTION_ID` for CLI and
  server defaults; explicit `--emotion-id` overrides them.
- [x] Discover and use the bundled default neutral WAV automatically when no
  custom persona directory, voice profile, or legacy reference is configured.
  Include the default WAV with its license in Sura source archives and official
  application packages; keep user-provided voice recordings optional.
- [x] In interactive setup, offer the runtime-compatible Qwen3-TTS Base 0.6B
  Q4_K_M Hugging Face pair when both model paths are missing; declining or a
  failed download falls back to local path entry. Non-interactive startup never
  downloads models without consent.
- [x] Reject unknown personas before synthesis and report the effective
  emotion on `turn_started`; preserve cancellation and stop guarantees.
- [x] Add mocked tests for persona discovery, neutral requirements, fallback,
  turn persistence, CLI selection, and one model initialization. Keep WAVs out
  of `tests/`. The explicitly authorized default WAV is in the repo; premade
  Sura emotion WAVs remain ignored.
- [x] Document the persona directory, protocol, migration path, and test result.

The local CPU experiment covers four Sura emotion references. The user found
both tested conditioning strategies close and preferred independent profiles.
The implementation uses independent conditioning when available and natural
default-persona neutral fallback when a persona lacks the requested emotion.
This avoids cross-persona reference-code transfer, which has not been tested.

**Verification:** `PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v`
passes 35 tests. Real listening evidence is limited to four local Sura emotion
references and one target text.

## Phase 5 — GitHub-ready release layout

**Purpose:** make source and optional audio assets easy to review and release.

- [ ] Define the minimal source archive and confirm generated archives exclude
  all private/local assets and symlinks.
- [ ] Prepare an optional separate archive for premade emotion voices, with
  clear provenance, licensing, and extraction/use instructions.
- [ ] Add a release checklist covering versioning, source archive inspection,
  checksums, focused CPU smoke, and GitHub release notes.
- [x] Add a GitHub Actions workflow that runs the focused suite, builds wheel
  and sdist artifacts, and uploads them without publishing.
- [ ] Document user-provided voice setup and how to add future emotion samples
  locally without placing them in the source repository.
- [ ] Review the final source tree and record artifact sizes.

**Acceptance:** source and optional voice archive are distinct, inspectable
artifacts; publishing the voice archive is opt-in. Do not publish a release
without the user's authorization.

## Phase 6 — Go migration preparation (optional, after Python baseline)

**Purpose:** make a later Go rewrite deliberate and testable rather than
starting before behavior is stable.

- [ ] Record provider/TTS interfaces, configuration semantics, streaming event
  behavior, cancellation, and error cases in language-neutral docs.
- [ ] Capture representative input/output stream fixtures and acceptance
  checks that do not depend on Python internals.
- [ ] Compare Go HTTP/audio/runtime options only when the Python workflow and
  release layout are stable; do not add speculative dependencies now.

**Deliverables:** `docs/portability-contract.md` and Go migration criteria.
An actual Go rewrite is a separately scoped project and commit series.
