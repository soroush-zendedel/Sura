# Emotion-Based Voice-Profile Selection

## Purpose and status

This document describes an experimental Sura feature: a client selects a
configured voice profile with a stable emotion ID, and Sura uses that profile
for the whole synthesis turn. It follows the existing CPU Qwen GGUF workflow
and does not require model fine-tuning, LoRA, PyTorch, or changes to model
weights.

The feature selects a reference-conditioned voice profile. It does **not** yet
establish that the Base GGUF runtime can reliably render the named emotion.
Treat emotional delivery as an experiment until listening comparisons with the
current model and native runtime demonstrate it. Do not describe profile names
as audible emotion controls before that verification.

## Fit with Sura today

Sura currently has one `QwenSpeech` instance. It loads the configured reference
WAV, converts it to mono 24 kHz audio as needed, extracts one native voice
reference, and reuses its speaker embedding. When a reference transcript is
configured, the adapter also passes the extracted reference codes and
transcript to native streaming. Model loading is already separate from each
turn, and the WebSocket server serializes access to the one CPU runtime.

The emotion catalog at `src/sura/prompts/emotions.toml` guides LLM wording. Its
instruction hints are not currently passed into Qwen. The local
`emotional_wavs` fixture set contains 24 recordings and a matching
`reference_texts.json`; its filenames are a useful candidate vocabulary for
voice-profile IDs. Use those exact IDs for configured profiles. General
wording labels such as `warm` and `reassuring` can remain in the LLM catalog,
but must not imply that a matching voice profile is configured. Accent and
dialect remain separate concepts from emotion.

## Intended behavior

- A configured mapping associates stable profile IDs with reference WAVs and,
  where required by the chosen conditioning strategy, accurate transcripts.
- A turn may specify one profile ID. For streaming, it is selected at `start`
  and remains fixed through `text`, `end`, or `stop`. One-shot synthesis may
  specify the same ID on `synthesize`.
- Omitted IDs select `neutral`, provided a neutral profile is configured.
- Unknown or unavailable IDs produce a clear error before synthesis starts.
- One loaded TTS model serves all profiles. Profile extraction occurs during
  runtime initialization; selecting a profile does not reload the model.
- Existing turn IDs, one-active-turn behavior, audio framing, cancellation, and
  stop acknowledgement guarantees remain in force.

The local fixture set provides a ready-made set for experiments; there is no
need to record samples before testing. Start runtime comparisons with a small,
representative subset including `neutral`, then expand only after verifying
the native API and comparison workflow. Keep fixture filenames as canonical
profile IDs rather than renaming WAV assets. A catalog label without a
matching configured profile may guide LLM wording but cannot be selected as a
voice profile unless configuration maps it explicitly.

## Runtime experiment before interface changes

First verify the installed `qwentts_cpp_cpu` API and the actual structure
returned by `extract_voice_ref()`. In particular, determine whether extracted
profile values can safely be retained and reused, and which of `ref_spk_emb`,
`ref_codes`, and `ref_text` the installed native stream accepts. Do not design
around guessed binding fields.

Compare two strategies using identical synthesis text and recordings from the
same speaker:

1. **Independent profiles:** pass the complete extracted reference profile
   for the selected recording, subject to the native API's supported
   arguments.
2. **Shared identity with emotional reference conditioning:** use the neutral
   speaker embedding with the selected recording's reference codes and its
   matching transcript, only if the binding supports that combination.

Record setup, exact model/runtime versions, commands, and observations. Compare
speaker identity, intelligibility, and whether listeners can distinguish the
intended delivery. Keep the experiment local; user recordings and premade
emotion recordings must remain out of public source and tests. The project
fixture helper can locate premade development recordings where appropriate.

If the native API does not support reuse or the comparisons show no reliable
delivery distinction, keep the feature described as profile selection and
document the limit. Do not add a separate emotion-generation model or backend
as part of this work.

## Configuration direction

