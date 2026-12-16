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
                '[tts]\ncpu_threads = 2\ntalker_gguf = "file.gguf"\n'
                'default_emotion_id = "cheerful"\n',
                encoding="utf-8",
            )
            config = load_config(
                config_path=config_file,
                environ={"SURA_PORT": "9001", "QWEN_CPU_THREADS": "4",
                         "SURA_DEFAULT_EMOTION_ID": "calm"},
                overrides={"port": 9002, "default_emotion_id": "anger"},
            )
            toml_selected = load_config(config_path=config_file, environ={})
            env_selected = load_config(config_path=config_file,
                                       environ={"SURA_DEFAULT_EMOTION_ID": "calm"})
        self.assertEqual(config.port, 9002)
        self.assertEqual(config.cpu_threads, 4)
        self.assertEqual(config.talker_gguf, config_file.parent / "file.gguf")
        self.assertEqual(config.default_emotion_id, "anger")
        self.assertEqual(toml_selected.default_emotion_id, "cheerful")
        self.assertEqual(env_selected.default_emotion_id, "calm")

    def test_config_rejects_typo_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "sura.toml"
            config_file.write_text("[tts]\ntalker = 'model.gguf'\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "unknown setting"):
                load_config(config_path=config_file, environ={})
        with self.assertRaisesRegex(ConfigError, "between 1 and 65535"):
            load_config(environ={"SURA_PORT": "70000"})
        with tempfile.TemporaryDirectory() as temp_dir:
            empty_config = Path(temp_dir) / "empty.toml"
            empty_config.write_text("", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "default_emotion_id"):
                load_config(config_path=empty_config,
                            environ={"SURA_DEFAULT_EMOTION_ID": "not-an-emotion"})

    def test_show_config_works_without_models_and_redacts_reference_text(self):
        output = io.StringIO()
        with patch.dict("os.environ", {"VOICE_REFERENCE_TEXT": "private transcript"}, clear=True):
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(["--show-config"]), 0)
        self.assertIn('"port": 3333', output.getvalue())
        self.assertIn('"voice_reference_text": "<configured>"', output.getvalue())
        self.assertNotIn("private transcript", output.getvalue())

    def test_server_cli_persona_and_emotion_set_websocket_defaults(self):
        config = AppConfig(
            default_persona_id="default",
            default_emotion_id="calm",
            personas={"default": {"neutral": object()},
                      "sura": {"neutral": object(), "cheerful": object()}},
        )
        with patch("sura.app._load", return_value=config), \
                patch("sura.app._complete_runtime_config", return_value=config), \
                patch("sura.app.validate_config"), \
                patch("sura.service.run_server") as run_server:
            self.assertEqual(main(["--persona-id", "sura", "--emotion-id", "cheerful"]), 0)
        run_server.assert_called_once_with(
            config, default_persona_id="sura", default_emotion_id="cheerful"
        )
        with patch("sura.app._load", return_value=config), \
                patch("sura.app._complete_runtime_config", return_value=config), \
                patch("sura.app.validate_config"), \
                patch("sura.service.run_server") as run_server:
            self.assertEqual(main([]), 0)
        run_server.assert_called_once_with(
            config, default_persona_id="default", default_emotion_id="calm"
        )

    def test_one_shot_and_batch_use_configured_emotion_unless_cli_overrides(self):
        config = AppConfig(default_emotion_id="calm")
        with patch("sura.app._load", return_value=config), \
                patch("sura.app._complete_runtime_config", return_value=config), \
                patch("sura.app.validate_config"), \
                patch("sura.app._logged_synthesize", return_value=0) as synthesize:
            self.assertEqual(main(["say", "Hello."]), 0)
            self.assertEqual(main(["Explain this", "--batch"]), 0)
            self.assertEqual(main(["say", "Hello again.", "--emotion-id", "cheerful"]), 0)

        self.assertEqual(synthesize.call_args_list[0].kwargs["emotion_id"], "calm")
        self.assertEqual(synthesize.call_args_list[1].kwargs["emotion_id"], "calm")
        self.assertTrue(synthesize.call_args_list[1].kwargs["batch"])
        self.assertEqual(synthesize.call_args_list[2].kwargs["emotion_id"], "cheerful")

    def test_voice_profiles_resolve_paths_and_redact_transcripts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wav = root / "neutral.wav"
            wav.write_bytes(b"fixture")
            config_file = root / "sura.toml"
            config_file.write_text(
                '[tts.voice_profiles.neutral]\nreference_wav="neutral.wav"\n'
                'reference_text="private words"\n', encoding="utf-8")
            config = load_config(config_path=config_file, environ={})
            self.assertEqual(config.voice_profiles["neutral"].reference_wav, wav)
            self.assertEqual(config.public_dict()["voice_profiles"]["neutral"]["reference_text"], "<configured>")

    def test_voice_profiles_require_neutral(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "happy.wav").write_bytes(b"fixture")
            config_file = root / "sura.toml"
            config_file.write_text('[tts.voice_profiles.happy]\nreference_wav="happy.wav"\n', encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "neutral profile"):
                load_config(config_path=config_file, environ={})

    def test_persona_directory_discovers_personas_and_requires_each_neutral(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            voices = root / "voices"
            for persona in ("default", "sura", "ravi"):
                (voices / persona).mkdir(parents=True)
                (voices / persona / "neutral.wav").write_bytes(b"wav")
            (voices / "sura" / "cheerful.wav").write_bytes(b"wav")
            (voices / "sura" / "reference_texts.json").write_text(
                '{"neutral":"Sura neutral","cheerful":"Sura cheerful"}', encoding="utf-8")
            config_file = root / "sura.toml"
            config_file.write_text('[tts]\npersonas_dir="voices"\n', encoding="utf-8")
            config = load_config(config_path=config_file, environ={})
            self.assertEqual(set(config.personas), {"default", "sura", "ravi"})
            self.assertEqual(config.default_persona_id, "default")
            self.assertIn("cheerful", config.personas["sura"])
            self.assertEqual(config.personas["sura"]["cheerful"].reference_text, "Sura cheerful")
            selected = load_config(config_path=config_file,
                                   environ={"SURA_DEFAULT_PERSONA_ID": "ravi"})
            self.assertEqual(selected.default_persona_id, "ravi")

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
