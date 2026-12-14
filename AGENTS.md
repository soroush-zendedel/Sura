# Sura release contract

- A release must use `tools/release_guard.py publish`; direct `twine upload` is not an accepted release path.
- Build wheel and sdist once from a clean commit. Install that exact wheel in the target runtime, verify the service uses that runtime Python, run the focused runtime smoke, and create a detached Ed25519-signed attestation no more than 30 minutes before publishing those unchanged artifacts.
- The guard must inspect every linked worktree. If any worktree is dirty, stop and reconcile or explicitly preserve its changes; never discard them to make a release pass.
- Do not copy edited Python files directly into `site-packages`. Emergency fixes still go through a locally built wheel and an attestation before deployment is considered complete.
- Run the relevant test suite once before building. The parity guard is intentionally hash-based and fast; do not repeat long suites merely to satisfy it.
- Publication must require the wheel and sdist, a valid `linux-services` signature, matching remote master/tag refs, and an exact PyPI/TestPyPI JSON hash roundtrip. A local publish from Linux evidence must use `--allow-remote-attestation`; never use that option for a local runtime.

# Project goal and implementation rules

This repository is being reshaped into a small, GitHub-ready CPU voice
assistant. The current implementation language is Python; keep boundaries and
interfaces simple enough that the application can later be rewritten in Go.
Do not treat this as a general-purpose TTS library.

## Product scope

- Stream text from a reachable local LLM HTTP service into CPU Qwen TTS.
- Support local `llama.cpp` and Ollama services through their streaming APIs.
  Check their conventional local endpoints at startup, allow configuration or
  environment overrides, and report a clear actionable error when unavailable.
- Use GGML/GGUF-compatible model workflows only. TTS must run on CPU. Do not
  add GPU/Vulkan/CUDA or unrelated model-format/backend support.
- Keep machine-specific model paths, local checkout paths, ports beyond
  documented service defaults, and secrets out of source code. Development
  symlinks to models, reference audio, `llama.cpp`, or a virtual environment
  are conveniences only; the app must use configuration or service discovery.
- Keep dependencies, startup settings, and runtime structure minimal. Avoid
  Python framework coupling where a small standard-library interface suffices.

## Audio and voice assets

- `reference-audio/` is the user's own voice and is available for local
  development/testing. Keep it out of public source unless the user explicitly
  decides to publish it.
- Existing premade emotion recordings under
  `test-assets/voices/emotions/` are not the user's voice. Keep WAV files out
  of `tests/`; use the fixture catalog/helper to locate them. They may be used
  as organized development fixtures, but must not be part of public source. If
  desired, package them as a separate, clearly labeled GitHub release asset;
  do not silently bundle them with the application or source archive. The user
  may replace them with their own emotion recordings later.
- Do not commit model weights, user recordings, virtual environments, compiled
  binaries, build outputs, caches, or local server checkouts as application
  source. Preserve existing user files while auditing; never delete assets
  merely to make the repository smaller without first classifying them.

## Phased work and commit contract

The authoritative checklist, expected deliverables, and acceptance criteria
for each phase are in [`docs/project-plan.md`](docs/project-plan.md). The first
phase is an inventory and source reduction: remove or relocate the unwanted
engines, backends, binaries, and other large project material before making
the initial project commit. Do not create a documentation-only or untouched
baseline commit ahead of that cleanup. After the initial reduced baseline,
work one phase at a time. Before each phase commit, complete its checklist,
run its focused verification once, and update the phase's documentation with
the resulting commands, configuration, and known limits. Create one
reviewable commit per completed phase, with a message naming the phase. Do not
commit unfinished work or unrelated existing files. The repository may
contain untracked baseline files during planning; inspect and preserve them
rather than staging everything indiscriminately.

Each phase must leave a usable, understandable state. Prefer moving excluded
assets or obsolete source into a documented quarantine/recovery location
before permanent deletion. Update ignore rules and packaging manifests so
private assets and local symlinks cannot enter source releases by accident.

## Current-workspace caution

The repository was recently initialized and may have no commits yet. Before
any cleanup or commit, inspect `git status`, linked worktrees, symlinks, and
the files that are actually present. Keep the existing release contract above
for any later Python package publication; a GitHub source/release-asset
workflow does not authorize bypassing that contract for PyPI publication.
