from alembic import context
from sqlalchemy import create_engine, pool

from app.core.settings import get_settings
from app.models import Base

config = context.config
target_metadata = Base.metadata
url = config.attributes.get("database_url") or get_settings().database_url

if context.is_offline_mode():
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url, poolclass=pool.NullPool).connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
