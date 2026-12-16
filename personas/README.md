# Voice personas

This directory contains configured TTS reference personas. Folder names are
persona IDs; WAV stems are generic emotion IDs. `catalog.json` lists the
generic emotion vocabulary and contains no persona names.

`default/neutral.wav` is the project's default fallback voice. Each other
persona must also have `neutral.wav`. If a known emotion has no WAV for the
selected persona, Sura uses `default/neutral.wav` and reports the effective
persona and emotion in `turn_started`.

The `sura/` recordings are local premade development fixtures. They remain
out of public source and `tests/` pending a separate asset-release decision.
The user's explicitly selected `default/neutral.wav` is intentionally kept in
the repository under its own [asset license](default/LICENSE.md); the project
Apache license applies to source code, not that recording. Qwen models and reference files are configured through
`sura.toml`; a persona folder is discovered at startup when it is below the
configured `tts.personas_dir`.

List locally available recordings with:

```bash
python tools/emotion_voice_fixtures.py
python tools/emotion_voice_fixtures.py --persona sura --paths-only
```
