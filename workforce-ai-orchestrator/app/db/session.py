from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings


def _async_database_url(value: str) -> str:
    url = make_url(value)
    if url.drivername == "sqlite":
        url = url.set(drivername="sqlite+aiosqlite")
    elif url.drivername == "postgresql":
        url = url.set(drivername="postgresql+asyncpg")
    return url.render_as_string(hide_password=False)


database_url = _async_database_url(settings.database_url)
engine = create_async_engine(
    database_url,
    echo=False,
    pool_pre_ping=database_url.startswith("postgresql+asyncpg://"),
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def init_db() -> None:
    """Check connectivity and require an Alembic-managed schema before serving traffic."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
        has_version_table = await connection.run_sync(
            lambda sync_connection: inspect(sync_connection).has_table("alembic_version")
        )
        if not has_version_table:
            raise RuntimeError(
                "Database schema is not migrated; run 'alembic upgrade head' before starting WAO."
            )
        version = await connection.scalar(
            text("SELECT version_num FROM alembic_version ORDER BY version_num DESC LIMIT 1")
        )
        if version is None:
            raise RuntimeError("Alembic version table is empty; run 'alembic upgrade head'.")


async def close_db() -> None:
    await engine.dispose()
