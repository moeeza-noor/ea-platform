"""Runtime configuration.

Both commercial models (multi-tenant SaaS and dedicated enterprise deployment)
run the same code. Behaviour differences are driven only by the settings below.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field, replace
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


def _list(name: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in os.environ.get(name, "").split(",") if x.strip())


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

    # Encryption at rest: base64 32-byte master key (KEK). Wraps one data key per workspace. OLD keys only decrypt.
    data_encryption_key: str = ""
    data_encryption_old_keys: tuple[str, ...] = ()

    # Single sign-on (OpenID Connect), deployment-wide. Disabled unless issuer and client id are set.
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""  # https://<host>/api/auth/oidc/callback
    oidc_scopes: str = "openid email profile"
    oidc_label: str = "Single sign-on"
    oidc_allowed_domains: tuple[str, ...] = ()
    oidc_auto_provision: bool = False  # create accounts on first SSO sign-in (dedicated: joins the workspace)
    oidc_default_role: str = "viewer"
    oidc_satisfies_mfa: bool = True  # the identity provider enforces MFA for SSO sessions
    public_url: str = ""  # where the browser reaches the app; used for redirects after SSO

    mfa_issuer: str = "Virtual Enterprise Architect"
    deletion_grace_days: int = 30  # closed workspaces stay exportable this long, then are purged
    redis_url: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def is_saas(self) -> bool:
        return self.deployment_profile == "saas"

    @property
    def is_dedicated(self) -> bool:
        return self.deployment_profile == "dedicated"

    @property
    def sso_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id)

    @property
    def features(self) -> dict[str, bool]:
        return {
            "billing": self.is_saas,
            "platform_console": self.is_saas,
            "partners": self.is_saas,
            "self_registration": self.allow_registration,
            "licensing": self.is_dedicated,
            "consultant_access": True,
            "sso": self.sso_enabled,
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
        data_encryption_key=os.environ.get("DATA_ENCRYPTION_KEY", ""),
        data_encryption_old_keys=_list("DATA_ENCRYPTION_OLD_KEYS"),
        oidc_issuer=os.environ.get("OIDC_ISSUER", "").rstrip("/"),
        oidc_client_id=os.environ.get("OIDC_CLIENT_ID", ""),
        oidc_client_secret=os.environ.get("OIDC_CLIENT_SECRET", ""),
        oidc_redirect_uri=os.environ.get("OIDC_REDIRECT_URI", ""),
        oidc_scopes=os.environ.get("OIDC_SCOPES", "openid email profile"),
        oidc_label=os.environ.get("OIDC_LABEL", "Single sign-on"),
        oidc_allowed_domains=tuple(d.lower().lstrip("@") for d in _list("OIDC_ALLOWED_DOMAINS")),
        oidc_auto_provision=_bool("OIDC_AUTO_PROVISION", profile == "dedicated"),
        oidc_default_role=os.environ.get("OIDC_DEFAULT_ROLE", "viewer"),
        oidc_satisfies_mfa=_bool("OIDC_SATISFIES_MFA", True),
        public_url=os.environ.get("PUBLIC_URL", "").rstrip("/"),
        mfa_issuer=os.environ.get("MFA_ISSUER", "Virtual Enterprise Architect"),
        deletion_grace_days=_int("DELETION_GRACE_DAYS", 30),
    )
    if settings.sso_enabled and not settings.oidc_redirect_uri and settings.public_url:
        settings = replace(settings, oidc_redirect_uri=settings.public_url + "/api/auth/oidc/callback")
    if environment == "production" and settings.sso_enabled and not settings.public_url:
        raise RuntimeError("PUBLIC_URL must be set when single sign-on is enabled (e.g. https://ea.example.com)")
    if environment == "production" and not settings.data_encryption_key:
        raise RuntimeError("DATA_ENCRYPTION_KEY must be set in production (deploy/scripts/install.sh generates one)")
    return settings
