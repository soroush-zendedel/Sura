import json
import tempfile
import unittest
from pathlib import Path

from tools.emotion_voice_fixtures import list_fixtures


class EmotionVoiceFixtureTests(unittest.TestCase):
    def test_catalog_discovers_emotions_under_selected_persona(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            emotion_root = root / "personas"
            (emotion_root / "sample_set").mkdir(parents=True)
            (emotion_root / "sura").mkdir(parents=True)
            (emotion_root / "sura/cheerful.wav").write_bytes(b"wav")
            (emotion_root / "ravi").mkdir()
            (emotion_root / "ravi/neutral.wav").write_bytes(b"wav")
            (emotion_root / "catalog.json").write_text(json.dumps({
                "version": 2,
                "emotion_ids": ["neutral", "cheerful"],
            }), encoding="utf-8")

            found = list(list_fixtures(root, persona="sura"))

        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "sura")
        self.assertEqual(found[0][1].name, "cheerful.wav")


if __name__ == "__main__":
    unittest.main()
