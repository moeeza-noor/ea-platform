"""OpenID Connect single sign-on against a simulated identity provider: signed ID tokens, PKCE, state and nonce
checks, account linking rules, one-time hand-off and the deny-outbound policy."""
import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, unquote, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from conftest import PASSWORD, make_client, register

ISSUER = "https://idp.example.com"
SSO_ENV = {"OIDC_ISSUER": ISSUER, "OIDC_CLIENT_ID": "ea-app", "OIDC_CLIENT_SECRET": "s3cret",
           "OIDC_REDIRECT_URI": "https://ea.example.com/api/auth/oidc/callback", "PUBLIC_URL": "https://ea.example.com"}


class FakeIdP:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "k1"
        self.codes = {}
        self.claims_override = {}
        self.sign_with = None

    def jwks(self):
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [{**jwk, "kid": self.kid, "use": "sig", "alg": "RS256"}]}

    def discovery(self):
        return {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/authorize", "token_endpoint": ISSUER + "/token",
                "jwks_uri": ISSUER + "/jwks", "userinfo_endpoint": ISSUER + "/userinfo",
                "token_endpoint_auth_methods_supported": ["client_secret_basic"]}

    def authorize(self, url, sub, email, verified=True, name="Sam Sso"):
        q = parse_qs(urlparse(url).query)
        assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["ea-app"]
        code = f"code-{len(self.codes)}"
        self.codes[code] = {"nonce": q["nonce"][0], "challenge": q["code_challenge"][0], "sub": sub, "email": email,
                            "verified": verified, "name": name}
        return code, q["state"][0]

    def token(self, data, auth):
        assert auth == ("ea-app", "s3cret")
        c = self.codes.pop(data["code"])  # codes are single-use
        verifier_hash = base64.urlsafe_b64encode(hashlib.sha256(data["code_verifier"].encode()).digest()).decode().rstrip("=")
        assert verifier_hash == c["challenge"], "PKCE verifier does not match"
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": "ea-app", "sub": c["sub"], "iat": now, "exp": now + 300, "nonce": c["nonce"],
                  "email": c["email"], "email_verified": c["verified"], "name": c["name"], **self.claims_override}
        token = jwt.encode(claims, self.sign_with or self.key, algorithm="RS256", headers={"kid": self.kid})
        return {"id_token": token, "access_token": "at", "token_type": "Bearer"}


@pytest.fixture
def idp(monkeypatch):
    fake = FakeIdP()
    from app.core import oidc

    def get_json(url):
        oidc._check_network(url)
        return {"/.well-known/openid-configuration": fake.discovery, "/jwks": fake.jwks}[urlparse(url).path]()

    class Resp:
        def __init__(self, status, body):
            self.status_code, self._body = status, body

        def json(self):
            return self._body

    def post(url, data=None, auth=None, **kw):
        assert url == ISSUER + "/token"
        try:
            return Resp(200, fake.token(data, auth))
        except (KeyError, AssertionError):
            return Resp(400, {"error": "invalid_grant"})

    monkeypatch.setattr(oidc, "_get_json", get_json)
    monkeypatch.setattr(oidc.httpx, "post", post)
    monkeypatch.setattr(oidc, "userinfo", lambda at: {})
    return fake


def _sign_in(client, idp, sub, email, verified=True, tamper_state=False):
    # https, as in production: the state cookie is Secure and a browser would not send it over plain http
    r = client.get("https://testserver/api/auth/oidc/start", follow_redirects=False)
    assert r.status_code == 302, r.text
    assert r.headers["location"].startswith(ISSUER + "/authorize")
    assert "httponly" in r.headers["set-cookie"].lower() and "secure" in r.headers["set-cookie"].lower()
    code, state = idp.authorize(r.headers["location"], sub, email, verified)
    r = client.get("https://testserver/api/auth/oidc/callback", params={"code": code, "state": "x" + state if tamper_state else state},
                   follow_redirects=False)
    assert r.status_code == 302
    frag = urlparse(r.headers["location"]).fragment
    assert r.headers["location"].startswith("https://ea.example.com/#")
    key, _, value = frag.partition("=")
    return key, unquote(value)


def test_sso_links_verified_email_and_hands_off_once(tmp_path, idp):
    with make_client(tmp_path, extra=SSO_ENV) as client:
        assert client.get("/api/config").json()["sso"]["enabled"] is True
        register(client, "sam@acme.test", "Acme")
        key, token = _sign_in(client, idp, "idp-user-1", "Sam@Acme.test")
        assert key == "sso", token
        r = client.post("/api/auth/oidc/exchange", json={"token": token})
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["user"]["email"] == "sam@acme.test" and s["user"]["sso_linked"] and s["session"]["mfa"] is True
        assert s["current_workspace"]["name"] == "Acme"
        # the hand-off token is single-use
        assert client.post("/api/auth/oidc/exchange", json={"token": token}).status_code == 401
        # and is not an access token
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        # the next sign-in finds the account by subject, even if the email at the provider changed
        key, token = _sign_in(client, idp, "idp-user-1", "sam.new@acme.test")
        assert client.post("/api/auth/oidc/exchange", json={"token": token}).json()["user"]["email"] == "sam@acme.test"


