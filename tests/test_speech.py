import unittest
import sys
import tempfile
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from sura.speech import QwenSpeech, sentence_fragments


class SentenceFragmentTests(unittest.TestCase):
    def test_complete_sentences_and_tail(self):
        self.assertEqual(
            list(sentence_fragments(iter(["One.", " Two", "? trailing"]))),
            ["One.", "Two?", "trailing"],
        )

    def test_long_text_splits_at_word_boundaries(self):
        text = "word " * 50
        pieces = list(sentence_fragments(iter([text]), max_chars=40))
        self.assertEqual(" ".join(pieces), text.strip())
        self.assertTrue(all(len(piece) <= 40 for piece in pieces))

    def test_missing_persona_emotion_falls_back_to_neutral_reference(self):
        speech = QwenSpeech.__new__(QwenSpeech)
        speech._voices = {
            "default": {"neutral": (SimpleNamespace(ref_spk_emb="default-speaker", ref_codes="default-codes"), None)},
            "sura": {"neutral": (SimpleNamespace(ref_spk_emb="speaker", ref_codes="codes"), None)},
        }
        speech._language = "english"
        speech._default_persona_id = "default"
        speech._native = Mock()
        speech._native.stream.return_value = iter(())
        self.assertEqual(speech.resolve_selection("sura", "cheerful"), ("default", "neutral"))
        list(speech.stream("Hello.", emotion_id="cheerful"))
        kwargs = speech._native.stream.call_args.kwargs
        self.assertEqual(kwargs["ref_spk_emb"], "default-speaker")
        self.assertNotIn("ref_codes", kwargs)
        self.assertNotIn("ref_text", kwargs)

    def test_profiles_are_extracted_once_from_one_native_model(self):
        native = Mock()
        native.stream.return_value = iter(())
        native.extract_voice_ref.side_effect = [
            SimpleNamespace(ref_spk_emb="neutral", ref_codes="neutral-codes"),
            SimpleNamespace(ref_spk_emb="cheerful", ref_codes="cheerful-codes"),
        ]
        binding = SimpleNamespace(CPU_ONLY=True, QwenTTS=Mock(return_value=native))
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            talker, codec, neutral, cheerful = [root / name for name in
                ("talker.gguf", "codec.gguf", "neutral.wav", "cheerful.wav")]
            for path in (talker, codec, neutral, cheerful):
                path.touch()
            with patch.dict(sys.modules, {"qwentts_cpp_cpu": binding}), \
                    patch("sura.speech.sf.read", return_value=(np.ones((8, 1), dtype=np.float32), 24000)):
                speech = QwenSpeech(talker, codec, voice_profiles={
                    "neutral": (neutral, "neutral words"),
                    "cheerful": (cheerful, "cheerful words"),
                })
            self.assertEqual(binding.QwenTTS.call_count, 1)
            self.assertEqual(native.extract_voice_ref.call_count, 2)
            list(speech.stream("Hello.", persona_id="default", emotion_id="cheerful"))
            self.assertEqual(native.stream.call_args.kwargs["ref_spk_emb"], "cheerful")
            self.assertEqual(native.stream.call_args.kwargs["ref_codes"], "cheerful-codes")
            self.assertEqual(native.stream.call_args.kwargs["ref_text"], "cheerful words")


if __name__ == "__main__":
    unittest.main()
