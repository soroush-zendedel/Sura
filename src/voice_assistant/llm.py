"""Local llama.cpp and Ollama discovery and streaming clients."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Iterator
from urllib.error import URLError
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class LocalLLM:
    provider: str
    base_url: str
    model: str

    def stream(self, prompt: str) -> Iterator[str]:
        if self.provider == "ollama":
            yield from _stream_ollama(self, prompt)
        else:
            yield from _stream_openai_compatible(self, prompt)


def discover(base_url: str | None = None, model: str | None = None) -> LocalLLM:
    """Find an already-running local service; never starts a server process."""
    if base_url:
        provider = "ollama" if "/api/" in base_url or ":11434" in base_url else "llama.cpp"
        normalized = base_url.rstrip("/")
        if provider == "ollama":
            if normalized.endswith("/api/chat"):
                normalized = normalized[: -len("/api/chat")]
            if normalized.endswith("/api/tags"):
                normalized = normalized[: -len("/api/tags")]
            tags_url = normalized + "/api/tags"
            with urlopen(tags_url, timeout=1.5) as response:
                entries = json.load(response).get("models", [])
            if not entries:
                raise ConnectionError("Ollama is reachable but has no downloaded model")
            selected = model or entries[0].get("name", "")
            if not selected:
                raise ConnectionError("Ollama returned no model name from /api/tags")
            return LocalLLM(provider, normalized, selected)
        if normalized.endswith("/v1/chat/completions"):
            normalized = normalized[: -len("/chat/completions")]
        if normalized.endswith("/v1/models"):
            normalized = normalized[: -len("/models")]
        models_url = normalized + "/models" if normalized.endswith("/v1") else normalized + "/v1/models"
        with urlopen(models_url, timeout=1.5) as response:
            entries = json.load(response).get("data", [])
        selected = model or (entries[0].get("id", "local") if entries else "local")
        return LocalLLM(provider, normalized, selected)

    errors = []
    for url in ("http://127.0.0.1:8080", "http://127.0.0.1:11434"):
        try:
            if ":8080" in url:
                with urlopen(url + "/v1/models", timeout=1.5) as response:
                    payload = json.load(response)
                entries = payload.get("data", [])
                selected = model or (entries[0].get("id", "local") if entries else "local")
                return LocalLLM("llama.cpp", url, selected)
            with urlopen(url + "/api/tags", timeout=1.5) as response:
                payload = json.load(response)
            entries = payload.get("models", [])
            if entries:
                selected = model or entries[0].get("name", "")
                return LocalLLM("ollama", url, selected)
            errors.append("Ollama responded but has no downloaded model")
        except (OSError, URLError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{url}: {exc}")
    raise ConnectionError(
        "No local LLM server found. Start llama.cpp on port 8080 or Ollama on "
        "port 11434, or set LLM_BASE_URL. Checks: " + "; ".join(errors)
    )


def _stream_openai_compatible(client: LocalLLM, prompt: str) -> Iterator[str]:
    url = client.base_url
    if not url.endswith("/v1/chat/completions"):
        url += "/v1/chat/completions"
    body = json.dumps({
        "model": client.model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
    }).encode()
    request = Request(url, body, {"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=300) as response:
        for raw in response:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            event = json.loads(data)
            choices = event.get("choices", [])
            if choices:
                text = choices[0].get("delta", {}).get("content", "")
                if text:
                    yield text


def _stream_ollama(client: LocalLLM, prompt: str) -> Iterator[str]:
    url = client.base_url
    if not url.endswith("/api/chat"):
        url += "/api/chat"
    body = json.dumps({
        "model": client.model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
    }).encode()
    request = Request(url, body, {"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=300) as response:
        for raw in response:
            if not raw.strip():
                continue
            event = json.loads(raw)
            text = event.get("message", {}).get("content", "")
            if text:
                yield text
            if event.get("done"):
                return
