from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv
from sqlalchemy.engine import Engine, URL

from .db import get_engine, normalize_database_url


@dataclass(frozen=True)
class ModelTraceConfig:
    database_url: str | None = None
    username: str | None = None
    password: str | None = None
    host: str | None = None
    port: int | None = None
    database: str | None = None
    drivername: str = "postgresql+psycopg"

    def resolved_database_url(self) -> str:
        load_dotenv()
        url = self.database_url or os.getenv("DATABASE_URL")
        if url:
            return normalize_database_url(url)
        if not self.host or not self.database:
            raise RuntimeError(
                "Configure DATABASE_URL or provide at least host and database connection arguments"
            )
        return URL.create(
            drivername=self.drivername,
            username=self.username,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.database,
        ).render_as_string(hide_password=False)

    def create_engine(self, **engine_options: object) -> Engine:
        return get_engine(self.resolved_database_url(), **engine_options)
