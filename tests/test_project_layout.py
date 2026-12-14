import tomllib
import unittest
from pathlib import Path

from tools.release_guard import COMPONENT_PROFILES


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PACKAGE = ("voice_assistant", "src/voice_assistant", "voice_assistant")


class ProjectLayoutTests(unittest.TestCase):
    def test_application_uses_a_distinct_src_package(self):
        metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(metadata["project"]["name"], "Sura")
        self.assertIn("sura", metadata["project"]["scripts"])
        self.assertTrue((ROOT / "src/voice_assistant/app.py").is_file())
        self.assertFalse((ROOT / "Sura").exists())
        self.assertEqual(metadata["tool"]["setuptools"]["packages"]["find"]["where"], ["src"])

    def test_test_tree_contains_no_audio_assets(self):
        audio_suffixes = {".wav", ".mp3", ".flac", ".ogg"}
        audio_files = [path for path in (ROOT / "tests").rglob("*")
                       if path.is_file() and path.suffix.lower() in audio_suffixes]
        self.assertEqual(audio_files, [])

    def test_release_profiles_match_the_src_package(self):
        self.assertEqual(COMPONENT_PROFILES["Sura"]["packages"], (EXPECTED_PACKAGE,))
        self.assertEqual(COMPONENT_PROFILES["Sura"]["distribution"], "sura")
        self.assertFalse(COMPONENT_PROFILES["Sura"]["publishable"])


if __name__ == "__main__":
    unittest.main()
