import unittest
import threading
import time
from unittest.mock import patch
from urllib.error import URLError

from voice_assistant.llm import (
    CancellationToken,
    LLMError,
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

    def close(self):
        pass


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
        self.assertEqual(client.base_url, "http://127.0.0.1:8080")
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

    def test_explicit_provider_handles_custom_ollama_port_and_chat_url(self):
        response = Response(['{"models":[{"name":"model-a"}]}'])
        with patch("voice_assistant.llm.urlopen", return_value=response) as request:
            client = discover("http://localhost:22345/api/chat", provider="ollama")
        self.assertEqual(client.provider, "ollama")
        self.assertEqual(client.base_url, "http://localhost:22345")
        self.assertEqual(request.call_args.args[0], "http://localhost:22345/api/tags")

    def test_configured_provider_checks_only_its_default_endpoint(self):
        with patch("voice_assistant.llm.urlopen", side_effect=URLError("offline")) as request:
            with self.assertRaisesRegex(LLMError, "Ollama check failed"):
                discover(provider="ollama")
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args[0], "http://127.0.0.1:11434/api/tags")

    def test_malformed_stream_events_have_endpoint_diagnostic(self):
        response = Response(['data: not-json\n'])
        with patch("voice_assistant.llm.urlopen", return_value=response):
            client = LocalLLM("llama.cpp", "http://localhost:8080", "test")
            with self.assertRaisesRegex(LLMError, "malformed JSON.*localhost:8080"):
                list(client.stream("prompt"))

    def test_ollama_error_event_is_reported(self):
        response = Response(['{"error":"model failed to load"}\n'])
        with patch("voice_assistant.llm.urlopen", return_value=response):
            client = LocalLLM("ollama", "http://localhost:11434", "test")
            with self.assertRaisesRegex(LLMError, "model failed to load"):
                list(client.stream("prompt"))

    def test_sse_done_and_ollama_done_end_the_stream(self):
        cases = (
            (LocalLLM("llama.cpp", "http://localhost:8080", "test"), [
                'data: {"choices":[{"delta":{"content":"Hello"}}]}\n',
                'data: [DONE]\n',
                'data: {"choices":[{"delta":{"content":"ignored"}}]}\n',
            ]),
            (LocalLLM("ollama", "http://localhost:11434", "test"), [
                '{"message":{"content":"Hello"},"done":true}\n',
                '{"message":{"content":"ignored"},"done":false}\n',
            ]),
        )
        for client, lines in cases:
            with self.subTest(provider=client.provider):
                with patch("voice_assistant.llm.urlopen", return_value=Response(lines)):
                    self.assertEqual(list(client.stream("prompt")), ["Hello"])

    def test_cancel_closes_active_response_and_stops_iteration(self):
        class BlockingResponse(Response):
            def __init__(self):
                self.closed = threading.Event()
                self.lines = [b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n']

            def __iter__(self):
                yield from self.lines
                self.closed.wait(timeout=2)
                if self.closed.is_set():
                    raise ValueError("response closed")
                yield b'data: [DONE]\n'

            def close(self):
                self.closed.set()

        response = BlockingResponse()
        token = CancellationToken()
        client = LocalLLM("llama.cpp", "http://localhost:8080", "test")
        with patch("voice_assistant.llm.urlopen", return_value=response):
            stream = client.stream("prompt", token)
            self.assertEqual(next(stream), "Hello")
            token.cancel()
            self.assertEqual(list(stream), [])
        self.assertTrue(response.closed.is_set())

    def test_concurrent_consumer_close_cancels_producer(self):
        from voice_assistant.app import concurrent_chunks

        class Client:
            token = None

            def stream(self, _prompt, cancellation):
                self.token = cancellation
                yield "Hello."
                while not cancellation.cancelled:
                    time.sleep(0.005)

        client = Client()
        chunks = concurrent_chunks(client, "prompt")
        self.assertEqual(next(chunks), "Hello.")
        chunks.close()
        self.assertTrue(client.token.cancelled)


if __name__ == "__main__":
    unittest.main()
