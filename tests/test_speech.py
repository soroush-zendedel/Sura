import unittest
import os
import sys
import tempfile
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from sura.speech import (QwenSpeech, clean_voice_cache, list_voice_cache,
                         paragraph_fragments, sentence_fragments)


class SentenceFragmentTests(unittest.TestCase):
    def test_paragraph_fragments_wait_for_newline_and_keep_sentences_together(self):
        self.assertEqual(list(paragraph_fragments(iter([
            "First sentence. Second", " sentence.\n\nNext paragraph.\n",
        ]))), ["First sentence. Second sentence.", "Next paragraph."])

    def test_long_paragraph_splits_at_word_boundaries(self):
        text = "word " * 20
        pieces = list(paragraph_fragments(iter([text]), max_chars=40))
        self.assertEqual(" ".join(pieces), text.strip())
        self.assertTrue(all(len(piece) <= 40 for piece in pieces))

    def test_clean_voice_cache_removes_only_sura_voice_reference_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_root = Path(temp_dir)
            voice_cache = cache_root / "sura" / "voice-references" / "profile-key"
            voice_cache.mkdir(parents=True)
            (voice_cache / "profile.spk").write_bytes(b"speaker")
            (voice_cache / "profile.rvq").write_bytes(b"codes")
            other_cache = cache_root / "sura" / "other-cache"
            other_cache.mkdir()
            (other_cache / "keep.bin").write_bytes(b"keep")

            with patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache_root)}):
                path, count, size = clean_voice_cache()

            self.assertEqual(path, cache_root / "sura" / "voice-references")
            self.assertEqual((count, size), (2, 12))
            self.assertFalse(path.exists())
            self.assertEqual((other_cache / "keep.bin").read_bytes(), b"keep")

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
        class FakeVoiceRef:
            def __init__(self, speaker, codes):
                self.ref_spk_emb = speaker
                self.ref_codes = codes

            def save(self, speaker_path, codes_path):
                Path(speaker_path).write_bytes(self.ref_spk_emb.encode())
                Path(codes_path).write_bytes(self.ref_codes.encode())

        native = Mock()
        native.stream.return_value = iter(())
        native.extract_voice_ref.side_effect = [
            FakeVoiceRef("neutral", "neutral-codes"),
            FakeVoiceRef("cheerful", "cheerful-codes"),
            FakeVoiceRef("updated-cheerful", "updated-cheerful-codes"),
        ]
        native.num_codebooks.return_value = 16
        native.load_voice_ref.return_value = SimpleNamespace(
            ref_spk_emb="cached-speaker", ref_codes="cached-codes")
        binding = SimpleNamespace(CPU_ONLY=True, __version__="0.4.2",
                                  QwenTTS=Mock(return_value=native))
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            talker, codec, neutral, cheerful = [root / name for name in
                ("talker.gguf", "codec.gguf", "neutral.wav", "cheerful.wav")]
            for path in (talker, codec, neutral, cheerful):
                path.touch()
            profiles = {
                "neutral": (neutral, "neutral words"),
                "cheerful": (cheerful, "cheerful words"),
            }
            with patch.dict(os.environ, {"XDG_CACHE_HOME": str(root / "cache")}), \
                    patch.dict(sys.modules, {"qwentts_cpp_cpu": binding}), \
                    patch("sura.speech.sf.read",
                          return_value=(np.ones((8, 1), dtype=np.float32), 24000)) as read_wav:
                speech = QwenSpeech(talker, codec, voice_profiles=profiles)
                self.assertEqual(binding.QwenTTS.call_count, 1)
                self.assertEqual(native.extract_voice_ref.call_count, 2)
                self.assertEqual(read_wav.call_count, 2)
                cache_path, listed = list_voice_cache()
                self.assertEqual(cache_path, root / "cache" / "sura" / "voice-references")
                self.assertEqual({(item["persona_id"], item["emotion_id"]) for item in listed},
                                 {("default", "neutral"), ("default", "cheerful")})
                list(speech.stream("Hello.", persona_id="default", emotion_id="cheerful"))
                self.assertEqual(native.stream.call_args.kwargs["ref_spk_emb"], "cheerful")
                self.assertEqual(native.stream.call_args.kwargs["ref_codes"], "cheerful-codes")
                self.assertEqual(native.stream.call_args.kwargs["ref_text"], "cheerful words")

                speech_again = QwenSpeech(talker, codec, voice_profiles=profiles)
                self.assertEqual(native.extract_voice_ref.call_count, 2)
                self.assertEqual(native.load_voice_ref.call_count, 2)
                self.assertEqual(read_wav.call_count, 2)
                self.assertEqual(speech_again._voices["default"]["cheerful"][0].ref_spk_emb,
                                 "cached-speaker")

                cheerful.write_bytes(b"changed reference audio")
                QwenSpeech(talker, codec, voice_profiles=profiles)
                self.assertEqual(native.extract_voice_ref.call_count, 3)
                self.assertEqual(read_wav.call_count, 3)


if __name__ == "__main__":
    unittest.main()
