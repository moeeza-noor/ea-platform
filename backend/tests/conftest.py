import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _configure(tmp_path, profile="saas", extra=None):
    os.environ.update({
        "DEPLOYMENT_PROFILE": profile,
        "APP_ENV": "test",
        "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/test.sqlite",
        "SECRET_KEY": "test-secret-key-that-is-long-enough-123456",
        "STORAGE_DIR": str(tmp_path / "storage"),
        "LLM_PROVIDER": "none",
        "RATE_LIMIT_PER_MINUTE": "10000",
        "FRONTEND_DIST": str(tmp_path / "no-dist"),
    })
    for k in ("ALLOW_REGISTRATION", "OUTBOUND_NETWORK", "LICENSE_PUBLIC_KEY", "TRIAL_CREDITS", "BOOTSTRAP_ADMIN_EMAIL",
              "BOOTSTRAP_ADMIN_PASSWORD", "EMBEDDING_PROVIDER", "EMBEDDING_BASE_URL", "EMBEDDING_MODEL", "EMBEDDING_API_KEY",
              "DATA_ENCRYPTION_KEY", "DATA_ENCRYPTION_OLD_KEYS", "OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET",
              "OIDC_REDIRECT_URI", "OIDC_ALLOWED_DOMAINS", "OIDC_AUTO_PROVISION", "OIDC_DEFAULT_ROLE",
              "OIDC_SATISFIES_MFA", "PUBLIC_URL", "DELETION_GRACE_DAYS"):
        os.environ.pop(k, None)
    os.environ.update(extra or {})
    from app.core import config, db
    config.get_settings.cache_clear()
    db.reset_engine()
    from app.core.deps import limiter
    limiter.reset()
    from app.core import oidc
    oidc.reset_cache()


def make_client(tmp_path, profile="saas", extra=None):
    _configure(tmp_path, profile, extra)
    import importlib
    import app.main as main
    importlib.reload(main)
    from fastapi.testclient import TestClient
    from app.core.db import Base, get_engine
    if os.environ.get("TEST_DATABASE_URL"):
        eng = get_engine()
        with eng.begin() as c:
            c.exec_driver_sql("DROP OWNED BY CURRENT_USER")  # keeps extensions the superuser installed (pgvector)
    return TestClient(main.app)


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


PASSWORD = "Str0ngPassw0rd!"


def register(client, email="owner@acme.test", org="Acme Bank", industry=None):
    r = client.post("/api/auth/register", json={"full_name": "Owner Person", "email": email, "password": PASSWORD,
                                                 "organization": org, "industry": industry})
    assert r.status_code == 200, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data


def sse(response_text: str) -> list[dict]:
    events = []
    for block in response_text.split("\n\n"):
        data = [l[6:] for l in block.splitlines() if l.startswith("data: ")]
        if data:
            events.append(json.loads("".join(data)))
    return events


def say(client, headers, conv_id, text):
    r = client.post(f"/api/conversations/{conv_id}/messages", json={"content": text}, headers=headers)
    assert r.status_code == 200, r.text
    events = sse(r.text)
    assert events and events[-1]["type"] == "done", events[-3:]
    return events


@pytest.fixture
def owner(client):
    h, data = register(client)
    conv = client.post("/api/conversations", json={}, headers=h).json()
    return {"h": h, "data": data, "conv": conv["id"]}
