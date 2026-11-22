"""Sign-in and project membership for the service (docs/design/2026-11-22-domain-evidence-service.md, "Access control"
and the team review's security controls).

- Tokens are Tapis access tokens from the `portals` tenant (DSO pattern). They are verified by calling the tenant's userinfo
  endpoint (signature checking stays with Tapis; no new library is needed), after checking locally that the token is a
  well-formed JWT for the expected tenant and not expired. Results are cached for at most CACHE_SECONDS and never past the
  token's expiry, keyed by the token's sha256 (the token itself is never stored or logged).
- Membership comes only from the store, looked up server-side from the domain; a client never supplies a project id for a
  domain-scoped request. Non-members get 404, so a domain's existence is not revealed.
- A development sign-in (`DSS_AUTH_MODE=dev`) accepts an `X-Dev-User` header, only from loopback, only when not running on
  a Tapis pod; tests and the local stack use it.
"""
import base64
import collections
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass

import httpx
from fastapi import HTTPException, Request

from .store import USERNAME_PATTERN

CACHE_SECONDS = 60
CACHE_SIZE = 2048
TAPIS_HOSTS = frozenset({"portals.tapis.io"})
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})
ROLE_RANK = {"member": 1, "reviewer": 2, "admin": 3}


class AuthError(Exception):
    """Sign-in failed. The message is generic; nothing about the token is included."""


@dataclass(frozen=True)
class Principal:
    username: str
    tenant: str


def _b64json(segment):
    padded = segment + "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode()))


def token_claims(token):
    """The unverified claims of a JWT, for pre-checks only (tenant, expiry, username). Raises AuthError if malformed."""
    if not isinstance(token, str) or len(token) > 8192 or token.count(".") != 2:
        raise AuthError("invalid token")
    try:
        claims = _b64json(token.split(".")[1])
    except (ValueError, json.JSONDecodeError):
        raise AuthError("invalid token") from None
    if not isinstance(claims, dict):
        raise AuthError("invalid token")
    return claims


class TapisTokenVerifier:
    """Verifies Tapis access tokens against one tenant's userinfo endpoint, with a short bounded cache."""

    def __init__(self, base_url="https://portals.tapis.io", tenant="portals", transport=None, clock=time.time, cache_seconds=CACHE_SECONDS):
        parsed = httpx.URL(base_url)
        if parsed.scheme != "https" or parsed.host not in TAPIS_HOSTS:
            raise ValueError("the sign-in tenant must be https://portals.tapis.io")
        self.base_url, self.tenant, self.clock = str(parsed).rstrip("/"), tenant, clock
        self.cache_seconds = min(cache_seconds, CACHE_SECONDS)
        self._client = httpx.Client(transport=transport, timeout=10, follow_redirects=False)
        self._cache = collections.OrderedDict()
        self._lock = threading.Lock()

    def verify(self, token):
        claims = token_claims(token)
        now = self.clock()
        exp = claims.get("exp")
        if not isinstance(exp, (int, float)) or exp <= now:
            raise AuthError("token expired")
        if claims.get("tapis/tenant_id") != self.tenant:
            raise AuthError("token is for another tenant")
        key = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[1] > now:
                self._cache.move_to_end(key)
                if isinstance(hit[0], AuthError):
                    raise hit[0]
                return hit[0]
        try:
            principal = self._userinfo(token, claims)
        except AuthError as exc:
            self._remember(key, exc, min(now + 10, exp))  # cache failures briefly, so a bad token cannot hammer Tapis
            raise
        self._remember(key, principal, min(now + self.cache_seconds, exp))
        return principal

    def _remember(self, key, value, until):
        with self._lock:
            self._cache[key] = (value, until)
            self._cache.move_to_end(key)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)

    def _userinfo(self, token, claims):
        try:
            response = self._client.get(self.base_url + "/v3/oauth2/userinfo", headers={"X-Tapis-Token": token, "Authorization": "Bearer " + token})
        except httpx.HTTPError:
            raise AuthError("sign-in service unreachable") from None
        if response.status_code != 200:
            raise AuthError("token rejected")
        try:
            body = response.json()
        except ValueError:
            raise AuthError("token rejected") from None
        result = body.get("result", body) if isinstance(body, dict) else {}
        username = result.get("username") if isinstance(result, dict) else None
        if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
            raise AuthError("token rejected")
        claimed = claims.get("tapis/username")
        if claimed is not None and claimed != username:
            raise AuthError("token rejected")
        return Principal(username=username, tenant=self.tenant)

    def close(self):
        self._client.close()


