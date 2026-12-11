"""Database engines and tenant-scoped sessions.

Two roles (ADR-0005):
- `kelvin` (owner): migrations, seeding, cross-tenant platform jobs. Bypasses RLS.
- `kelvin_app` (app): every request/job. Subject to RLS; must set app.tenant_id per transaction.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from kelvin.config import get_settings


@lru_cache
def app_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=10, max_overflow=20)


@lru_cache
def admin_engine() -> Engine:
    return create_engine(get_settings().admin_database_url, pool_pre_ping=True, pool_size=5)


@contextmanager
def tenant_session(tenant_id: str) -> Iterator[Session]:
    """Session bound to one tenant. RLS filters every query; commit on success, rollback on error."""
    sess = sessionmaker(bind=app_engine(), expire_on_commit=False)()
    try:
        sess.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        yield sess
        sess.commit()
    except Exception:
        sess.rollback()
        raise
    finally:
        sess.close()


def reset_tenant_context(sess: Session, tenant_id: str) -> None:
    """set_config(..., true) is transaction-local; call after an explicit commit inside a session."""
    sess.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


@contextmanager
def admin_session() -> Iterator[Session]:
    sess = sessionmaker(bind=admin_engine(), expire_on_commit=False)()
    try:
        yield sess
        sess.commit()
    except Exception:
        sess.rollback()
        raise
    finally:
        sess.close()
