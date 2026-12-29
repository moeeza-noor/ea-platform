"""Embedding provider abstraction.

* ``HashingEmbedder`` (default): built in, deterministic, offline, no model and no GPU. It hashes stemmed words,
  word pairs, character n-grams and EA abbreviations (DR, CRM, IAM ...) into a fixed vector. It finds passages
  that share vocabulary and word forms with the question; it does not understand paraphrases. Use a real
  embedding model for that.
* ``OpenAICompatibleEmbedder``: any ``/v1/embeddings`` server, e.g. Ollama (``nomic-embed-text``), vLLM,
  Hugging Face TEI or a corporate gateway. With ``OUTBOUND_NETWORK=deny`` only local/private endpoints are allowed,
  exactly as for the chat model, so documents never leave a dedicated environment.
"""
from __future__ import annotations

import hashlib
import math
import re

import httpx

from ..agents.llm import _is_local
from ..core.config import Settings, get_settings


class EmbeddingError(RuntimeError):
    pass


STOPWORDS = set("""a an and are as at be been but by can could do does for from has have how i if in into is it its
of on or our should so than that the their them there these they this to us was we were what when where which who
whom why will with would you your about any all also each other such only own same too very just more most""".split())

# Expansions shared by questions and passages, so an abbreviation matches its spelled-out form.
ABBREVIATIONS = {
    "dr": "disaster recovery", "bcp": "business continuity plan", "bc": "business continuity",
    "erp": "enterprise resource planning", "crm": "customer relationship management", "hr": "human resources",
    "hcm": "human capital management", "iam": "identity access management", "sso": "single sign on",
    "mfa": "multi factor authentication", "pam": "privileged access management", "eol": "end of life",
    "eos": "end of support", "rpo": "recovery point objective", "rto": "recovery time objective",
    "sla": "service level agreement", "kyc": "know your customer", "aml": "anti money laundering",
    "gdpr": "data protection", "pii": "personal data", "esb": "enterprise service bus", "mdm": "master data management",
    "dwh": "data warehouse", "bi": "business intelligence", "iaas": "infrastructure as a service",
    "paas": "platform as a service", "saas": "software as a service", "k8s": "kubernetes", "os": "operating system",
    "vm": "virtual machine", "db": "database", "api": "application programming interface",
}

_WORD = re.compile(r"[a-z0-9][a-z0-9+#.\-]*[a-z0-9+#]|[a-z0-9]")


def stem(word: str) -> str:
    for suffix in ("ations", "ation", "ments", "ment", "ities", "ity", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)] + ("y" if suffix in ("ies", "ied") else "")
    return word


def terms(text: str) -> list[str]:
    """Normalised content words, with abbreviations expanded (also used for lexical re-ranking)."""
    out: list[str] = []
    for w in _WORD.findall(text.lower()):
        if w in STOPWORDS:
            continue
        out.append(stem(w))
        if w in ABBREVIATIONS:
            out.extend(stem(x) for x in ABBREVIATIONS[w].split())
    return out


class Embedder:
    name = "none"
    model = ""
    dimensions = 0

    @property
    def model_id(self) -> str:
        return f"{self.name}:{self.model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


class HashingEmbedder(Embedder):
    name = "hashing"
    model = "v1-512"
    dimensions = 512

    def _bucket(self, feature: str) -> tuple[int, float]:
        h = int.from_bytes(hashlib.blake2b(feature.encode(), digest_size=8).digest(), "big")
        return h % self.dimensions, (1.0 if (h >> 63) & 1 else -1.0)

    def _one(self, text: str) -> list[float]:
        v = [0.0] * self.dimensions
        words = terms(text)
        feats: list[tuple[str, float]] = [(f"w:{w}", 1.0) for w in words]
        feats += [(f"b:{a}_{b}", 0.6) for a, b in zip(words, words[1:])]
        for w in words:
            padded = f"<{w}>"
            grams = [padded[i:i + 4] for i in range(max(1, len(padded) - 3))]
            feats += [(f"c:{g}", 0.35 / len(grams)) for g in grams]
        for f, weight in feats:
            i, sign = self._bucket(f)
            v[i] += sign * weight
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [round(x / norm, 6) for x in v]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]


class OpenAICompatibleEmbedder(Embedder):
    name = "openai_compatible"
    batch_size = 32

    def __init__(self, s: Settings):
        self.model = s.embedding_model or "nomic-embed-text"
        self.base_url = (s.embedding_base_url or "http://ollama:11434/v1").rstrip("/")
        self.api_key = s.embedding_api_key
        self.timeout = s.llm_timeout_seconds

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i:i + self.batch_size]
            try:
                r = httpx.post(f"{self.base_url}/embeddings", json={"model": self.model, "input": batch},
                               headers=headers, timeout=self.timeout)
            except httpx.HTTPError as exc:
                raise EmbeddingError(f"Embedding endpoint unreachable: {exc.__class__.__name__}")
            if r.status_code >= 400:
                raise EmbeddingError(f"Embedding endpoint error {r.status_code}")
            data = sorted(r.json().get("data", []), key=lambda d: d.get("index", 0))
            if len(data) != len(batch):
                raise EmbeddingError("Embedding endpoint returned the wrong number of vectors")
            for d in data:
                vec = [float(x) for x in d["embedding"]]
                norm = math.sqrt(sum(x * x for x in vec)) or 1.0
                out.append([x / norm for x in vec])
        if out:
            self.dimensions = len(out[0])
        return out


def get_embedder(settings: Settings | None = None) -> Embedder:
    s = settings or get_settings()
    kind = s.embedding_provider
    if kind in ("", "hashing", "builtin"):
        return HashingEmbedder()
    if kind in ("openai_compatible", "ollama", "vllm", "tei"):
        e = OpenAICompatibleEmbedder(s)
        if s.outbound_network == "deny" and not _is_local(e.base_url):
            raise EmbeddingError("Embedding endpoint must be local/private when OUTBOUND_NETWORK=deny")
        return e
    raise EmbeddingError(f"Unknown embedding provider: {kind}")
