# Emotion-Based Voice-Profile Selection

## Purpose and status

This document describes Sura persona and emotion selection: a client selects
a configured persona and an emotion for a synthesis turn. It follows the existing CPU Qwen GGUF workflow
and does not require model fine-tuning, LoRA, PyTorch, or changes to model
weights.

The feature selects a reference-conditioned voice profile. It does **not** yet
establish that the Base GGUF runtime can reliably render the named emotion.
Treat emotional delivery as an experiment until listening comparisons with the
current model and native runtime demonstrate it. Do not describe profile names
as audible emotion controls before that verification.

## Fit with Sura today

Sura uses one loaded `QwenSpeech` model and extracts all configured persona
references at startup. Persona directories contain one required `neutral.wav`
and optional emotion-named WAVs. Each selected emotion uses its independent
reference when available; if absent, the configured default persona's neutral
reference is used for natural delivery. Model loading remains separate from turns, and the
WebSocket server serializes access to the CPU runtime.

The emotion catalog at `src/sura/prompts/emotions.toml` guides LLM wording. Its
instruction hints are not currently passed into Qwen. The local `sura` persona folder contains 25 recordings and a matching
`reference_texts.json`. WAV stems are generic emotion IDs; the directory name
is the persona ID. General
wording labels such as `warm` and `reassuring` can remain in the LLM catalog,
but must not imply that a matching voice profile is configured. Accent and
dialect remain separate concepts from emotion.

## Intended behavior

- `tts.personas_dir` contains one folder per persona and one WAV per available
  emotion ID. Each persona must contain `neutral.wav`; transcripts are read
  from its optional `reference_texts.json`.
- A turn may specify `persona_id` and `emotion_id`. Both are captured at
  `start` and stay fixed through `text`, `end`, or `stop`; one-shot synthesis
  accepts the same fields.
- Omitted IDs select `tts.default_persona_id` (default `default`) and
  `tts.default_emotion_id` (default `neutral`). Environment variables
  `SURA_DEFAULT_PERSONA_ID` and `SURA_DEFAULT_EMOTION_ID` can set those values;
  CLI flags override them for one invocation. If an emotion is absent for a
  known persona, use the configured default persona's neutral recording.
  Unknown personas fail before synthesis.
- Unknown personas and unknown catalog emotion IDs produce clear errors before
  synthesis. A known emotion missing from a persona falls back to the
  configured default persona's neutral recording without failing the turn.
- One loaded TTS model serves all profiles. Profile extraction occurs during
  runtime initialization; selecting a profile does not reload the model.
- Existing turn IDs, one-active-turn behavior, audio framing, cancellation, and
  stop acknowledgement guarantees remain in force.

Persona directories provide ready-made local references. Keep WAV stems as
canonical emotion IDs. The generic emotion catalog may include labels without
recordings; when a persona lacks the requested WAV, the service uses that
persona's neutral reference and reports this effective emotion.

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

The API supports both tested conditioning strategies. The implementation uses
independent per-emotion conditioning where a recording exists. When it does
not, it falls back to the configured default persona's neutral reference; it does
not borrow another persona's emotion recording.

## Configuration direction

Extend the existing TOML configuration rather than replacing current settings
without a migration path. Persona directories use matching transcripts from
`reference_texts.json`; a possible layout is:

```toml
[tts]
personas_dir = "voices"

# Directory layout:
# voices/sura/neutral.wav
# voices/sura/cheerful.wav (optional)
# voices/sura/reference_texts.json (optional)
# voices/ravi/neutral.wav
# voices/ravi/reference_texts.json (optional)
```

The configured directory resolves relative to the TOML file. Keep the current
single-reference configuration usable during migration. Validate persona and
emotion names, readable WAV paths, transcript manifests, and each persona's
required neutral recording. Preserve the adapter's
existing mono conversion and resampling unless experiments establish a native
runtime requirement for stricter input properties. Transcripts must match the
recorded audio when reference-code conditioning is used.

## Protocol direction

Add optional `persona_id` and `emotion_id` fields to `start` and `synthesize`.
The generic emotion catalog contains no persona names. Persona folder names
are selectable IDs, and each persona's WAV files define which emotion
references it has. Streaming turns capture both values at `start`.

Example:

```json
{"type":"start","turn_id":"turn-2","persona_id":"sura","emotion_id":"sadness"}
{"type":"text","turn_id":"turn-2","text":"I miss those days."}
{"type":"end","turn_id":"turn-2"}
```

The service validates the persona before acquiring/starting synthesis. Unknown
personas and unknown emotion IDs return protocol errors. A known emotion with
no persona WAV selects neutral, and the
`turn_started` response reports `effective_emotion_id` and
`emotion_fallback`. One-shot CLI commands use `--persona-id` and `--emotion-id`
for that synthesis; when starting the WebSocket server, those flags set defaults
for turns whose client messages omit the fields.

## Implementation boundaries

- `config.py`: resolve configured persona directory, discover each persona's
  emotion WAVs and transcript manifest, require neutral, redact transcripts,
  and preserve migration from the single-reference setup.
- `speech.py`: extract each reference once from one native model, select an
  independent emotion reference when available, and fall back to the configured
  default persona's neutral voice otherwise.
- `service.py`: capture persona and emotion at turn start, report effective
  emotion fallback in `turn_started`, and preserve cancellation and queue
  behavior.
- `app.py` and CLI: initialize configured profiles once and expose optional
  one-shot selection and WebSocket server defaults.
- `prompts/emotions.toml`: keep generic emotion IDs and wording guidance
  independent from persona names and recording availability.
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
- A configured persona and available emotion select their reference for both
  one-shot and streaming; omitted IDs select the configured persona and
  emotion defaults.
- Missing emotion references fall back to the configured default persona's
  neutral reference; unknown personas fail clearly before audio generation.
- The selected persona and requested emotion stay fixed for a turn, and stop
  behavior is unchanged. Missing emotions use neutral without failing the turn.
- Existing single-reference setup has a documented migration path.
- Focused tests cover configuration and selection; the relevant suite is run
  once and its result is recorded in the project documentation.
- A real CPU comparison records whether profile selection changes perceived
  delivery. Claims about audible emotion remain limited to the evidence.

## Assets and privacy

Reference recordings are local inputs, not application source. Keep the user's
voice private unless explicitly selected by the user. The user selected
`personas/default/neutral.wav` for repository inclusion. Keep premade Sura
emotion recordings ignored and out of `tests/`; preserve provenance for any
separate release review. Do not
package recordings or model files with the application. A separately labeled
optional release asset would require its own explicit decision and release
review.


## Current implementation status

The implementation uses `tts.personas_dir`, discovers persona folders, and
requires `neutral.wav` in each. WAV stems are emotion IDs; transcripts come
from optional `reference_texts.json`. The old single-reference setting maps to the configured default persona's
neutral voice. WebSocket messages use `persona_id` and `emotion_id`; CLI
options are `--persona-id` and `--emotion-id`; in WebSocket server mode they
set defaults for turns that omit the corresponding fields, while per-turn
client values take precedence. A missing emotion falls back to the configured
default persona's neutral WAV, and `turn_started` reports the effective
persona and emotion. The generic emotion catalog has no persona names.
