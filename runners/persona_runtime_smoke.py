#!/usr/bin/env python3
"""Synthesize one configured persona/emotion to verify local CPU runtime assets.

Prerequisites: a usable `sura.toml` (or SURA_CONFIG) with Qwen GGUF paths and
`tts.personas_dir`. Success prints the requested/effective emotion and writes a
mono PCM16 WAV to the requested output path.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import soundfile as sf

from sura.config import SUPPORTED_EMOTION_IDS, load_config
from sura.speech import QwenSpeech, quiet_native_output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--persona", help="persona ID (defaults to tts.default_persona_id)")
    parser.add_argument("--emotion", default="neutral", choices=sorted(SUPPORTED_EMOTION_IDS))
    parser.add_argument("--text", default="This is a short persona runtime check.")
    parser.add_argument("--output", type=Path, default=Path("persona-smoke.wav"))
    args = parser.parse_args()

    config = load_config()
    if not config.personas:
        parser.error("configure tts.personas_dir or a legacy voice reference in sura.toml")
    persona_id = args.persona or config.default_persona_id
    if persona_id not in config.personas:
        parser.error(f"unknown configured persona: {persona_id}")
    personas = {persona: {emotion: (voice.reference_wav, voice.reference_text)
                          for emotion, voice in emotions.items()}
                for persona, emotions in config.personas.items()}
    speech = None
    try:
        with quiet_native_output():
            speech = QwenSpeech(config.talker_gguf, config.codec_gguf,
                                config.voice_reference_wav,
                                reference_text=config.voice_reference_text,
                                language=config.language,
                                cpu_threads=config.cpu_threads,
                                cpu_codec_threads=config.cpu_codec_threads,
                                cpu_stream_frames=config.cpu_stream_frames,
                                personas=personas,
                                default_persona_id=config.default_persona_id)
        resolved_persona, resolved = speech.resolve_selection(persona_id, args.emotion)
        frames = []
        with quiet_native_output():
            for frame in speech.stream(args.text, persona_id=persona_id,
                                       emotion_id=args.emotion):
                frames.append(frame)
        import numpy as np
        samples = np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        sf.write(args.output, samples, 24_000, subtype="PCM_16")
        info = sf.info(args.output)
        print(f"persona={persona_id} requested_emotion={args.emotion} "
              f"effective_persona={resolved_persona} effective_emotion={resolved} output={args.output} "
              f"rate={info.samplerate} channels={info.channels} subtype={info.subtype}")
        return 0
    finally:
        if speech is not None:
            speech.close()


if __name__ == "__main__":
    raise SystemExit(main())