Extend the existing TOML configuration rather than replacing current settings
without a migration path. For local experiments, use the matching transcripts
from `reference_texts.json`; deployments may inline them or use a separate
manifest. A possible shape, subject to the runtime experiment, is:

```toml
[tts.voice_profiles.neutral]
reference_wav = "voices/neutral.wav"
reference_text = "Words spoken in the neutral recording."

[tts.voice_profiles.happy]
reference_wav = "voices/happy.wav"
reference_text = "Words spoken in the happy recording."

[tts.voice_profiles.cheerful]
reference_wav = "voices/cheerful.wav"
reference_text = "Words spoken in the cheerful recording."
```

Paths in TOML should follow the current rule and resolve relative to the TOML
file. Keep the current single-reference configuration usable during migration
or provide a clear conversion path. Validate nonempty IDs, readable WAV paths,
profile structure, and required neutral fallback. Preserve the adapter's
existing mono conversion and resampling unless experiments establish a native
runtime requirement for stricter input properties. Transcripts must match the
recorded audio when reference-code conditioning is used.

## Protocol direction

Add an optional `emotion` (or consistently named `profile_id`) field to
`start` and `synthesize`. Choose one field name for the protocol and document
it; the catalog currently calls identifiers emotions, while the implementation
selects voice profiles. Streaming turns capture the choice at `start` so later
text chunks cannot change it.

Example:

```json
{"type":"start","turn_id":"turn-2","emotion":"sad"}
{"type":"text","turn_id":"turn-2","text":"I miss those days."}
{"type":"end","turn_id":"turn-2"}
```

The service validates the ID before acquiring/starting synthesis and reports a
protocol error for unknown or unconfigured profiles. Existing clients that
omit the field retain neutral behavior once a neutral profile is configured.
The one-shot CLI should accept an explicit optional profile selector while
keeping `sura say "text"` behavior predictable.

## Implementation boundaries

- `config.py`: parse and validate profile definitions, resolve TOML-relative
  paths, redact transcript contents in displayed configuration, and handle
  migration from the current single reference.
- `speech.py`: extract profiles from the already loaded native model, retain
  the native profile objects, and stream using a selected profile. Keep the
  Qwen-specific profile arguments inside this adapter.
- `service.py`: capture the selected profile in turn state, validate it at
  turn start, and pass it through synthesis without changing cancellation or
  queue semantics.
- `app.py` and CLI: initialize configured profiles once and expose optional
  one-shot selection.
- `prompts/emotions.toml`: align profile-capable IDs with fixture filenames
  and explain that catalog wording guidance does not itself control audio.
- Tests: use mocked native bindings and WebSocket boundaries for selection,
  defaults, validation, turn persistence, and one-model initialization. Keep
  WAV fixtures outside `tests/` and use the fixture helper for local assets.

## Phasing and acceptance

This is a feature branch and an experiment, not a reason to reorder the
authoritative project phases. Phase 3 still has performance tuning open, and
Phase 4 is the next planned phase. First complete the runtime/API feasibility
experiment and document its findings. Then update `docs/project-plan.md` with
an explicitly scoped feature phase or task before implementing protocol and
configuration changes. Keep each step reviewable and do not stage or commit.

Acceptance for the initial profile-selection implementation:

- Multiple references are extracted once from one loaded CPU Qwen model.
- A configured ID selects its profile consistently for both one-shot and
  streaming turns; omitted ID selects configured neutral.
- Unknown and unconfigured IDs fail clearly before audio generation.
- The selected profile stays fixed for a turn, and stop behavior is unchanged.
- Existing single-reference setup has a documented migration path.
- Focused tests cover configuration and selection; the relevant suite is run
  once and its result is recorded in the project documentation.
- A real CPU comparison records whether profile selection changes perceived
  delivery. Claims about audible emotion remain limited to the evidence.

## Assets and privacy

Reference recordings are local inputs, not application source. Keep the user's
voice private. Keep premade emotion recordings outside public source and out of
`tests/`; preserve their current fixture organization and provenance. Do not
package recordings or model files with the application. A separately labeled
optional release asset would require its own explicit decision and release
review.
