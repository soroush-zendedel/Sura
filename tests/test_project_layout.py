import tomllib
import unittest
from pathlib import Path

from tools.release_guard import COMPONENT_PROFILES


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PACKAGE = ("sura", "src/sura", "sura")


class ProjectLayoutTests(unittest.TestCase):
    def test_application_uses_a_distinct_src_package(self):
        metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(metadata["project"]["name"], "Sura")
        self.assertIn("sura", metadata["project"]["scripts"])
        self.assertTrue((ROOT / "src/sura/app.py").is_file())
        self.assertFalse((ROOT / "Sura").exists())
        self.assertEqual(metadata["tool"]["setuptools"]["packages"]["find"]["where"], ["src"])

    def test_default_voice_is_included_in_app_packages_under_its_license(self):
        metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        bundled = metadata["tool"]["setuptools"]["data-files"]["share/sura/personas/default"]
        self.assertEqual(set(bundled), {"personas/default/neutral.wav",
                                        "personas/default/LICENSE.md"})
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("include personas/default/neutral.wav", manifest)
        self.assertIn("include personas/default/LICENSE.md", manifest)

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
