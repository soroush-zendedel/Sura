# Emotion voice-profile feature handoff

Updated: 2026-12-16

Use this note to resume the experimental emotion-based voice-profile work on
the `emotion-based-voice-profile-selection` branch. Read [`../AGENTS.md`](../AGENTS.md)
and [`project-plan.md`](project-plan.md) first. The feature design is in
[`emotion-voice-profile-selection.md`](emotion-voice-profile-selection.md).
The user creates commits; do not stage or commit changes.

## Agreed direction

The client selects a persona and emotion. Persona directory names are stable
persona IDs; WAV stems are generic emotion IDs. Both choices stay fixed for a
turn. The emotion catalog contains no persona names.

The Base GGUF runtime has no instruction channel. The user heard the intended
emotions in the first four-reference comparison and preferred independent
references. Keep claims scoped to those tested recordings.

## Assets and identifiers

The local, ignored fixture folder is `personas/sura/`. It contains emotion-labeled WAVs and
`reference_texts.json`. The recordings remain ignored local fixtures. The user
selected `personas/default/neutral.wav` as the repository's default voice.
Use `python tools/emotion_voice_fixtures.py --persona sura` to enumerate Sura
fixtures. Every discovered persona needs `neutral.wav`.

The packaged prompt catalog, `src/sura/prompts/emotions.toml`, now includes
the fixture-matching labels in addition to the prior general labels (`warm`,
`reassuring`, `serious`, and `sad`). These catalog entries guide LLM wording;
they do not mean a corresponding audio profile is configured or that Qwen
renders the emotion. Some labels are semantically close but not identical
(for example, `sadness` vs. `sad`, `anger` vs. `angry`). Keep fixture IDs
verbatim in the profile mapping and make any aliases explicit.

## Current implementation boundary

The app supports `tts.personas_dir`, which points to a directory of persona
folders. Each folder contains `neutral.wav`, optional emotion-named WAVs, and
optional `reference_texts.json`. If no custom persona directory or voice
reference is configured, Sura discovers its bundled default voice automatically;
user voice references are optional. The legacy single-reference configuration
maps to `<default_persona_id>/neutral`. Default selection comes from
`tts.default_persona_id` or `SURA_DEFAULT_PERSONA_ID`. WebSocket `start` and
`synthesize` accept `persona_id` and `emotion_id`; the CLI uses `--persona-id`
and `--emotion-id` for one-shot synthesis and as defaults when launching the
WebSocket server. Client-supplied per-turn values override server defaults.
Missing emotions fall back to the configured default persona's neutral
reference. Keep ignored local paths intact.

`personas/catalog.json` lists generic emotion IDs only, without persona names.
`tts.default_persona_id` (default `default`, override with
`SURA_DEFAULT_PERSONA_ID`) selects the global neutral fallback.
`tts.default_emotion_id` (default `neutral`, override with
`SURA_DEFAULT_EMOTION_ID`) selects the emotion used when a CLI command or
WebSocket turn omits one. Every persona folder needs `neutral.wav`; a missing
known emotion uses the configured fallback persona's neutral WAV. The user's
ignored `sura.toml` points to the new root `personas/` directory.

## Working-tree changes

The persona discovery, global fallback, fixture helper, protocol, docs, and
tests are working-tree changes. `personas/default/neutral.wav` is explicitly
selected by the user for repository inclusion. Premade `personas/sura/*.wav`
remain ignored local fixtures. Nothing is staged or committed.

## Verification status

- Persona discovery, neutral requirements, fallback resolution, and selection
  are covered by implementation and focused tests; see `docs/project-plan.md`.
- The real CPU comparison covered four IDs and one text. User listening found
  the intended emotions clear, with independent profile conditioning preferred.
- Keep broader audible-emotion claims qualified; other profiles and listening
  conditions have not been compared.

## Native API and CPU comparison (2026-12-16)

- Runtime: `realtimetts-qwen-native-cpu==0.4.2`, `CPU_ONLY=True`; native
  library reports qwentts.cpp commit `4d80a09` (2026-09-27).
- `extract_voice_ref()` returns reusable `VoiceRef` arrays:
  `ref_spk_emb` (`float32`, shape `[1024]`) and `ref_codes` (`int32`, shape
  `[16, T]`). The binding copies both out of native memory.
- `stream()` accepts both arrays and `ref_text`; its validation requires
  `ref_spk_emb` alongside codes and a nonempty transcript with codes. Both
  tested conditioning strategies are therefore supported by the installed
  binding.
- The binding can save/load this reusable conditioning as `.spk` and `.rvq`
  files. Sura now stores them privately under the user's XDG cache (default
  `~/.cache/sura/voice-references/`) and loads them on later process starts.
  Cache keys include WAV content/path, model file metadata, codebook count, and
  native runtime version. A cache hit skips WAV decode/resampling and native
  voice extraction; a changed WAV or model/runtime identity triggers a miss.
- Used the configured local Base Q4_K_M talker and 12 Hz Q4_K_M tokenizer,
  CPU settings 6/6/4, fixture IDs `neutral`, `calm`, `cheerful`, and `anger`,
  each matching transcript from `reference_texts.json`, and identical target
  text: “The meeting starts in ten minutes. I have the notes ready, and we can
  decide what to do next.”
- Generated one PCM16 mono 24 kHz WAV for each ID under each strategy in
  `/tmp/sura-voice-profile-experiment/`. `independent` uses each fixture's
  embedding and codes; `shared_neutral` uses the neutral embedding and each
  fixture's codes. All eight generations completed without API errors.
- The user listened to the outputs and reported that both strategies were
  close and conveyed the correct intended emotion; independent profiles
  sounded somewhat better. This is a positive initial listening result for
  these four fixtures, this target text, and this Base runtime. It is not a
  blinded or repeated evaluation and does not establish results for every
  profile or listening condition. Prefer independent per-profile conditioning
  as the initial implementation default, while keeping the observed
  difference qualified as the user's subjective comparison.
- Generation RTF varied by fixture and strategy (roughly 1.2–2.4 in this run);
  the short, stochastic sample is not a controlled performance benchmark.

Do not treat the fixture set as a distributable asset. Its provenance and
license need review before any separate public release asset is considered.

## Implementation test result

Persona/profile checks cover persona discovery and neutral requirements, one
native model with multiple profiles, persistent profile-cache reuse and WAV
change invalidation, persona/emotion selection, neutral fallback, unknown-ID
rejection, per-turn selection, and stop behavior. Current verification should
be taken from the focused test commands reported for the current work rather
than this historical handoff note.

Real CPU smoke commands:

```bash
venv/bin/python runners/persona_runtime_smoke.py \
  --persona sura --emotion cheerful \
  --output /tmp/sura-persona-cheerful-moved-layout.wav
venv/bin/python runners/persona_runtime_smoke.py \
  --persona default --emotion neutral \
  --output /tmp/sura-default-neutral-moved-layout.wav
```

The first loaded all discovered persona references and generated Sura cheerful
audio; the second generated using the chosen default voice. Both generated
valid mono PCM16 24 kHz WAVs. The Ravi fallback path is covered by mocked
selection tests; real second-persona audio and listening remain open.