class DevAuthenticator:
    """Local development only: trusts X-Dev-User from loopback. Refuses to exist on a Tapis pod."""

    def __init__(self):
        if os.environ.get("TAPIS_POD") or os.environ.get("KUBERNETES_SERVICE_HOST"):
            raise RuntimeError("development sign-in is not allowed on a pod")

    def principal(self, request):
        if request.client is None or request.client.host not in LOOPBACK or request.url.hostname not in LOOPBACK:
            raise AuthError("development sign-in is loopback only")
        user = request.headers.get("x-dev-user", "")
        if not USERNAME_PATTERN.fullmatch(user):
            raise AuthError("missing X-Dev-User")
        return Principal(username=user, tenant="dev")


class TapisAuthenticator:
    def __init__(self, verifier):
        self.verifier = verifier

    def principal(self, request):
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else request.headers.get("x-tapis-token", "").strip()
        if not token:
            raise AuthError("sign-in required")
        return self.verifier.verify(token)


def authenticator_from_env():
    mode = os.environ.get("DSS_AUTH_MODE", "tapis")
    if mode == "dev":
        return DevAuthenticator()
    if mode != "tapis":
        raise ValueError("DSS_AUTH_MODE must be tapis or dev")
    return TapisAuthenticator(TapisTokenVerifier(os.environ.get("DSS_SIGNIN_BASE_URL", "https://portals.tapis.io")))


# ---- FastAPI dependencies --------------------------------------------------------------------------------------------

AUTH_DEPENDENCY_MARK = "_dss_requires_sign_in"


def make_dependencies(authenticator, store):
    """Returns (current_user, member_of) for the service app. Every non-public route depends on current_user; every
    domain-scoped route uses member_of(min_role), which resolves the project from the domain server-side."""

    def current_user(request: Request) -> Principal:
        try:
            principal = authenticator.principal(request)
        except AuthError:
            raise HTTPException(401, {"code": "sign_in_required", "message": "Sign in with your TACC account."}) from None
        request.state.principal = principal
        return principal

    setattr(current_user, AUTH_DEPENDENCY_MARK, True)

    def member_of(min_role="member", drafts=False):
        """`drafts=True` lets plain members reach a domain that is not yet published (paper uploads only: they gather the
        papers while the domain is built). Every other member route sees published domains only."""
        need = ROLE_RANK[min_role]

        def dependency(domain_id: str, request: Request):
            principal = current_user(request)
            project_id = store.domain_project(domain_id) if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", domain_id or "") else None
            role = store.role(project_id, principal.username) if project_id else None
            if role is None:
                raise HTTPException(404, {"code": "not_found", "message": "No such domain."})
            if role == "member" and not drafts and (store.domain(project_id, domain_id) or {}).get("status") != "published":
                raise HTTPException(404, {"code": "not_found", "message": "No such domain."})  # members see published domains only
            if ROLE_RANK[role] < need:
                raise HTTPException(403, {"code": "role_required", "message": f"This needs the {min_role} role in the domain's project."})
            return {"principal": principal, "project_id": project_id, "domain_id": domain_id, "role": role}

        setattr(dependency, AUTH_DEPENDENCY_MARK, True)
        return dependency

    def project_role(min_role="member"):
        need = ROLE_RANK[min_role]

        def dependency(project_id: str, request: Request):
            principal = current_user(request)
            role = store.role(project_id, principal.username) if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", project_id or "") else None
            if role is None:
                raise HTTPException(404, {"code": "not_found", "message": "No such project."})
            if ROLE_RANK[role] < need:
                raise HTTPException(403, {"code": "role_required", "message": f"This needs the {min_role} role in the project."})
            return {"principal": principal, "project_id": project_id, "role": role}

        setattr(dependency, AUTH_DEPENDENCY_MARK, True)
        return dependency

    return current_user, member_of, project_role


def route_requires_sign_in(route):
    """True when a FastAPI route's dependency tree contains a sign-in dependency (used by the every-route test)."""
    stack = [route.dependant]
    while stack:
        dependant = stack.pop()
        if getattr(dependant.call, AUTH_DEPENDENCY_MARK, False):
            return True
        stack.extend(dependant.dependencies)
    return False
