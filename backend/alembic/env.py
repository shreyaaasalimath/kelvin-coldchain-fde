"""Alembic runs as the owner role (KELVIN_ADMIN_DATABASE_URL)."""
from alembic import context
from sqlalchemy import create_engine

from kelvin.config import get_settings
from kelvin.models import Base

target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine = create_engine(get_settings().admin_database_url)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
