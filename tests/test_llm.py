import unittest
from unittest.mock import patch
from urllib.error import URLError

from voice_assistant.llm import (
    LocalLLM,
    _stream_ollama,
    _stream_openai_compatible,
    discover,
)


class Response:
    def __init__(self, lines):
        self.lines = [line.encode() for line in lines]
        self.payload = "".join(lines).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def __iter__(self):
        return iter(self.lines)

    def read(self, *_args):
        return self.payload


class LLMStreamTests(unittest.TestCase):
    def test_llama_sse_stream(self):
        response = Response([
            'data: {"choices":[{"delta":{"content":"Hello"}}]}\n',
            'data: {"choices":[{"delta":{"content":" world."}}]}\n',
            'data: [DONE]\n',
        ])
        with patch("voice_assistant.llm.urlopen", return_value=response):
            client = LocalLLM("llama.cpp", "http://127.0.0.1:8080", "test")
            self.assertEqual(list(_stream_openai_compatible(client, "prompt")),
                             ["Hello", " world."])

    def test_ollama_ndjson_stream(self):
        response = Response([
            '{"message":{"content":"Hello"},"done":false}\n',
            '{"message":{"content":" there."},"done":true}\n',
        ])
        with patch("voice_assistant.llm.urlopen", return_value=response):
            client = LocalLLM("ollama", "http://127.0.0.1:11434", "test")
            self.assertEqual(list(_stream_ollama(client, "prompt")),
                             ["Hello", " there."])

    def test_explicit_ollama_url_is_checked_and_model_discovered(self):
        response = Response(['{"models":[{"name":"qwen2.5:0.5b"}]}'])
        with patch("voice_assistant.llm.urlopen", return_value=response):
            client = discover("http://127.0.0.1:11434")
        self.assertEqual(client.provider, "ollama")
        self.assertEqual(client.model, "qwen2.5:0.5b")

    def test_explicit_llama_v1_url_is_normalized_and_checked(self):
        response = Response(['{"data":[{"id":"local-gguf"}]}'])
        with patch("voice_assistant.llm.urlopen", return_value=response):
            client = discover("http://127.0.0.1:8080/v1")
        self.assertEqual(client.base_url, "http://127.0.0.1:8080/v1")
        self.assertEqual(client.model, "local-gguf")

    def test_default_discovery_falls_back_to_ollama(self):
        response = Response(['{"models":[{"name":"qwen2.5:0.5b"}]}'])
        with patch("voice_assistant.llm.urlopen",
                   side_effect=[URLError("not running"), response]) as request:
            client = discover()
        self.assertEqual(client.provider, "ollama")
        self.assertEqual(client.base_url, "http://127.0.0.1:11434")
        self.assertEqual(request.call_args_list[0].args[0],
                         "http://127.0.0.1:8080/v1/models")
        self.assertEqual(request.call_args_list[1].args[0],
                         "http://127.0.0.1:11434/api/tags")


if __name__ == "__main__":
    unittest.main()
