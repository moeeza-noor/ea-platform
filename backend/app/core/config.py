"""Runtime configuration.

Both commercial models (multi-tenant SaaS and dedicated enterprise deployment)
run the same code. Behaviour differences are driven only by the settings below.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    value = os.environ.get(name)
    return int(value) if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    deployment_profile: str = "saas"  # saas | dedicated
    environment: str = "development"  # development | production | test
    database_url: str = "sqlite:///./data/ea.sqlite"
    secret_key: str = ""
    access_token_minutes: int = 12 * 60
    storage_dir: Path = Path("./data/storage")
    max_upload_mb: int = 20
    allow_registration: bool = True
    cors_origins: tuple[str, ...] = ()

    # AI provider: none (deterministic engine) | anthropic | openai_compatible
    llm_provider: str = "none"
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: int = 60
    outbound_network: str = "allow"  # allow | deny (dedicated/air-gapped)

    # Semantic retrieval. hashing: built-in, offline, no model (lexical-semantic fallback);
    # openai_compatible: any /v1/embeddings server (Ollama nomic-embed-text, vLLM, TEI, a corporate gateway).
    embedding_provider: str = "hashing"
    embedding_model: str = ""
    embedding_base_url: str = ""
    embedding_api_key: str = ""

    # Commercial
    credits_per_turn: int = 1
    trial_credits: int = 200
    license_file: str = ""
    license_public_key: str = ""

    rate_limit_per_minute: int = 120
    redis_url: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def is_saas(self) -> bool:
        return self.deployment_profile == "saas"

    @property
    def is_dedicated(self) -> bool:
        return self.deployment_profile == "dedicated"

    @property
    def features(self) -> dict[str, bool]:
        return {
            "billing": self.is_saas,
            "platform_console": self.is_saas,
            "partners": self.is_saas,
            "self_registration": self.allow_registration,
            "licensing": self.is_dedicated,
            "consultant_access": True,
        }


@lru_cache
def get_settings() -> Settings:
    profile = os.environ.get("DEPLOYMENT_PROFILE", "saas").lower()
    if profile not in {"saas", "dedicated"}:
        raise RuntimeError("DEPLOYMENT_PROFILE must be 'saas' or 'dedicated'")
    environment = os.environ.get("APP_ENV", "development").lower()
    secret = os.environ.get("SECRET_KEY", "")
    if not secret:
        if environment == "production":
            raise RuntimeError("SECRET_KEY must be set in production")
        secret = secrets.token_urlsafe(48)
    if environment == "production" and len(secret) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 characters in production")
    default_reg = profile == "saas"
    settings = Settings(
        deployment_profile=profile,
        environment=environment,
        database_url=os.environ.get("DATABASE_URL", "sqlite:///./data/ea.sqlite"),
        secret_key=secret,
        access_token_minutes=_int("ACCESS_TOKEN_MINUTES", 12 * 60),
        storage_dir=Path(os.environ.get("STORAGE_DIR", "./data/storage")),
        max_upload_mb=_int("MAX_UPLOAD_MB", 20),
        allow_registration=_bool("ALLOW_REGISTRATION", default_reg),
        cors_origins=tuple(o for o in os.environ.get("CORS_ORIGINS", "").split(",") if o),
        llm_provider=os.environ.get("LLM_PROVIDER", "none").lower(),
        llm_model=os.environ.get("LLM_MODEL", ""),
        llm_base_url=os.environ.get("LLM_BASE_URL", ""),
        llm_api_key=os.environ.get("LLM_API_KEY", ""),
        llm_timeout_seconds=_int("LLM_TIMEOUT_SECONDS", 60),
        outbound_network=os.environ.get("OUTBOUND_NETWORK", "deny" if profile == "dedicated" else "allow"),
        embedding_provider=os.environ.get("EMBEDDING_PROVIDER", "hashing").lower(),
        embedding_model=os.environ.get("EMBEDDING_MODEL", ""),
        embedding_base_url=os.environ.get("EMBEDDING_BASE_URL", ""),
        embedding_api_key=os.environ.get("EMBEDDING_API_KEY", ""),
        credits_per_turn=_int("CREDITS_PER_TURN", 1),
        trial_credits=_int("TRIAL_CREDITS", 200),
        license_file=os.environ.get("LICENSE_FILE", ""),
        license_public_key=os.environ.get("LICENSE_PUBLIC_KEY", ""),
        rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", 120),
        redis_url=os.environ.get("REDIS_URL", ""),
    )
    return settings
