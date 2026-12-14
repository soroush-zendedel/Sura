# Local emotion voice fixtures

This tree is separate from `tests/`, which contains Python test code only.
Premade recordings are local-only fixtures and are ignored by Git. They are
not the user's own voice and are excluded from source distributions.

Use the catalog helper to enumerate files:

```bash
python tools/emotion_voice_fixtures.py
python tools/emotion_voice_fixtures.py --dataset emotional_wavs --paths-only
```

Pass a listed WAV to the app's `--voice` option for a local voice-reference
experiment. Check provenance and licensing before attaching any of these files
to a public GitHub release. The user's personal voice remains under the
separate private `reference-audio/` symlink.
