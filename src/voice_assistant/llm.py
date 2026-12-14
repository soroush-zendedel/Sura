"""Local llama.cpp and Ollama discovery and cancellable streaming clients."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


DISCOVERY_TIMEOUT = 1.5
STREAM_TIMEOUT = 120
class LLMError(ConnectionError):
    """An LLM endpoint could not be discovered or streamed reliably."""


class CancellationToken:
    """Cancellation signal that also closes the active HTTP response."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._response = None

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            response = self._response
        if response is not None:
            _close_response(response)

    def register(self, response) -> None:
        with self._lock:
            self._response = response
            cancelled = self._event.is_set()
        if cancelled:
            _close_response(response)

    def release(self, response) -> None:
        with self._lock:
            if self._response is response:
                self._response = None


@dataclass(frozen=True)
class LocalLLM:
    provider: str
    base_url: str
    model: str

    def stream(self, prompt: str, cancellation: CancellationToken | None = None) -> Iterator[str]:
        token = cancellation or CancellationToken()
        if self.provider == "ollama":
            yield from _stream_ollama(self, prompt, token)
        else:
            yield from _stream_openai_compatible(self, prompt, token)


def discover(base_url: str | None = None, model: str | None = None,
             provider: str = "auto") -> LocalLLM:
    """Find a reachable local service; never starts a server process."""
    provider = _normalize_provider(provider)
    if base_url:
        selected_provider = _infer_provider(base_url) if provider == "auto" else provider
        normalized = _normalize_base_url(base_url, selected_provider)
        return _discover_at(normalized, selected_provider, model)

    candidates = (
        (("llama.cpp", "http://127.0.0.1:8080"),
         ("ollama", "http://127.0.0.1:11434"))
        if provider == "auto" else
        ((provider, "http://127.0.0.1:8080" if provider == "llama.cpp"
          else "http://127.0.0.1:11434"),)
    )
    errors = []
    for candidate_provider, url in candidates:
        try:
            return _discover_at(url, candidate_provider, model)
        except LLMError as exc:
            errors.append(str(exc))
    raise LLMError(
        "Sura could not find a usable local LLM. Start llama.cpp on "
        "127.0.0.1:8080 or Ollama on 127.0.0.1:11434, or set LLM_BASE_URL. "
        "Checks: " + "; ".join(errors)
    )


