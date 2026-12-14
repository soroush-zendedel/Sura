import json
import tempfile
import unittest
from pathlib import Path

from tools.emotion_voice_fixtures import list_fixtures


class EmotionVoiceFixtureTests(unittest.TestCase):
    def test_catalog_discovers_only_selected_dataset(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            emotion_root = root / "test-assets/voices/emotions"
            (emotion_root / "sample_set").mkdir(parents=True)
            (emotion_root / "sample_set/catalog-entry.wav").write_bytes(b"wav")
            (emotion_root / "other_set").mkdir()
            (emotion_root / "other_set/other.wav").write_bytes(b"wav")
            (emotion_root / "catalog.json").write_text(json.dumps({
                "version": 1,
                "datasets": [{"id": "sample_set", "directory": "sample_set"}],
            }), encoding="utf-8")

            found = list(list_fixtures(root, dataset="sample_set"))

        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "sample_set")
        self.assertEqual(found[0][1].name, "catalog-entry.wav")


if __name__ == "__main__":
    unittest.main()
