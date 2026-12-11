"""Shared API dependencies: tenant-scoped DB session and idempotency handling."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from kelvin.api.auth import Principal, current_principal
from kelvin.db import tenant_session
from kelvin.models import FeatureFlagOverride, IdempotencyKey


def db(p: Principal = Depends(current_principal)) -> Iterator[Session]:
    with tenant_session(p.tenant) as s:
        # Per-request flag overrides (RLS limits this to the caller's tenant).
        p.flag_overrides = {o.flag: o.enabled for o in s.execute(select(FeatureFlagOverride)).scalars()}
        yield s


def idempotent_replay(sess: Session, tenant: str, key: str | None, body: dict) -> dict | None:
    """Return the stored response for a repeated key; 422 if the key is reused with a different body."""
    if not key:
        return None
    h = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    row = sess.execute(select(IdempotencyKey).where(IdempotencyKey.key == key)).scalar_one_or_none()
    if row is None:
        return None
    if row.request_hash != h:
        raise HTTPException(422, "Idempotency-Key reused with a different request body")
    return row.response


def idempotent_store(sess: Session, tenant: str, key: str | None, body: dict, response: dict) -> None:
    if key:
        h = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        sess.add(IdempotencyKey(tenant_id=tenant, key=key, request_hash=h, response=response))
