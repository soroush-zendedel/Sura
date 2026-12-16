import argparse
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from sura.app import _synthesize_once
from sura.config import AppConfig
from sura.llm import LlmClient


class LlmClientTests(unittest.TestCase):
    def test_batch_prints_complete_llm_response_before_synthesis(self):
        order = []

        class FakeLlm:
            def title(self, _prompt):
                return "A Title"

            def stream(self, _prompt):
                yield "First paragraph.\n"
                yield "Second paragraph."

        class FakeSpeech:
            persona_ids = {"default"}

            def stream(self, text, persona_id="default", emotion_id="neutral"):
                order.append(("synthesis", text))
                yield np.array([0.1, -0.1], dtype=np.float32)

            def close(self):
                pass

        class FakeWriter:
            path = Path("batch.wav")

            def write(self, _frame):
                pass

            def close(self):
                pass

            def discard(self):
                pass

        config = AppConfig(
            talker_gguf=Path("talker.gguf"), codec_gguf=Path("codec.gguf"),
            llm_provider="ollama", llm_base_url="http://localhost:11434",
            llm_model="local-model",
        )
        output = io.StringIO()
        with patch("sura.llm.LlmClient", return_value=FakeLlm()), \
                patch("sura.speech.QwenSpeech", return_value=FakeSpeech()), \
                patch("sura.speech.WavWriter", return_value=FakeWriter()), \
                patch("sura.app._write_text_atomically"), \
                contextlib.redirect_stdout(output):
            result = _synthesize_once(
                config, "Tell me something", None,
                argparse.ArgumentParser(prog="sura"), mode="ask", batch=True,
                play_audio=False, save_audio=True, save_text=False,
            )

        self.assertEqual(result, 0)
        self.assertEqual(output.getvalue().count("First paragraph.\nSecond paragraph."), 1)
        self.assertEqual(order, [
            ("synthesis", "First paragraph."),
            ("synthesis", "Second paragraph."),
        ])

    def test_direct_say_passes_cpu_and_profile_settings_to_speech_runtime(self):
        class FakeSpeech:
            persona_ids = {"default", "sura"}

            def stream(self, _text, persona_id="default", emotion_id="neutral"):
                self.selected = (persona_id, emotion_id)
                yield np.array([0.1, -0.1], dtype=np.float32)

            def close(self):
                pass

        config = AppConfig(
            talker_gguf=Path("talker.gguf"),
            codec_gguf=Path("codec.gguf"),
            cpu_threads=3,
            cpu_codec_threads=5,
            cpu_stream_frames=2,
            segment_max_chars=96,
            paragraph_based=False,
        )
        speech = FakeSpeech()
        with patch("sura.speech.QwenSpeech", return_value=speech) as speech_ctor, \
                contextlib.redirect_stdout(io.StringIO()):
            result = _synthesize_once(
                config, "Hello there.", None, argparse.ArgumentParser(prog="sura"),
                mode="say", persona_id="sura", emotion_id="cheerful",
                play_audio=False, save_audio=False, save_text=False,
            )

        self.assertEqual(result, 0)
        self.assertEqual(speech_ctor.call_args.kwargs["cpu_threads"], 3)
        self.assertEqual(speech_ctor.call_args.kwargs["cpu_codec_threads"], 5)
        self.assertEqual(speech_ctor.call_args.kwargs["cpu_stream_frames"], 2)
        self.assertEqual(speech.selected, ("sura", "cheerful"))

    def test_llama_cpp_stream_sends_narrator_prompt_and_auth(self):
        response = io.BytesIO(
            b'data: {"choices":[{"delta":{"content":"Hello."}}]}\n\n'
            b"data: [DONE]\n\n"
        )
        client = LlmClient(AppConfig(
            llm_provider="llama_cpp",
            llm_base_url="http://127.0.0.1:8080",
            llm_model="test-model",
            llm_api_key="test-secret",
            llm_instructions="Use a calm tone.",
        ))
        with patch("sura.llm.urlopen", return_value=response) as open_url:
            self.assertEqual(list(client.stream("Explain Linux.")), ["Hello."])

        request = open_url.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "http://127.0.0.1:8080/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")
        self.assertEqual(body["model"], "test-model")
        self.assertEqual(body["messages"][-1], {"role": "user", "content": "Explain Linux."})
        self.assertEqual(body["messages"][0]["role"], "system")
        self.assertIn("speaking aloud", body["messages"][0]["content"])
        self.assertIn("Additional user instructions: Use a calm tone.",
                      body["messages"][0]["content"])
        self.assertIn("curious", body["messages"][0]["content"])

    def test_ollama_stream_uses_configured_chat_endpoint(self):
        response = io.BytesIO(
            b'{"message":{"content":"A short"},"done":false}\n'
            b'{"message":{"content":" answer."},"done":false}\n'
            b'{"message":{"content":""},"done":true}\n'
        )
        client = LlmClient(AppConfig(
            llm_provider="ollama",
            llm_base_url="http://127.0.0.1:11434",
            llm_model="local-model",
        ))
        with patch("sura.llm.urlopen", return_value=response) as open_url:
            self.assertEqual(list(client.stream("Explain Linux.")), ["A short", " answer."])

        request = open_url.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(body["model"], "local-model")
        self.assertEqual(body["stream"], True)
        self.assertEqual(body["messages"][0]["role"], "system")

    def test_llm_mode_requires_an_explicit_provider_url_and_model(self):
        with self.assertRaisesRegex(ValueError, "llm.provider"):
            LlmClient(AppConfig())

    def test_cli_streams_llm_sentences_into_qwen_and_saves_audio(self):
        class FakeLlm:
            def stream(self, _prompt):
                yield "First sentence. "
                yield "Second sentence."

        class FakeSpeech:
            def __init__(self, *_args, **_kwargs):
                self.sentences = []
                self.persona_ids = {"default", "cheerful"}
                self.selected_profiles = []

            def stream(self, sentence, persona_id="sura", emotion_id="neutral"):
                self.sentences.append(sentence)
                self.selected_profiles.append((persona_id, emotion_id))
                yield np.array([0.1, -0.1], dtype=np.float32)

            def close(self):
                pass

        class FakeWriter:
            def __init__(self, output_path=None):
                self.path = output_path or Path("mock-sura.wav")
                self.frames = []
                self.closed = False

            def write(self, frame):
                self.frames.append(frame)

            def close(self):
                self.closed = True

            def discard(self):
                self.frames.clear()

        config = AppConfig(
            talker_gguf=Path("talker.gguf"),
            codec_gguf=Path("codec.gguf"),
            voice_reference_wav=Path("voice.wav"),
            llm_provider="ollama",
            llm_base_url="http://127.0.0.1:11434",
            llm_model="local-model",
            cpu_threads=3,
            cpu_codec_threads=5,
            cpu_stream_frames=2,
            segment_max_chars=96,
            paragraph_based=False,
        )
        speech = FakeSpeech()
        writer = FakeWriter()
        with patch("sura.llm.LlmClient", return_value=FakeLlm()), \
                patch("sura.speech.QwenSpeech", return_value=speech) as speech_ctor, \
                patch("sura.speech.WavWriter", return_value=writer), \
                patch("sura.app._write_text_atomically"), \
                contextlib.redirect_stdout(io.StringIO()):
            result = _synthesize_once(
                config, "Explain Linux", None, argparse.ArgumentParser(prog="sura"),
                mode="ask", persona_id="cheerful", emotion_id="calm", play_audio=False
            )

        self.assertEqual(result, 0)
        self.assertEqual(speech.sentences, ["First sentence.", "Second sentence."])
        self.assertEqual(speech.selected_profiles, [("cheerful", "calm"), ("cheerful", "calm")])
        self.assertEqual(speech_ctor.call_args.kwargs["cpu_threads"], 3)
        self.assertEqual(speech_ctor.call_args.kwargs["cpu_codec_threads"], 5)
        self.assertEqual(speech_ctor.call_args.kwargs["cpu_stream_frames"], 2)
        self.assertEqual(len(writer.frames), 3)  # two audio writes plus the inter-sentence pause
        self.assertTrue(writer.closed)


if __name__ == "__main__":
    unittest.main()
