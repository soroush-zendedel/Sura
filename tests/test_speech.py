import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from voice_assistant.speech import QwenSpeech, sentence_fragments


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

    def test_speaker_only_does_not_send_reference_codes(self):
        speech = QwenSpeech.__new__(QwenSpeech)
        speech._voice = SimpleNamespace(ref_spk_emb="speaker", ref_codes="codes")
        speech._reference_text = None
        speech._language = "english"
        speech._native = Mock()
        speech._native.stream.return_value = iter(())
        list(speech.stream("Hello."))
        kwargs = speech._native.stream.call_args.kwargs
        self.assertEqual(kwargs["ref_spk_emb"], "speaker")
        self.assertNotIn("ref_codes", kwargs)
        self.assertNotIn("ref_text", kwargs)


if __name__ == "__main__":
    unittest.main()
