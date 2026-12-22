"""Database connection and initialization logic.

This module handles SQLite database connection using SQLModel with async support.
It provides functions to initialize the database and create tables on startup.
"""

from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.core.config import settings
from app.models import Event, GlobalWishlist, Participant, User  # noqa: F401 (registers tables)

_is_sqlite = make_url(settings.database_url).get_backend_name() == "sqlite"

# Create async engine
engine = create_async_engine(
    settings.database_url,
    echo=False,
    # Needed for SQLite only; other drivers reject this argument.
    connect_args={"check_same_thread": False} if _is_sqlite else {},
)

# Create async session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_session():
    """Get async database session for FastAPI dependency injection.

    Yields:
        AsyncSession: Database session

    Example:
        Used as FastAPI dependency:
        async def my_route(session: AsyncSession = Depends(get_session)):
            ...
    """
    async with AsyncSessionLocal() as session:
        yield session


async def init_db() -> None:
    """Initialize database and create all tables.

    This function should be called on application startup to ensure
    all database tables are created. It also ensures the data directory exists.

    Example:
        await init_db()
    """
    # Ensure the directory of a file-based SQLite database exists
    if _is_sqlite:
        db_path = make_url(settings.database_url).database
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    async with engine.begin() as conn:
        if _is_sqlite:
            # Serialize schema inspection and upgrades across starting workers.
            await conn.exec_driver_sql("BEGIN IMMEDIATE")
        await conn.run_sync(SQLModel.metadata.create_all)
        await conn.run_sync(upgrade_schema)


def upgrade_schema(conn: Connection) -> None:
    """Add columns to persistent databases created by an earlier release."""
    additions = {
        "user": {
            "invite_attempt_window": "INTEGER NOT NULL DEFAULT 0",
            "invite_attempt_count": "INTEGER NOT NULL DEFAULT 0",
            "onboarding_pending": "BOOLEAN NOT NULL DEFAULT FALSE",
        },
        "globalwishlist": {
            "price_min_cents": "INTEGER",
            "price_max_cents": "INTEGER",
            "completed_lines": "JSON NOT NULL DEFAULT '[]'",
            "additional_info": "TEXT NOT NULL DEFAULT ''",
            "item_links": "JSON NOT NULL DEFAULT '{}'",
        },
        "participant": {
            "wishlist_id": "INTEGER REFERENCES globalwishlist(id)",
            "ignored_user_id": "INTEGER REFERENCES \"user\"(id)",
            "wishlist_info": "TEXT NOT NULL DEFAULT ''",
            "wishlist_items": "JSON",
        },
    }
    inspector = inspect(conn)
    for table, columns in additions.items():
        existing = {column["name"] for column in inspector.get_columns(table)}
        quoted_table = conn.dialect.identifier_preparer.quote(table)
        for name, definition in columns.items():
            if name not in existing:
                optional = "IF NOT EXISTS " if conn.dialect.name == "postgresql" else ""
                conn.exec_driver_sql(
                    f"ALTER TABLE {quoted_table} ADD COLUMN {optional}{name} {definition}"
                )

    conn.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_participant_wishlist_id ON participant (wishlist_id)"
    )
