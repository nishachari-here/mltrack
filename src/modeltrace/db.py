from __future__ import annotations

import os
<<<<<<< HEAD
import re
=======
>>>>>>> 5eba4a13db616db22cdc27164eb83a9bbc9e969b
import sys
from pathlib import Path

from dotenv import load_dotenv
<<<<<<< HEAD
from sqlalchemy import create_engine, event
=======
from sqlalchemy import create_engine, text
>>>>>>> 5eba4a13db616db22cdc27164eb83a9bbc9e969b
from sqlalchemy.engine import Engine


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql://", 1)
    if url.startswith("postgresql://") and "+psycopg" not in url:
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def get_database_url(database_url: str | None = None) -> str:
    load_dotenv()
    url = database_url or os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    return normalize_database_url(url)


def get_engine(database_url: str | None = None, **kwargs) -> Engine:
<<<<<<< HEAD
    url = get_database_url(database_url)
    if url.startswith("sqlite:"):
        connect_args = dict(kwargs.pop("connect_args", {}))
        connect_args.setdefault("check_same_thread", False)
        connect_args.setdefault("timeout", 5)
        engine = create_engine(url, connect_args=connect_args, **kwargs)

        @event.listens_for(engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine
    return create_engine(url, **kwargs)
=======
    return create_engine(get_database_url(database_url), **kwargs)
>>>>>>> 5eba4a13db616db22cdc27164eb83a9bbc9e969b


def init_db(database_url: str | None = None) -> Engine:
    engine = get_engine(database_url)
    schema = Path(__file__).resolve().parents[2] / "database" / "schema.sql"
    if not schema.exists():
        schema = Path(sys.prefix) / "share" / "modeltrace" / "database" / "schema.sql"
    if not schema.exists():
        raise FileNotFoundError(f"ModelTrace database schema not found: {schema}")

<<<<<<< HEAD
    schema_sql = schema.read_text(encoding="utf-8")
    if engine.dialect.name == "sqlite":
        schema_sql = re.sub(
            r"\bSERIAL\s+PRIMARY KEY\b",
            "INTEGER PRIMARY KEY AUTOINCREMENT",
            schema_sql,
            flags=re.IGNORECASE,
        )
        schema_sql = re.sub(r"\bJSONB\b", "JSON", schema_sql, flags=re.IGNORECASE)
        schema_sql = re.sub(r"(?m)^\s*ALTER TABLE .*?;\s*$", "", schema_sql)
        statements = [statement.strip() for statement in schema_sql.split(";") if statement.strip()]
        with engine.begin() as connection:
            for statement in statements:
                connection.exec_driver_sql(statement)
    else:
        with engine.begin() as connection:
            connection.exec_driver_sql(schema_sql)
=======
    with engine.begin() as connection:
        connection.exec_driver_sql(schema.read_text(encoding="utf-8"))
>>>>>>> 5eba4a13db616db22cdc27164eb83a9bbc9e969b
    return engine
