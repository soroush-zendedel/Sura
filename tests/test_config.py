import contextlib
import importlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sura.app import _cache_persona_profiles, _complete_runtime_config, main
from sura.config import AppConfig, ConfigError, VoiceProfile, _bundled_personas_dir, load_config


class ConfigTests(unittest.TestCase):
    def test_dotenv_is_optional_and_process_environment_takes_priority(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            dotenv = root / ".env"
            dotenv.write_text("SURA_PORT=9001\nSURA_HOST=0.0.0.0\n", encoding="utf-8")
            config_file = root / "empty.toml"
            config_file.write_text("", encoding="utf-8")
            with patch("sura.config.Path.cwd", return_value=root):
                merged = load_config(config_path=config_file, environ={"SURA_PORT": "9002"})
                absent = load_config(config_path=config_file, environ={})
        self.assertEqual(merged.port, 9002)
        self.assertEqual(merged.host, "0.0.0.0")
        self.assertEqual(absent.port, 9001)

    def test_paragraph_mode_defaults_on_and_can_be_set_by_environment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "empty.toml"
            config_file.write_text("", encoding="utf-8")
            defaults = load_config(config_path=config_file, environ={})
            overridden = load_config(config_path=config_file, environ={
                "SURA_PARAGRAPH_BASED": "off",
                "SURA_PARAGRAPH_MAX_CHARS": "800",
            })
        self.assertTrue(defaults.paragraph_based)
        self.assertEqual(defaults.paragraph_max_chars, 1200)
        self.assertFalse(overridden.paragraph_based)
        self.assertEqual(overridden.paragraph_max_chars, 800)

    def test_defaults_use_bundled_voice_without_prompting_for_user_audio(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "empty.toml"
            config_file.write_text("", encoding="utf-8")
            config = load_config(config_path=config_file, environ={})
        expected_personas = Path(__file__).resolve().parents[1] / "personas"
        self.assertIsNone(config.personas_dir)
        self.assertEqual(config.personas["default"]["neutral"].reference_wav,
                         expected_personas / "default" / "neutral.wav")
        self.assertEqual(config.default_persona_id, "default")
        self.assertEqual(config.host, "127.0.0.1")
        self.assertEqual(config.port, 3333)

    def test_explicit_user_reference_overrides_bundled_default(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_file = root / "empty.toml"
            config_file.write_text("", encoding="utf-8")
            own_voice = root / "my-voice.wav"
            own_voice.write_bytes(b"my voice")
            config = load_config(config_path=config_file,
                                 environ={"VOICE_REFERENCE_WAV": str(own_voice)})
        self.assertIsNone(config.personas_dir)
        self.assertEqual(config.personas["default"]["neutral"].reference_wav, own_voice)

    def test_installed_application_discovers_its_data_files_personas(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            prefix = Path(temp_dir)
            installed_module = prefix / "lib/python3/site-packages/sura/config.py"
            installed_module.parent.mkdir(parents=True)
            installed_personas = prefix / "share/sura/personas"
            default_dir = installed_personas / "default"
            default_dir.mkdir(parents=True)
            (default_dir / "neutral.wav").write_bytes(b"voice")
            with patch("sura.config.__file__", str(installed_module)), \
                    patch("sura.config.sysconfig.get_path", return_value=str(prefix)):
                self.assertEqual(_bundled_personas_dir(), installed_personas)

    def test_setup_downloads_tested_model_pair_after_user_accepts(self):
        config = AppConfig(personas={
            "default": {"neutral": VoiceProfile(Path("neutral.wav"))},
        })
        talker = Path("/cache/qwen-talker-0.6b-base-Q4_K_M.gguf")
        codec = Path("/cache/qwen-tokenizer-12hz-Q4_K_M.gguf")
        fake_stdin = type("Input", (), {"isatty": lambda self: True})()
        with patch("sura.app._resolve_recommended_gguf_pair",
                   side_effect=[FileNotFoundError("not cached"), (talker, codec)]) as resolve, \
                patch("sura.app.sys.stdin", fake_stdin), \
                patch("builtins.input", return_value="yes"):
            completed = _complete_runtime_config(config)
        self.assertEqual(completed.talker_gguf, talker)
        self.assertEqual(completed.codec_gguf, codec)
        self.assertEqual(resolve.call_args_list[0].kwargs, {"local_files_only": True})
        self.assertEqual(resolve.call_args_list[1].kwargs, {"local_files_only": False})

    def test_declining_model_download_falls_back_to_manual_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            talker = root / "custom-talker.gguf"
            codec = root / "custom-codec.gguf"
            talker.write_bytes(b"talker")
            codec.write_bytes(b"codec")
            config = AppConfig(personas={
                "default": {"neutral": VoiceProfile(Path("neutral.wav"))},
            })
            fake_stdin = type("Input", (), {"isatty": lambda self: True})()
            with patch("sura.app._resolve_recommended_gguf_pair",
                       side_effect=FileNotFoundError("not cached")), \
                    patch("sura.app.sys.stdin", fake_stdin), \
                    patch("builtins.input", side_effect=["n", str(talker), str(codec)]):
                completed = _complete_runtime_config(config)
        self.assertEqual(completed.talker_gguf, talker)
        self.assertEqual(completed.codec_gguf, codec)

    def test_failed_model_download_falls_back_to_manual_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            talker = root / "custom-talker.gguf"
            codec = root / "custom-codec.gguf"
            talker.write_bytes(b"talker")
            codec.write_bytes(b"codec")
            config = AppConfig(personas={
                "default": {"neutral": VoiceProfile(Path("neutral.wav"))},
            })
            fake_stdin = type("Input", (), {"isatty": lambda self: True})()
            with patch("sura.app._resolve_recommended_gguf_pair",
                       side_effect=[FileNotFoundError("not cached"), OSError("offline")]), \
                    patch("sura.app.sys.stdin", fake_stdin), \
                    patch("builtins.input", side_effect=["y", str(talker), str(codec)]):
                completed = _complete_runtime_config(config)
        self.assertEqual(completed.talker_gguf, talker)
        self.assertEqual(completed.codec_gguf, codec)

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

    def test_clean_cache_runs_without_loading_runtime_config(self):
        speech_module = importlib.import_module("sura.speech")
        with patch.object(speech_module, "clean_voice_cache",
                   return_value=(Path("/tmp/sura-cache"), 2, 128)) as clean_cache, \
                patch("sura.app._load") as load_config, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["--clean-cache"]), 0)

        clean_cache.assert_called_once_with()
        load_config.assert_not_called()
        self.assertIn("2 cached voice files", output.getvalue())

    def test_list_cache_runs_without_loading_runtime_config(self):
        speech_module = importlib.import_module("sura.speech")
        rows = [{"persona_id": "sura", "emotion_id": "cheerful",
                 "reference_wav": "/voices/sura/cheerful.wav", "cache_key": "abc123"}]
        with patch.object(speech_module, "list_voice_cache",
                   return_value=(Path("/tmp/sura-cache"), rows)) as list_cache, \
                patch("sura.app._load") as load_config, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["--list-cache"]), 0)

        list_cache.assert_called_once_with()
        load_config.assert_not_called()
        self.assertIn("sura", output.getvalue())
        self.assertIn("cheerful", output.getvalue())

    def test_cache_command_completes_configuration_then_prepares_profiles(self):
        config = AppConfig(personas={
            "default": {"neutral": VoiceProfile(Path("neutral.wav"))},
        })
        with patch("sura.app._load", return_value=config), \
                patch("sura.app._complete_runtime_config", return_value=config), \
                patch("sura.app.validate_config"), \
                patch("sura.app._cache_persona_profiles", return_value=0) as cache_profiles:
            self.assertEqual(main(["--cache"]), 0)
        cache_profiles.assert_called_once_with(config)

    def test_cache_prepares_declared_personas_even_with_legacy_reference_override(self):
        config = AppConfig(
            talker_gguf=Path("talker.gguf"),
            codec_gguf=Path("codec.gguf"),
            voice_reference_wav=Path("legacy-reference.wav"),
            personas={
                "default": {"neutral": VoiceProfile(Path("personas/default/neutral.wav"))},
                "sura": {
                    "neutral": VoiceProfile(Path("personas/sura/neutral.wav")),
                    "cheerful": VoiceProfile(Path("personas/sura/cheerful.wav")),
                },
            },
        )
        speech = type("Speech", (), {"cache_stats": {"loaded": 0, "created": 3,
                                                        "uncached": 0},
                                      "close": lambda _self: None})()
        speech_module = importlib.import_module("sura.speech")
        with patch.object(speech_module, "QwenSpeech", return_value=speech) as constructor, \
                patch.object(speech_module, "quiet_native_output", side_effect=lambda: contextlib.nullcontext()), \
                patch.object(speech_module, "voice_cache_dir", return_value=Path("/tmp/sura-cache")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(_cache_persona_profiles(config), 0)

        self.assertIsNone(constructor.call_args.args[2])
        self.assertEqual(constructor.call_args.kwargs["personas"]["sura"].keys(),
                         {"neutral", "cheerful"})

    def test_server_cli_persona_and_emotion_set_websocket_defaults(self):
        service_module = importlib.import_module("sura.service")
        config = AppConfig(
            default_persona_id="default",
            default_emotion_id="calm",
            personas={"default": {"neutral": object()},
                      "sura": {"neutral": object(), "cheerful": object()}},
        )
        with patch("sura.app._load", return_value=config), \
                patch("sura.app._complete_runtime_config", return_value=config), \
                patch("sura.app.validate_config"), \
                patch.object(service_module, "run_server") as run_server:
            self.assertEqual(main(["--persona-id", "sura", "--emotion-id", "cheerful"]), 0)
        run_server.assert_called_once_with(
            config, default_persona_id="sura", default_emotion_id="cheerful"
        )
        with patch("sura.app._load", return_value=config), \
                patch("sura.app._complete_runtime_config", return_value=config), \
                patch("sura.app.validate_config"), \
                patch.object(service_module, "run_server") as run_server:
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
            with patch.dict("os.environ", {"SURA_CONFIG": str(config_file)}, clear=True), \
                    patch("sura.app._resolve_recommended_gguf_pair",
                          side_effect=FileNotFoundError("not cached")):
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as result:
                        main([])
        self.assertEqual(result.exception.code, 2)
        self.assertIn("QWEN_TALKER_GGUF", stderr.getvalue())
        self.assertNotIn("VOICE_REFERENCE_WAV", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
