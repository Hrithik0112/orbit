from alembic import context
from orbit.config import get_settings
from orbit.db.models import Base
from orbit.db.session import engine_for

url = get_settings().database_url


def include_object(
    _object: object,
    name: str | None,
    type_: str,
    _reflected: bool,
    _compare_to: object,
) -> bool:
    # This PostgreSQL expression index is defined by migration 0006.
    return (type_, name) != ("index", "ix_retrieval_documents_fts")


if context.is_offline_mode():
    context.configure(
        url=url, target_metadata=Base.metadata, literal_binds=True, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine_for(url).connect() as connection:
        context.configure(
            connection=connection, target_metadata=Base.metadata, include_object=include_object
        )
        with context.begin_transaction():
            context.run_migrations()
