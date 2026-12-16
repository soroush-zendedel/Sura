# Emotion voice-profile feature handoff

Updated: 2026-12-16

Use this note to resume the experimental emotion-based voice-profile work on
the `emotion-based-voice-profile-selection` branch. Read [`../AGENTS.md`](../AGENTS.md)
and [`project-plan.md`](project-plan.md) first. The feature design is in
[`emotion-voice-profile-selection.md`](emotion-voice-profile-selection.md).
The user creates commits; do not stage or commit changes.

## Agreed direction

Sura will eventually let a client select a configured voice profile with a
stable emotion ID. The ID is associated with a reference recording and remains
fixed for the whole turn. Sura owns profile selection; the TTS adapter owns
rendering. The WebSocket protocol should not expose Qwen-specific profile
details.

This remains experimental. The current Base GGUF runtime has no instruction
channel, and profile references have not yet been shown to reliably produce
audible emotional delivery. Call this **voice-profile selection** until the
real CPU comparisons support stronger claims.

## Assets and identifiers

The local, ignored fixture dataset is
`test-assets/voices/emotions/emotional_wavs/`. It contains one speaker's
emotion-labeled WAVs and `reference_texts.json`, with a transcript for each
recording. The files are local-only and must stay out of public source and
`tests/`. Use `python tools/emotion_voice_fixtures.py --dataset emotional_wavs`
to enumerate them. The fixture filenames are the selected candidate profile
IDs; do not rename the recordings.

The packaged prompt catalog, `src/sura/prompts/emotions.toml`, now includes
the fixture-matching labels in addition to the prior general labels (`warm`,
`reassuring`, `serious`, and `sad`). These catalog entries guide LLM wording;
they do not mean a corresponding audio profile is configured or that Qwen
renders the emotion. Some labels are semantically close but not identical
(for example, `sadness` vs. `sad`, `anger` vs. `angry`). Keep fixture IDs
verbatim in the profile mapping and make any aliases explicit.

## Current implementation boundary

The app still supports one `tts.voice_reference_wav` and
`tts.voice_reference_text`. `QwenSpeech` loads one reference, converts it to
mono 24 kHz, extracts one voice reference, and reuses it. There is no
`[tts.voice_profiles.*]` parser, per-turn profile field, or CLI profile option
yet. The ignored local `sura.toml` was not changed; preserve its model and
private voice paths. The tracked `sura.example.toml` remains on the currently
supported single-reference schema.

The fixture catalog at `test-assets/voices/emotions/catalog.json` has a local
uncommitted edit selecting the `emotional_wavs` dataset. Preserve that edit.
Its JSON was checked after the user fixed a trailing comma.

## Changes already present on the branch

- `docs/emotion-voice-profile-selection.md` describes the design and proposed
  migration, runtime experiment, protocol behavior, boundaries, and privacy
  rules.
- `src/sura/prompts/emotions.toml` has added fixture-matching prompt labels.
- `test-assets/voices/emotions/catalog.json` reflects the selected local
  fixture dataset; it was already modified by the user.
- `sura.example.toml` has a small edit; review it in `git diff` before deciding
  whether it is intended or should be retained.

These are working-tree changes, not committed. Inspect `git status` before
editing, and preserve all existing changes.

## Next steps

1. Inspect the installed `qwentts_cpp_cpu` version and `extract_voice_ref()`
   return type. Confirm which values can be retained and which arguments
   `stream()` actually accepts.
2. Run a local CPU experiment with the existing fixtures, starting with
   `neutral` plus a few varied labels. Compare complete independent profiles
   with shared neutral speaker embedding plus selected reference codes, only
   where the actual native API supports both. Use identical synthesis text,
   accurate matching transcripts, and record commands, versions, and
   observations.
3. Decide the profile ID field name and alias policy. Preserve fixture IDs as
   profile IDs even if catalog wording uses related terms.
4. Once feasible, update the authoritative `docs/project-plan.md` with an
   explicitly scoped phase/task. Phase 3 still has performance work open and
   Phase 4 is next; do not silently reorder the project phases.
5. Implement profile config with TOML-relative paths and a documented path
   from the existing single-reference configuration. Initialize profiles
   against one model instance; add profile selection to one-shot and streaming
   turns; preserve stop guarantees and model serialization.
6. Add focused mocked tests for configuration, default neutral, unknown IDs,
   turn persistence, one-shot selection, and one model initialization. Keep
   audio assets out of `tests/`. Run the relevant focused suite once and
   record the result and real-runtime limits in the phase documentation.

Do not treat the fixture set as a distributable asset. Its provenance and
license need review before any separate public release asset is considered.
