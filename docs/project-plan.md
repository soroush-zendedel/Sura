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
voice recordings private. Premade emotion recordings may remain available as
local development fixtures during the transition, but must be excluded from
public source; they can be distributed as a separate optional GitHub release
asset. The emotion fixtures under `test-assets/voices/emotions/` are not the
user's voice; `tests/` is reserved for test code.

## Working rules

- Complete phases in order and make one commit per completed phase.
- At each phase boundary, review `git status` and stage only that phase's files.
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

## Phase 0 — inventory and initial source reduction

**Purpose:** establish what exists, preserve the assets that matter, and reduce
the oversized general-purpose project before making the first project commit.

- [x] Inspect Git status, linked worktrees, file sizes, symlink targets, and
  package/import structure.
- [x] Classify project files and assets as required for the CPU/GGUF assistant,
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
- [x] Confirm that the reduced project and packaging rules exclude user audio,
  emotion fixtures, models, symlinks, environments, and generated binaries.

**Deliverables:** a reduced source tree containing only the current app entry
point, the minimum code needed to continue building the CPU/GGUF workflow,
focused tests/docs, and updated ignore/package rules. Also create
`docs/architecture.md` and `docs/source-inventory.md`; the latter records what
was removed or relocated and where preserved local/release assets live.

**Phase 0 verification:** twelve offline `unittest` cases pass; the module help
command runs; a local CPU Qwen GGUF smoke emitted audio from the user's
reference WAV; source/dependency scans found no Torch, ONNX Runtime, CUDA,
Vulkan, or tensor backend imports/configuration in the application package.

**Initial commit gate:** do not make any commit until this phase is complete
and the unwanted large/general-purpose project material is removed or
relocated. Then make the first commit from the reduced, reviewable source tree:
`refactor: reduce project to CPU GGUF voice assistant baseline`.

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

**Commit:** `feat: add minimal CPU assistant application shell`.

## Phase 2 — inbound text streaming service and turn control

**Purpose:** make Sura wait for text pushed by an external LLM client and
return audio over a duplex connection. Sura owns the speech stream and turn
lifecycle only.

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
- [x] Remove LLM endpoint discovery and generation from Sura.
- [x] Add mocked protocol, idle, stop, and restart tests; document client use.

**Acceptance:** a WebSocket client can stream text or submit a complete
sentence, receive ordered PCM frames, optionally save a WAV, stop a turn, and
start a fresh turn without a live LLM or model. Direct CLI synthesis and
configured LLM prompt mode are also available. The focused offline suite passed
17 tests before the CLI LLM adapter was added:
`PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v`.
The protocol handler is covered with a mocked WebSocket. The available local
environment does not have the declared `websockets` dependency, so binding a
real socket and live CPU inference are verified in Phase 3 after installation.

**Commit:** `feat: add Sura WebSocket text-to-audio service`.

## Phase 3 — CPU Qwen GGUF inference and stop latency

**Purpose:** verify and tune Sura's streaming server against the native CPU
Qwen runtime and configured voice.

- [ ] Use the Qwen CPU native GGUF runtime only; reject or omit GPU/Vulkan
  execution paths from the application.
- [ ] Load model and voice paths only from configuration, never from project
  symlinks or developer-specific paths.
- [ ] Stream incoming text through sentence/chunk handling into Qwen and
  return PCM frames over the WebSocket.
- [ ] Support the user's `reference-audio` locally for voice cloning tests;
  keep voice setup replaceable for later recordings and emotions.
- [ ] Tune and document CPU thread, quantization, buffering, and voice cloning
  settings as configuration rather than hidden defaults.
- [ ] Add focused tests with mocked client/TTS boundaries and a documented local
  smoke procedure for actual audio.
- [ ] Install the declared server dependency and verify a real WebSocket client
  can connect, stream text, receive PCM, and send stop.
- [ ] Measure stop behavior during native inference and record the runtime's
  frame-boundary cancellation limit.

**Acceptance:** text begins synthesis before the client finishes sending,
stop prevents further frames from the cancelled turn, CPU-only mode is
verifiable, and missing model/reference assets fail with explicit guidance.

**Commit:** `feat: stream incoming text through CPU Qwen TTS`.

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

**Acceptance:** a clean source checkout contains no user voice, model weights,
local binaries, or emotion recordings; the focused CPU workflow remains usable.

**Commit:** `refactor: trim project to CPU GGUF voice assistant`.

## Phase 5 — GitHub-ready release layout

**Purpose:** make source and optional audio assets easy to review and release.

- [ ] Define the minimal source archive and confirm generated archives exclude
  all private/local assets and symlinks.
- [ ] Prepare an optional separate archive for premade emotion voices, with
  clear provenance, licensing, and extraction/use instructions.
- [ ] Add a release checklist covering versioning, source archive inspection,
  checksums, focused CPU smoke, and GitHub release notes.
- [ ] Document user-provided voice setup and how to add future emotion samples
  locally without placing them in the source repository.
- [ ] Review the final source tree and record artifact sizes.

**Acceptance:** source and optional voice archive are distinct, inspectable
artifacts; publishing the voice archive is opt-in. Do not publish a release
without the user's authorization.

**Commit:** `build: prepare minimal GitHub release artifacts`.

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
