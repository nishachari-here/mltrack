from __future__ import annotations

import os
<<<<<<< HEAD
import re
=======
>>>>>>> 5eba4a13db616db22cdc27164eb83a9bbc9e969b
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    func,
)
from sqlalchemy.engine import Engine


metadata = MetaData()

users = Table(
    "users", metadata,
    Column("user_id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(255), nullable=False),
    Column("email", String(255), nullable=False, unique=True),
    Column("role", String(100)),
    Column("affiliation", String(255)),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
projects = Table(
    "projects", metadata,
    Column("project_id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", ForeignKey("users.user_id", ondelete="SET NULL")),
    Column("name", String(255), nullable=False),
    Column("description", Text),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
    Index("uq_modeltrace_projects_user_name", "user_id", "name", unique=True),
)
datasets = Table(
    "datasets", metadata,
    Column("dataset_id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(255), nullable=False),
    Column("description", Text),
    Column("data_type", String(100)),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
dataset_versions = Table(
    "dataset_versions", metadata,
    Column("dataset_version_id", Integer, primary_key=True, autoincrement=True),
    Column("dataset_id", ForeignKey("datasets.dataset_id", ondelete="CASCADE")),
    Column("version_no", String(50), nullable=False),
    Column("hash", String(255), nullable=False, unique=True),
    Column("statistics", JSON),
    Column("storage_path", Text, nullable=False),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
feature_sets = Table(
    "feature_sets", metadata,
    Column("feature_set_id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(255), nullable=False),
    Column("description", Text),
    Column("dataset_version_id", ForeignKey("dataset_versions.dataset_version_id", ondelete="SET NULL")),
    Column("version_no", String(50), nullable=False, default="1"),
    Column("feature_names", JSON),
    Column("content_hash", String(64)),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
    Index(
        "uq_modeltrace_feature_sets_dataset_name_version",
        "dataset_version_id", "name", "version_no", unique=True,
    ),
)
environments = Table(
    "environments", metadata,
    Column("environment_id", Integer, primary_key=True, autoincrement=True),
    Column("python_version", String(50)),
    Column("os", String(100)),
    Column("hardware", String(255)),
    Column("libraries", JSON),
    Column("manifest_hash", String(64), unique=True),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
pipelines = Table(
    "pipelines", metadata,
    Column("pipeline_id", Integer, primary_key=True, autoincrement=True),
    Column("project_id", ForeignKey("projects.project_id", ondelete="CASCADE")),
    Column("name", String(255), nullable=False),
    Column("description", Text),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
    Index("uq_modeltrace_pipelines_project_name", "project_id", "name", unique=True),
)
pipeline_versions = Table(
    "pipeline_versions", metadata,
    Column("pipeline_version_id", Integer, primary_key=True, autoincrement=True),
    Column("pipeline_id", ForeignKey("pipelines.pipeline_id", ondelete="CASCADE")),
    Column("version_no", String(50), nullable=False),
    Column("description", Text),
    Column("code_path", Text, nullable=False),
    Column("hash", String(255), nullable=False),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
    Index("uq_modeltrace_pipeline_versions_pipeline_hash", "pipeline_id", "hash", unique=True),
)
experiments = Table(
    "experiments", metadata,
    Column("experiment_id", Integer, primary_key=True, autoincrement=True),
    Column("project_id", ForeignKey("projects.project_id", ondelete="CASCADE")),
    Column("name", String(255), nullable=False),
    Column("description", Text),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
    Index("uq_modeltrace_experiments_project_name", "project_id", "name", unique=True),
)
training_runs = Table(
    "training_runs", metadata,
    Column("training_run_id", Integer, primary_key=True, autoincrement=True),
    Column("experiment_id", ForeignKey("experiments.experiment_id", ondelete="CASCADE")),
    Column("pipeline_version_id", ForeignKey("pipeline_versions.pipeline_version_id", ondelete="SET NULL")),
    Column("dataset_version_id", ForeignKey("dataset_versions.dataset_version_id", ondelete="SET NULL")),
    Column("environment_id", ForeignKey("environments.environment_id", ondelete="SET NULL")),
    Column("run_number", Integer, nullable=False),
    Column("start_time", DateTime),
    Column("end_time", DateTime),
    Column("status", String(50), default="PENDING"),
    Column("source_run_id", String(255), unique=True),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
hyperparameters = Table(
    "hyperparameters", metadata,
    Column("hyperparameter_id", Integer, primary_key=True, autoincrement=True),
    Column("training_run_id", ForeignKey("training_runs.training_run_id", ondelete="CASCADE")),
    Column("param_name", String(255), nullable=False),
    Column("param_value", Text, nullable=False),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
metrics = Table(
    "metrics", metadata,
    Column("metric_id", Integer, primary_key=True, autoincrement=True),
    Column("training_run_id", ForeignKey("training_runs.training_run_id", ondelete="CASCADE")),
    Column("metric_name", String(255), nullable=False),
    Column("metric_value", Float, nullable=False),
    Column("step", Integer),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
models = Table(
    "models", metadata,
    Column("model_id", Integer, primary_key=True, autoincrement=True),
    Column("name", String(255), nullable=False),
    Column("model_type", String(100)),
    Column("description", Text),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
    Index("uq_modeltrace_models_name", "name", unique=True),
)
model_versions = Table(
    "model_versions", metadata,
    Column("model_version_id", Integer, primary_key=True, autoincrement=True),
    Column("model_id", ForeignKey("models.model_id", ondelete="CASCADE")),
    Column("training_run_id", ForeignKey("training_runs.training_run_id", ondelete="SET NULL")),
    Column("version_no", String(50), nullable=False),
    Column("artifact_path", Text, nullable=False),
    Column("metrics_summary", JSON),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
    Index("uq_modeltrace_model_versions_model_version", "model_id", "version_no", unique=True),
)
deployments = Table(
    "deployments", metadata,
    Column("deployment_id", Integer, primary_key=True, autoincrement=True),
    Column("model_version_id", ForeignKey("model_versions.model_version_id", ondelete="CASCADE")),
    Column("deployment_name", String(255), nullable=False),
    Column("endpoint_uri", Text),
    Column("status", String(50), default="ACTIVE"),
    Column("deployed_at", DateTime, server_default=func.current_timestamp()),
)
reproducibility_checks = Table(
    "reproducibility_checks", metadata,
    Column("check_id", Integer, primary_key=True, autoincrement=True),
    Column("training_run_id", ForeignKey("training_runs.training_run_id", ondelete="CASCADE")),
    Column("environment_id", ForeignKey("environments.environment_id", ondelete="SET NULL")),
    Column("reference_training_run_id", ForeignKey("training_runs.training_run_id", ondelete="SET NULL")),
    Column("is_reproducible", Boolean, default=False),
    Column("missing_components", Text),
    Column("checked_at", DateTime, server_default=func.current_timestamp()),
)
audit_logs = Table(
    "audit_logs", metadata,
    Column("log_id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", ForeignKey("users.user_id", ondelete="SET NULL")),
    Column("operation_type", String(100), nullable=False),
    Column("entity_type", String(100), nullable=False),
    Column("entity_id", Integer, nullable=False),
    Column("description", Text),
    Column("timestamp", DateTime, server_default=func.current_timestamp()),
)


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if url.startswith("postgresql://") and "+psycopg" not in url:
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def get_database_url(database_url: str | None = None) -> str:
    load_dotenv()
    url = database_url or os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    return normalize_database_url(url)


def get_engine(database_url: str | None = None, **kwargs: object) -> Engine:
    return create_engine(get_database_url(database_url), **kwargs)
>>>>>>> 5eba4a13db616db22cdc27164eb83a9bbc9e969b


def init_db(database_url: str | None = None) -> Engine:
    engine = get_engine(database_url)
    if engine.dialect.name == "sqlite":
        metadata.create_all(engine)
        return engine

    schema_candidates = (
        Path(__file__).resolve().parents[2] / "database" / "schema.sql",
        Path(sys.prefix) / "share" / "modeltrace" / "database" / "schema.sql",
    )
    schema = next((candidate for candidate in schema_candidates if candidate.exists()), None)
    if schema is not None:
        with engine.begin() as connection:
            connection.exec_driver_sql(schema.read_text(encoding="utf-8"))
    metadata.create_all(engine)
    return engine
