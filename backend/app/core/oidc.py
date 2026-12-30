"""OpenID Connect client (authorization code flow with PKCE, ID tokens verified against the provider's JWKS).

Works with any standards-compliant identity provider: Microsoft Entra ID, Okta, Google Workspace, Auth0,
Keycloak, Authentik, ADFS. In an air-gapped deployment the provider must be reachable inside the customer's
network; with ``OUTBOUND_NETWORK=deny`` a public issuer is refused, just like a public AI endpoint.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time

import httpx
import jwt

from .config import get_settings

_cache: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()
TTL = 3600


class OIDCError(RuntimeError):
    pass


def _check_network(url: str):
    s = get_settings()
    if s.outbound_network == "deny":
        from ..agents.llm import _is_local
        if not _is_local(url):
            raise OIDCError("OUTBOUND_NETWORK=deny: the identity provider must be on the internal network")


def _get_json(url: str) -> dict:
    _check_network(url)
    try:
        r = httpx.get(url, timeout=10)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise OIDCError(f"Identity provider unreachable: {exc.__class__.__name__}") from exc


def _cached(key: str, loader):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < TTL:
            return hit[1]
    value = loader()
    with _lock:
        _cache[key] = (time.time(), value)
    return value


def discovery() -> dict:
    s = get_settings()
    doc = _cached("discovery:" + s.oidc_issuer, lambda: _get_json(s.oidc_issuer + "/.well-known/openid-configuration"))
    if doc.get("issuer", "").rstrip("/") != s.oidc_issuer:
        raise OIDCError("Discovery document issuer does not match OIDC_ISSUER")
    return doc


def _jwks(refresh: bool = False) -> dict:
    uri = discovery()["jwks_uri"]
    if refresh:
        with _lock:
            _cache.pop("jwks:" + uri, None)
    return _cached("jwks:" + uri, lambda: _get_json(uri))


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def authorization_url(state: str, nonce: str, challenge: str) -> str:
    s = get_settings()
    params = httpx.QueryParams({
        "response_type": "code", "client_id": s.oidc_client_id, "redirect_uri": s.oidc_redirect_uri,
        "scope": s.oidc_scopes, "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return f"{discovery()['authorization_endpoint']}?{params}"


def exchange_code(code: str, verifier: str) -> dict:
    s = get_settings()
    endpoint = discovery()["token_endpoint"]
    _check_network(endpoint)
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": s.oidc_redirect_uri,
            "code_verifier": verifier, "client_id": s.oidc_client_id}
    auth = None
    if s.oidc_client_secret:
        methods = discovery().get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if "client_secret_basic" in methods:
            auth = (s.oidc_client_id, s.oidc_client_secret)
        else:
            data["client_secret"] = s.oidc_client_secret
    try:
        r = httpx.post(endpoint, data=data, auth=auth, timeout=15, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise OIDCError(f"Token endpoint unreachable: {exc.__class__.__name__}") from exc
    if r.status_code != 200:
        raise OIDCError(f"The identity provider rejected the sign-in (HTTP {r.status_code})")
    return r.json()


def verify_id_token(id_token: str, nonce: str) -> dict:
    s = get_settings()
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as exc:
        raise OIDCError("Malformed ID token") from exc
    alg = header.get("alg")
    if alg not in ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"):
        raise OIDCError(f"ID token algorithm {alg!r} is not accepted")

    def find_key(jwks: dict):
        for k in jwks.get("keys", []):
            if k.get("kid") == header.get("kid") or (header.get("kid") is None and len(jwks.get("keys", [])) == 1):
                return jwt.PyJWK(k, algorithm=alg).key
        return None

    key = find_key(_jwks()) or find_key(_jwks(refresh=True))  # provider rotated its keys
    if key is None:
        raise OIDCError("ID token signed with an unknown key")
    try:
        claims = jwt.decode(id_token, key, algorithms=[alg], audience=s.oidc_client_id, issuer=discovery()["issuer"],
                            options={"require": ["exp", "iat", "sub", "iss", "aud"]}, leeway=60)
    except jwt.PyJWTError as exc:
        raise OIDCError(f"ID token rejected: {exc}") from exc
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OIDCError("ID token nonce mismatch")
    azp = claims.get("azp")
    if isinstance(claims.get("aud"), list) and len(claims["aud"]) > 1 and azp != s.oidc_client_id:
        raise OIDCError("ID token was issued to another client")
    return claims


def userinfo(access_token: str) -> dict:
    endpoint = discovery().get("userinfo_endpoint")
    if not endpoint or not access_token:
        return {}
    _check_network(endpoint)
    try:
        r = httpx.get(endpoint, headers={"Authorization": f"Bearer {access_token}"}, timeout=10)
        return r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        return {}


def reset_cache():
    with _lock:
        _cache.clear()
