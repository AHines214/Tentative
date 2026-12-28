import sqlite3
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import settings

# Prepare connect args for SQLite
connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False
)


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def migrate_schema():
    """Apply small safe upgrades for schemas created before explicit migrations existed."""
    if engine.dialect.name != "postgresql":
        return
    columns = inspect(engine).get_columns("rsvps")
    contact = next((column for column in columns if column["name"] == "participant_email_or_phone"), None)
    if contact and getattr(contact["type"], "length", None) and contact["type"].length < 512:
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE rsvps ALTER COLUMN participant_email_or_phone TYPE VARCHAR(512)"
            ))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
