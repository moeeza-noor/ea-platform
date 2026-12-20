"""LLM provider abstraction.

Agent logic depends only on ``LLMProvider``. Providers:

* ``NullProvider`` — no model; the deterministic engine does all the work.
  Always available, suitable for air-gapped VMs without a GPU.
* ``AnthropicProvider`` — Claude via the Messages API (SaaS).
* ``OpenAICompatibleProvider`` — any /v1/chat/completions server: Ollama,
  vLLM, LM Studio, llama.cpp server, or a corporate gateway.

In dedicated deployments with ``OUTBOUND_NETWORK=deny`` only loopback/private
endpoints are allowed, so customer data cannot leave the environment.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from ..core.config import Settings, get_settings


class LLMError(RuntimeError):
    pass


@dataclass
class LLMResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMProvider:
    name = "none"
    model = ""

    @property
    def available(self) -> bool:
        return False

    def complete(self, system: str, user: str, max_tokens: int = 1500, json_mode: bool = False) -> LLMResult:
        raise LLMError("No language model configured")

    def complete_json(self, system: str, user: str, max_tokens: int = 2000) -> tuple[dict, LLMResult]:
        res = self.complete(system, user, max_tokens=max_tokens, json_mode=True)
        return parse_json_object(res.text), res


class NullProvider(LLMProvider):
    name = "none"


def parse_json_object(text: str) -> dict:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise LLMError("Model did not return a JSON object")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError(f"Invalid JSON from model: {exc}")
    if not isinstance(data, dict):
        raise LLMError("Model JSON is not an object")
    return data


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, s: Settings):
        self.model = s.llm_model or "claude-sonnet-5-5"
        self.api_key = s.llm_api_key
        self.base_url = (s.llm_base_url or "https://api.anthropic.com").rstrip("/")
        self.timeout = s.llm_timeout_seconds

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def complete(self, system, user, max_tokens=1500, json_mode=False) -> LLMResult:
        body = {"model": self.model, "max_tokens": max_tokens, "system": system,
                "messages": [{"role": "user", "content": user}]}
        try:
            r = httpx.post(f"{self.base_url}/v1/messages", json=body, timeout=self.timeout, headers={
                "x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        except httpx.HTTPError as exc:
            raise LLMError(f"Model endpoint unreachable: {exc.__class__.__name__}")
        if r.status_code >= 400:
            raise LLMError(f"Model endpoint error {r.status_code}")
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return LLMResult(text, usage.get("input_tokens", 0), usage.get("output_tokens", 0))


class OpenAICompatibleProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(self, s: Settings):
        self.model = s.llm_model or "qwen2.5:3b"
        self.base_url = (s.llm_base_url or "http://ollama:11434/v1").rstrip("/")
        self.api_key = s.llm_api_key
        self.timeout = s.llm_timeout_seconds

    @property
    def available(self) -> bool:
        return bool(self.base_url)

    def complete(self, system, user, max_tokens=1500, json_mode=False) -> LLMResult:
        body = {"model": self.model, "max_tokens": max_tokens, "temperature": 0.1,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        try:
            r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise LLMError(f"Model endpoint unreachable: {exc.__class__.__name__}")
        if r.status_code >= 400:
            raise LLMError(f"Model endpoint error {r.status_code}")
        data = r.json()
        text = data["choices"][0]["message"].get("content") or ""
        usage = data.get("usage", {}) or {}
        return LLMResult(text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))


def _is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host in {"localhost", "ollama", "llm", "vllm", "inference"} or host.endswith(".local") or host.endswith(".internal"):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not (ip.is_private or ip.is_loopback or ip.is_link_local):
            return False
    return bool(infos)


def get_provider(settings: Settings | None = None, override: dict | None = None) -> LLMProvider:
    s = settings or get_settings()
    kind = (override or {}).get("provider") or s.llm_provider
    if kind in ("", "none"):
        return NullProvider()
    if kind == "anthropic":
        if s.outbound_network == "deny":
            raise LLMError("Cloud model providers are disabled: OUTBOUND_NETWORK=deny")
        return AnthropicProvider(s)
    if kind in ("openai_compatible", "ollama", "vllm"):
        p = OpenAICompatibleProvider(s)
        if s.outbound_network == "deny" and not _is_local(p.base_url):
            raise LLMError("LLM endpoint must be local/private when OUTBOUND_NETWORK=deny")
        return p
    raise LLMError(f"Unknown LLM provider: {kind}")