def test_sso_rejections(tmp_path, idp):
    with make_client(tmp_path, extra={**SSO_ENV, "OIDC_ALLOWED_DOMAINS": "acme.test"}) as client:
        register(client, "sam@acme.test", "Acme")
        # unverified email never takes over an existing account
        key, msg = _sign_in(client, idp, "attacker", "sam@acme.test", verified=False)
        assert key == "sso_error" and "not verified" in msg
        # wrong domain
        key, msg = _sign_in(client, idp, "x", "eve@evil.test")
        assert key == "sso_error" and "evil.test" in msg
        # no account and no auto-provisioning (SaaS default)
        key, msg = _sign_in(client, idp, "new", "new@acme.test")
        assert key == "sso_error" and "No account" in msg
        # state mismatch (CSRF / mix-up)
        key, msg = _sign_in(client, idp, "idp-user-1", "sam@acme.test", tamper_state=True)
        assert key == "sso_error" and "state" in msg
        # forged ID token (signed by another key)
        idp.sign_with = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key, msg = _sign_in(client, idp, "idp-user-1", "sam@acme.test")
        assert key == "sso_error" and "rejected" in msg
        idp.sign_with = None
        # token for another client, or replayed with another nonce
        for override, expect in (({"aud": "other-app"}, "rejected"), ({"nonce": "old"}, "nonce"),
                                 ({"iss": "https://evil.example.com"}, "rejected")):
            idp.claims_override = override
            key, msg = _sign_in(client, idp, "idp-user-1", "sam@acme.test")
            assert key == "sso_error" and expect in msg, (override, msg)
        idp.claims_override = {}
        # callback without the state cookie (started in another browser)
        client.cookies.clear()
        r = client.get("/api/auth/oidc/callback", params={"code": "c", "state": "s"}, follow_redirects=False)
        assert "sso_error" in r.headers["location"]


def test_sso_auto_provision_dedicated_and_local_only(tmp_path, idp):
    env = {**SSO_ENV, "OIDC_DEFAULT_ROLE": "architect", "BOOTSTRAP_ADMIN_EMAIL": "admin@corp.test",
           "BOOTSTRAP_ADMIN_PASSWORD": PASSWORD}
    with make_client(tmp_path, profile="dedicated", extra={**env, "OUTBOUND_NETWORK": "allow"}) as client:
        key, token = _sign_in(client, idp, "emp-7", "jo@corp.test")
        assert key == "sso", token
        s = client.post("/api/auth/oidc/exchange", json={"token": token}).json()
        assert s["user"]["has_password"] is False
        assert [w["role"] for w in s["workspaces"]] == ["architect"]
        # SSO-only accounts cannot sign in with a password
        assert client.post("/api/auth/login", json={"email": "jo@corp.test", "password": "sso-only"}).status_code == 401

    with make_client(tmp_path / "deny", profile="dedicated", extra={**env, "OUTBOUND_NETWORK": "deny"}) as client:
        r = client.get("/api/auth/oidc/start", follow_redirects=False)
        assert "sso_error" in r.headers["location"] and "internal network" in unquote(r.headers["location"])


def test_sso_disabled_by_default(client):
    assert client.get("/api/auth/oidc/start", follow_redirects=False).status_code == 404
    assert client.get("/api/config").json()["sso"]["enabled"] is False


def test_sso_configuration_rules(tmp_path, monkeypatch):
    from conftest import _configure
    from app.core import config, crypto
    _configure(tmp_path, extra={"OIDC_ISSUER": ISSUER, "OIDC_CLIENT_ID": "ea-app", "PUBLIC_URL": "https://ea.example.com/"})
    s = config.get_settings()
    assert s.oidc_redirect_uri == "https://ea.example.com/api/auth/oidc/callback"  # derived from PUBLIC_URL
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATA_ENCRYPTION_KEY", crypto.generate_key())
    monkeypatch.delenv("PUBLIC_URL")
    config.get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="PUBLIC_URL"):
        config.get_settings()
    monkeypatch.delenv("DATA_ENCRYPTION_KEY")
    monkeypatch.delenv("OIDC_ISSUER")
    config.get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="DATA_ENCRYPTION_KEY"):
        config.get_settings()
    config.get_settings.cache_clear()
