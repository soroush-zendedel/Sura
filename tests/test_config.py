import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sura.app import main
from sura.config import AppConfig, ConfigError, load_config


class ConfigTests(unittest.TestCase):
    def test_defaults_are_portable_and_localhost_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "empty.toml"
            config_file.write_text("", encoding="utf-8")
            config = load_config(config_path=config_file, environ={})
        self.assertEqual(config, AppConfig())
        self.assertEqual(config.host, "127.0.0.1")
        self.assertEqual(config.port, 3333)

    def test_precedence_is_cli_then_environment_then_toml_then_default(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "sura.toml"
            config_file.write_text(
                '[server]\nport = 9000\n'
                '[tts]\ncpu_threads = 2\ntalker_gguf = "file.gguf"\n',
                encoding="utf-8",
            )
            config = load_config(
                config_path=config_file,
                environ={"SURA_PORT": "9001", "QWEN_CPU_THREADS": "4"},
                overrides={"port": 9002},
            )
        self.assertEqual(config.port, 9002)
        self.assertEqual(config.cpu_threads, 4)
        self.assertEqual(config.talker_gguf, config_file.parent / "file.gguf")

    def test_config_rejects_typo_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "sura.toml"
            config_file.write_text("[tts]\ntalker = 'model.gguf'\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "unknown setting"):
                load_config(config_path=config_file, environ={})
        with self.assertRaisesRegex(ConfigError, "between 1 and 65535"):
            load_config(environ={"SURA_PORT": "70000"})

    def test_show_config_works_without_models_and_redacts_reference_text(self):
        output = io.StringIO()
        with patch.dict("os.environ", {"VOICE_REFERENCE_TEXT": "private transcript"}, clear=True):
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--show-config"]), 0)
        self.assertIn('"port": 3333', output.getvalue())
        self.assertIn('"voice_reference_text": "<configured>"', output.getvalue())
        self.assertNotIn("private transcript", output.getvalue())

    def test_missing_runtime_settings_have_actionable_diagnostic(self):
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "empty.toml"
            config_file.write_text("", encoding="utf-8")
            with patch.dict("os.environ", {"SURA_CONFIG": str(config_file)}, clear=True):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as result:
                        main([])
        self.assertEqual(result.exception.code, 2)
        self.assertIn("QWEN_TALKER_GGUF", stderr.getvalue())
        self.assertIn("VOICE_REFERENCE_WAV", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