def _discover_at(base_url: str, provider: str, model: str | None) -> LocalLLM:
    if provider == "ollama":
        endpoint = base_url + "/api/tags"
        try:
            with urlopen(endpoint, timeout=DISCOVERY_TIMEOUT) as response:
                payload = json.load(response)
        except (OSError, URLError, ValueError, json.JSONDecodeError) as exc:
            raise LLMError(f"Ollama check failed at {endpoint}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
            raise LLMError(f"Ollama returned an invalid model list from {endpoint}")
        entries = payload["models"]
        names = [entry.get("name") for entry in entries
                 if isinstance(entry, dict) and isinstance(entry.get("name"), str)]
        if not names:
            raise LLMError("Ollama is reachable but has no downloaded models")
        selected = model or names[0]
        return LocalLLM(provider, base_url, selected)

    endpoint = _openai_models_url(base_url)
    try:
        with urlopen(endpoint, timeout=DISCOVERY_TIMEOUT) as response:
            payload = json.load(response)
    except (OSError, URLError, ValueError, json.JSONDecodeError) as exc:
        raise LLMError(f"llama.cpp check failed at {endpoint}: {exc}") from exc
    if not isinstance(payload, dict):
        raise LLMError(f"llama.cpp returned an invalid model list from {endpoint}")
    entries = payload.get("data", [])
    if not isinstance(entries, list):
        raise LLMError(f"llama.cpp returned an invalid model list from {endpoint}")
    names = [entry.get("id") for entry in entries
             if isinstance(entry, dict) and isinstance(entry.get("id"), str)]
    if not model and not names:
        raise LLMError("llama.cpp is reachable but returned no models; set LLM_MODEL if needed")
    return LocalLLM(provider, base_url, model or names[0])


def _stream_openai_compatible(client: LocalLLM, prompt: str,
                              cancellation: CancellationToken | None = None) -> Iterator[str]:
    token = cancellation or CancellationToken()
    url = _openai_chat_url(client.base_url)
    body = json.dumps({
        "model": client.model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
    }).encode()
    request = Request(url, body, {"Content-Type": "application/json"}, method="POST")
    yield from _stream_response(url, request, token, _parse_sse)


def _stream_ollama(client: LocalLLM, prompt: str,
                   cancellation: CancellationToken | None = None) -> Iterator[str]:
    token = cancellation or CancellationToken()
    url = client.base_url.rstrip("/")
    if not url.endswith("/api/chat"):
        url += "/api/chat"
    body = json.dumps({
        "model": client.model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
    }).encode()
    request = Request(url, body, {"Content-Type": "application/json"}, method="POST")
    yield from _stream_response(url, request, token, _parse_ollama)


def _stream_response(url: str, request: Request, token: CancellationToken,
                     parser) -> Iterator[str]:
    if token.cancelled:
        return
    try:
        response = urlopen(request, timeout=STREAM_TIMEOUT)
    except (HTTPError, URLError, OSError, TimeoutError) as exc:
        if token.cancelled:
            return
        raise LLMError(f"could not start LLM stream at {url}: {exc}") from exc
    token.register(response)
    try:
        with response:
            try:
                for raw in response:
                    if token.cancelled:
                        return
                    for text in parser(raw, url):
                        if text is None:
                            return
                        yield text
            except LLMError:
                raise
            except (OSError, ValueError, TimeoutError) as exc:
                if token.cancelled:
                    return
                raise LLMError(f"LLM stream at {url} ended unexpectedly: {exc}") from exc
    finally:
        token.release(response)


def _parse_sse(raw: bytes, url: str) -> Iterator[str | None]:
    line = raw.decode("utf-8", errors="replace").strip()
    if not line or line.startswith(":") or not line.startswith("data:"):
        return
    data = line[5:].strip()
    if data == "[DONE]":
        yield None
        return
    event = _decode_event(data, url)
    if "error" in event:
        raise LLMError(f"llama.cpp stream error from {url}: {_event_error(event['error'])}")
    choices = event.get("choices", [])
    if not isinstance(choices, list):
        raise LLMError(f"malformed llama.cpp stream event from {url}: choices must be a list")
    if not choices:
        return
    choice = choices[0]
    delta = choice.get("delta", {}) if isinstance(choice, dict) else None
    if not isinstance(delta, dict):
        raise LLMError(f"malformed llama.cpp stream event from {url}: delta must be an object")
    text = delta.get("content", "")
    if text is not None and not isinstance(text, str):
        raise LLMError(f"malformed llama.cpp stream event from {url}: content must be text")
    if text:
        yield text


def _parse_ollama(raw: bytes, url: str) -> Iterator[str | None]:
    if not raw.strip():
        return
    event = _decode_event(raw.decode("utf-8", errors="replace"), url)
    if "error" in event:
        raise LLMError(f"Ollama stream error from {url}: {_event_error(event['error'])}")
    message = event.get("message", {})
    if not isinstance(message, dict):
        raise LLMError(f"malformed Ollama stream event from {url}: message must be an object")
    text = message.get("content", "")
    if text is not None and not isinstance(text, str):
        raise LLMError(f"malformed Ollama stream event from {url}: content must be text")
    if text:
        yield text
    if event.get("done") is True:
        yield None


def _decode_event(data: str, url: str) -> dict:
    try:
        event = json.loads(data)
    except json.JSONDecodeError as exc:
        raise LLMError(f"malformed JSON in LLM stream from {url}: {exc.msg}") from exc
    if not isinstance(event, dict):
        raise LLMError(f"malformed LLM stream event from {url}: expected a JSON object")
    return event


def _event_error(error: object) -> str:
    if isinstance(error, dict):
        return str(error.get("message", error))
    return str(error)


def _normalize_provider(provider: str) -> str:
    normalized = provider.lower().strip()
    aliases = {"llama": "llama.cpp", "llama.cpp": "llama.cpp", "ollama": "ollama",
               "auto": "auto"}
    if normalized not in aliases:
        raise LLMError("LLM provider must be 'auto', 'llama.cpp', or 'ollama'")
    return aliases[normalized]


def _infer_provider(base_url: str) -> str:
    parsed = urlsplit(base_url)
    path = parsed.path.rstrip("/")
    try:
        if parsed.port == 11434 or path.endswith(("/api/chat", "/api/tags")):
            return "ollama"
    except ValueError as exc:
        raise LLMError(f"invalid LLM base URL: {base_url}") from exc
    return "llama.cpp"


def _normalize_base_url(base_url: str, provider: str) -> str:
    parsed = urlsplit(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise LLMError("LLM base URL must be an absolute http:// or https:// URL")
    path = parsed.path.rstrip("/")
    known_suffixes = (
        ("/api/chat", "/api/tags") if provider == "ollama" else
        ("/v1/chat/completions", "/v1/models", "/v1")
    )
    for suffix in known_suffixes:
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return parsed._replace(path=path, query="", fragment="").geturl().rstrip("/")


def _openai_models_url(base_url: str) -> str:
    return base_url + "/v1/models"


def _openai_chat_url(base_url: str) -> str:
    return base_url + "/v1/chat/completions"


def _close_response(response) -> None:
    try:
        response.close()
    except (AttributeError, OSError, ValueError):
        pass
