"""Small streaming clients for explicitly configured local LLM endpoints."""

from __future__ import annotations

import json
import re
import tomllib
from importlib.resources import files
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import AppConfig, ConfigError


def _narrator_prompt() -> str:
    prompt_dir = files("sura").joinpath("prompts")
    prompt = prompt_dir.joinpath("narrator.md").read_text(encoding="utf-8").strip()
    catalog_text = prompt_dir.joinpath("emotions.toml").read_text(encoding="utf-8")
    catalog = tomllib.loads(catalog_text).get("emotions", {})
    if not catalog:
        raise RuntimeError("Sura's emotion catalog is empty")
    profiles = [
        f"- {emotion_id}: {entry['description']}"
        for emotion_id, entry in catalog.items()
    ]
    return prompt + "\n\nAvailable emotion palette:\n" + "\n".join(profiles)


class LlmClient:
    """Stream chat text from configured llama.cpp or Ollama HTTP APIs."""

    def __init__(self, config: AppConfig):
        if not config.llm_provider or not config.llm_base_url or not config.llm_model:
            raise ConfigError(
                "LLM prompt mode needs llm.provider, llm.base_url, and llm.model in "
                "sura.toml or SURA_LLM_PROVIDER, SURA_LLM_URL, and SURA_LLM_MODEL"
            )
        self.provider = config.llm_provider
        self.base_url = config.llm_base_url.rstrip("/")
        self.model = config.llm_model
        self.api_key = config.llm_api_key
        self.instructions = _narrator_prompt()
        if config.llm_instructions.strip():
            self.instructions += "\n\nAdditional user instructions: " + config.llm_instructions.strip()

    def stream(self, prompt: str):
        if self.provider == "llama_cpp":
            yield from self._stream_openai_compatible(prompt)
        elif self.provider == "ollama":
            yield from self._stream_ollama(prompt)
        else:
            raise ConfigError(f"unsupported LLM provider: {self.provider}")

    def title(self, prompt: str) -> str:
        """Ask the configured model for a short filename title, without answer text."""
        title_prompt = f"Create a short title for this request:\n{prompt}"
        instructions = (
            "You create short audio filenames. Return only a title of 2 to 6 words. "
            "Do not explain, answer the request, or add punctuation or quotation marks."
        )
        chunks = (self._stream_openai_compatible(title_prompt, stream=False,
                                                 instructions=instructions)
                  if self.provider == "llama_cpp"
                  else self._stream_ollama(title_prompt, stream=False,
                                           instructions=instructions))
        raw = "".join(chunks).strip()
        first_line = raw.splitlines()[0].strip(" \t\r\n\"'`.,:;!?-") if raw else ""
        words = re.findall(r"[\w]+(?:['’][\w]+)?", first_line, flags=re.UNICODE)
        return " ".join(words[:6])

    def _stream_openai_compatible(self, prompt: str, *, stream: bool = True,
                                  instructions: str | None = None):
        endpoint = self._endpoint("/v1/chat/completions", ("/chat/completions",))
        body = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": instructions or self.instructions},
                {"role": "user", "content": prompt},
            ],
            "stream": stream,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if stream:
            yield from self._stream_sse(endpoint, body, headers)
        else:
            request = Request(endpoint, data=body, headers=headers)
            with self._open(request) as response:
                item = json.loads(response.read().decode("utf-8"))
            content = item.get("choices", [{}])[0].get("message", {}).get("content", "")
            if content:
                yield content

    def _stream_ollama(self, prompt: str, *, stream: bool = True,
                       instructions: str | None = None):
        endpoint = self._endpoint("/api/chat", ("/chat",))
        body = json.dumps({
            "model": self.model,
            "messages": [
                {"role": "system", "content": instructions or self.instructions},
                {"role": "user", "content": prompt},
            ],
            "stream": stream,
        }).encode("utf-8")
        request = Request(endpoint, data=body, headers={"Content-Type": "application/json"})
        with self._open(request) as response:
            if not stream:
                item = json.loads(response.read().decode("utf-8"))
                content = item.get("message", {}).get("content", "")
                if content:
                    yield content
                return
            for raw_line in response:
                if not raw_line.strip():
                    continue
                try:
                    item = json.loads(raw_line)
                except json.JSONDecodeError as exc:
                    raise RuntimeError(f"Ollama returned invalid JSON: {exc}") from exc
                content = item.get("message", {}).get("content", "")
                if content:
                    yield content

    def _stream_sse(self, endpoint: str, body: bytes, headers: dict[str, str]):
        request = Request(endpoint, data=body, headers=headers)
        with self._open(request) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                try:
                    item = json.loads(data)
                except json.JSONDecodeError as exc:
                    raise RuntimeError(f"LLM endpoint returned invalid event JSON: {exc}") from exc
                choices = item.get("choices", [])
                if choices:
                    content = choices[0].get("delta", {}).get("content")
                    if content:
                        yield content

    @staticmethod
    def _open(request: Request):
        try:
            return urlopen(request, timeout=120)
        except HTTPError as exc:
            detail = exc.read(2048).decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"LLM endpoint returned HTTP {exc.code}: {detail or exc.reason}") from exc
        except URLError as exc:
            raise RuntimeError(f"cannot connect to configured LLM endpoint: {exc.reason}") from exc

    def _endpoint(self, suffix: str, accepted_suffixes: tuple[str, ...]) -> str:
        if any(self.base_url.endswith(ending) for ending in accepted_suffixes):
            return self.base_url
        if self.provider == "llama_cpp" and self.base_url.endswith("/v1"):
            return self.base_url + suffix.removeprefix("/v1")
        if self.provider == "ollama" and self.base_url.endswith("/api"):
            return self.base_url + suffix.removeprefix("/api")
        return self.base_url + suffix
