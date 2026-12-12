"""Authentication (JWT; OIDC/JWKS in staging/prod) and role-based access control.

Roles: qa_approver, logistics_analyst, auditor, tenant_admin. The tenant comes from the token,
never from a request parameter, so a user cannot address another tenant's data (plus RLS below).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from kelvin.config import get_settings
from kelvin.services import now
from kelvin.tenancy.manifest import TenantManifest, get_manifest

ROLES = {"qa_approver", "logistics_analyst", "auditor", "tenant_admin"}
PERMISSIONS = {
    "case:read": {"qa_approver", "logistics_analyst", "auditor", "tenant_admin"},
    "case:decide": {"qa_approver"},
    "profile:approve": {"qa_approver"},
    "document:write": {"qa_approver", "tenant_admin"},
    "integration:operate": {"tenant_admin"},
    "config:write": {"tenant_admin"},
    "audit:read": {"auditor", "qa_approver", "tenant_admin"},
    "ingest:write": {"tenant_admin"},
}
# SIMULATED demo users for local dev login only (disabled when allow_dev_login=false)
DEV_USERS = {
    "dana.qa@northwind": ("northwind", ["qa_approver"], "Dana Okafor"),
    "priya.ops@northwind": ("northwind", ["logistics_analyst"], "Priya Raman"),
    "alex.audit@northwind": ("northwind", ["auditor"], "Alex Kim"),
    "marcus.admin@northwind": ("northwind", ["tenant_admin", "qa_approver"], "Marcus Lee"),
    "sam.qa@meridian": ("meridian", ["qa_approver"], "Sam Patel"),
    "rita.admin@meridian": ("meridian", ["tenant_admin"], "Rita Gomez"),
}


@dataclass
class Principal:
    sub: str
    name: str
    tenant: str
    roles: list[str]
    # Loaded from feature_flag_overrides by the request's DB dependency, so every API process sees the
    # same flags without restarting. The cached manifest itself is never mutated.
    flag_overrides: dict[str, bool] = field(default_factory=dict)

    @property
    def manifest(self) -> TenantManifest:
        m = get_manifest(self.tenant)
        if not self.flag_overrides:
            return m
        return m.model_copy(update={"features": {**m.features, **self.flag_overrides}})


def issue_token(sub: str, tenant: str, roles: list[str], name: str, ttl_min: int = 480) -> str:
    s = get_settings()
    return jwt.encode({"sub": sub, "name": name, "tenant": tenant, "roles": roles, "iss": s.jwt_issuer,
                       "aud": s.jwt_audience, "iat": now(), "exp": now() + timedelta(minutes=ttl_min)},
                      s.jwt_secret, algorithm="HS256")


@lru_cache
def _jwks_client():
    return jwt.PyJWKClient(get_settings().jwks_url)


def decode(token: str) -> dict:
    s = get_settings()
    if s.jwks_url:  # OIDC: RS256 tokens from the customer's IdP (Okta/Entra), tenant claim mapped by IdP config
        key = _jwks_client().get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256"], audience=s.jwt_audience, issuer=s.jwt_issuer)
    return jwt.decode(token, s.jwt_secret, algorithms=["HS256"], audience=s.jwt_audience, issuer=s.jwt_issuer)


bearer = HTTPBearer(auto_error=False)


def current_principal(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    # Header only: tokens in query strings end up in proxy and access logs. The web app streams SSE via fetch.
    token = cred.credentials if cred else None
    if not token:
        raise HTTPException(401, "missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    try:
        c = decode(token)
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"invalid token: {e}") from None
    roles = [r for r in c.get("roles", []) if r in ROLES]
    try:
        get_manifest(c["tenant"])
    except KeyError:
        raise HTTPException(403, "unknown tenant") from None
    p = Principal(c["sub"], c.get("name", c["sub"]), c["tenant"], roles)
    request.state.principal = p
    return p


def require(permission: str):
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if not set(p.roles) & PERMISSIONS[permission]:
            raise HTTPException(403, f"role(s) {p.roles} lack permission {permission}")
        return p
    return dep
