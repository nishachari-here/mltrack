from __future__ import annotations

import hashlib
import json
import os
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Engine

from .db import (
    audit_logs,
    dataset_versions,
    datasets,
    environments,
    experiments,
    feature_sets,
    hyperparameters,
    metadata,
    metrics,
    model_versions,
    models,
    pipeline_versions,
    pipelines,
    projects,
    reproducibility_checks,
    training_runs,
    users,
)
from .env_capture import capture_environment
from .hashing import extract_statistics, hash_artifact


def _insert_or_get(connection: Any, table: Any, key_conditions: dict[str, Any],
                   values: dict[str, Any], id_column: str) -> int:
    existing_id = connection.execute(
        select(getattr(table.c, id_column)).where(
            *(getattr(table.c, key) == value for key, value in key_conditions.items())
        )
    ).scalar_one_or_none()
    if existing_id is not None:
        return int(existing_id)
    result = connection.execute(insert(table).values(**values))
    return _inserted_id(result, table.name)


def _inserted_id(result: Any, entity_name: str) -> int:
    primary_key = result.inserted_primary_key
    if primary_key is None or primary_key[0] is None:
        raise RuntimeError(f"Database did not return an ID for {entity_name}")
    return int(primary_key[0])


class ModelTraceClient:
    """Client for registering ML lineage and tracking training runs."""

    def __init__(
        self,
        engine: Engine,
        project: str,
        user_email: str,
        user_name: str | None = None,
    ) -> None:
        if not project.strip():
            raise ValueError("project must not be empty")
        if not user_email.strip():
            raise ValueError("user_email must not be empty")
        self.engine = engine
        self.project_name = project
        self.user_email = user_email
        self.user_name = user_name or user_email.split("@", 1)[0]
        self.environment = capture_environment()
        self.user_id: int
        self.project_id: int
        self.pipeline_id: int
        self.pipeline_version_id: int
        self.environment_id: int
        self._initialize_lineage()

    def _initialize_lineage(self) -> None:
        with self.engine.begin() as connection:
            self.user_id = _insert_or_get(
                connection, users, {"email": self.user_email},
                {"email": self.user_email, "name": self.user_name}, "user_id",
            )
            self.project_id = _insert_or_get(
                connection, projects,
                {"user_id": self.user_id, "name": self.project_name},
                {"user_id": self.user_id, "name": self.project_name},
                "project_id",
            )

            git_root = self.environment["git_root"] or str(Path.cwd().resolve())
            git_commit = self.environment["git_commit"]
            pipeline_name = Path(git_root).name or "modeltrace"
            self.pipeline_id = _insert_or_get(
                connection, pipelines,
                {"project_id": self.project_id, "name": pipeline_name},
                {"project_id": self.project_id, "name": pipeline_name},
                "pipeline_id",
            )
            pipeline_hash = git_commit or hashlib.sha256(git_root.encode("utf-8")).hexdigest()
            self.pipeline_version_id = _insert_or_get(
                connection, pipeline_versions,
                {"pipeline_id": self.pipeline_id, "hash": pipeline_hash},
                {
                    "pipeline_id": self.pipeline_id,
                    "version_no": git_commit[:12] if git_commit else "working-tree",
                    "description": "Automatically captured source revision",
                    "code_path": git_root,
                    "hash": pipeline_hash,
                },
                "pipeline_version_id",
            )
            self.environment_id = _insert_or_get(
                connection, environments,
                {"manifest_hash": self.environment["manifest_hash"]},
                {
                    "python_version": self.environment["python_version"],
                    "os": self.environment["os"],
                    "hardware": self.environment["hardware"],
                    "libraries": self.environment["libraries"],
                    "manifest_hash": self.environment["manifest_hash"],
                },
                "environment_id",
            )

    def log_dataset(
        self,
        data_or_path: Any,
        name: str,
        version: str = "1",
        description: str | None = None,
    ) -> int:
        if not name.strip():
            raise ValueError("dataset name must not be empty")
        digest = hash_artifact(data_or_path)
        statistics = extract_statistics(data_or_path)
        storage_path = _storage_path(data_or_path, digest)
        if isinstance(data_or_path, pd.DataFrame):
            data_type = "dataframe"
        elif isinstance(data_or_path, (str, os.PathLike)):
            data_type = Path(_path_string(data_or_path)).suffix.lstrip(".") or "uri"
        elif isinstance(data_or_path, dict):
            data_mapping: dict[str, Any] = {
                str(key): value for key, value in data_or_path.items()
            }
            data_type = "geojson" if data_mapping.get("type") == "FeatureCollection" else "json"
        else:
            data_type = type(data_or_path).__name__

        with self.engine.begin() as connection:
            # Dataset hashes are globally unique in the normalized schema.
            existing = connection.execute(
                select(dataset_versions.c.dataset_version_id)
                .where(dataset_versions.c.hash == digest)
            ).scalar_one_or_none()
            if existing is not None:
                return int(existing)
            dataset_id = _insert_or_get(
                connection, datasets, {"name": name},
                {"name": name, "description": description, "data_type": data_type},
                "dataset_id",
            )
            result = connection.execute(insert(dataset_versions).values(
                dataset_id=dataset_id,
                version_no=str(version),
                hash=digest,
                statistics=statistics,
                storage_path=storage_path,
            ))
            return _inserted_id(result, "dataset version")

    def log_features(
        self,
        dataset_version_id: int,
        name: str,
        version: str,
        feature_names: list[str],
        description: str | None = None,
    ) -> int:
        if not feature_names:
            raise ValueError("feature_names must contain at least one feature")
        normalized_names = [str(feature) for feature in feature_names]
        content_hash = hashlib.sha256(
            json.dumps(normalized_names, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        with self.engine.begin() as connection:
            exists = connection.execute(
                select(dataset_versions.c.dataset_version_id)
                .where(dataset_versions.c.dataset_version_id == dataset_version_id)
            ).scalar_one_or_none()
            if exists is None:
                raise ValueError(f"Dataset version {dataset_version_id} does not exist")
            existing = connection.execute(
                select(feature_sets.c.feature_set_id, feature_sets.c.content_hash).where(
                    feature_sets.c.dataset_version_id == dataset_version_id,
                    feature_sets.c.name == name,
                    feature_sets.c.version_no == str(version),
                )
            ).first()
            if existing is not None:
                if existing.content_hash != content_hash:
                    raise ValueError(
                        f"Feature set {name!r} version {version!r} already exists with different features"
                    )
                return int(existing.feature_set_id)
            return _insert_or_get(
                connection, feature_sets,
                {
                    "dataset_version_id": dataset_version_id,
                    "name": name,
                    "version_no": str(version),
                },
                {
                    "dataset_version_id": dataset_version_id,
                    "name": name,
                    "version_no": str(version),
                    "feature_names": normalized_names,
                    "content_hash": content_hash,
                    "description": description,
                },
                "feature_set_id",
            )

    def start_run(
        self,
        experiment: str = "Default",
        dataset_version: int | None = None,
        name: str | None = None,
    ) -> "TrainingRun":
        if not experiment.strip():
            raise ValueError("experiment must not be empty")
        with self.engine.begin() as connection:
            if dataset_version is not None:
                exists = connection.execute(
                    select(dataset_versions.c.dataset_version_id)
                    .where(dataset_versions.c.dataset_version_id == dataset_version)
                ).scalar_one_or_none()
                if exists is None:
                    raise ValueError(f"Dataset version {dataset_version} does not exist")
            experiment_id = _insert_or_get(
                connection, experiments,
                {"project_id": self.project_id, "name": experiment},
                {"project_id": self.project_id, "name": experiment},
                "experiment_id",
            )
            current_number = connection.execute(
                select(func.max(training_runs.c.run_number))
                .where(training_runs.c.experiment_id == experiment_id)
            ).scalar_one()
            run_number = int(current_number or 0) + 1
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            result = connection.execute(insert(training_runs).values(
                experiment_id=experiment_id,
                pipeline_version_id=self.pipeline_version_id,
                dataset_version_id=dataset_version,
                environment_id=self.environment_id,
                run_number=run_number,
                start_time=now,
                status="RUNNING",
            ))
            run_id = _inserted_id(result, "training run")
            connection.execute(insert(audit_logs).values(
                user_id=self.user_id,
                operation_type="RUN_STARTED",
                entity_type="training_run",
                entity_id=run_id,
                description=f"Started run {name or run_number} in experiment {experiment}",
            ))
        return TrainingRun(self, int(run_id), name=name)

    def import_mlflow(self, tracking_uri: str = "sqlite:///mlruns.db") -> int:
        from .sync_mlflow import import_mlflow

        return import_mlflow(self, tracking_uri=tracking_uri)


class TrainingRun:
    def __init__(self, client: ModelTraceClient, run_id: int, name: str | None = None) -> None:
        self.client = client
        self.run_id = run_id
        self.training_run_id = run_id
        self.name = name
        self._closed = False

    def __enter__(self) -> "TrainingRun":
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        self.finish(status="FAILED" if exc_type is not None else "COMPLETED")
        return False

    def finish(self, status: str = "COMPLETED") -> None:
        if self._closed:
            return
        with self.client.engine.begin() as connection:
            connection.execute(
                update(training_runs)
                .where(training_runs.c.training_run_id == self.run_id)
                .values(end_time=datetime.now(timezone.utc).replace(tzinfo=None), status=status)
            )
            connection.execute(insert(audit_logs).values(
                user_id=self.client.user_id,
                operation_type=f"RUN_{status}",
                entity_type="training_run",
                entity_id=self.run_id,
                description=f"Training run {status.lower()}",
            ))
        self._closed = True

    def log_params(self, params: dict[str, Any]) -> None:
        with self.client.engine.begin() as connection:
            for name, value in params.items():
                value_text = _serialize_value(value)
                existing_id = connection.execute(
                    select(hyperparameters.c.hyperparameter_id).where(
                        hyperparameters.c.training_run_id == self.run_id,
                        hyperparameters.c.param_name == str(name),
                    )
                ).scalar_one_or_none()
                if existing_id is None:
                    connection.execute(insert(hyperparameters).values(
                        training_run_id=self.run_id,
                        param_name=str(name),
                        param_value=value_text,
                    ))
                else:
                    connection.execute(
                        update(hyperparameters)
                        .where(hyperparameters.c.hyperparameter_id == existing_id)
                        .values(param_value=value_text)
                    )

    def log_metric(self, name: str, value: float, step: int | None = None) -> None:
        numeric_value = float(value)
        with self.client.engine.begin() as connection:
            conditions: list[Any] = [
                metrics.c.training_run_id == self.run_id,
                metrics.c.metric_name == name,
                metrics.c.step == step if step is not None else metrics.c.step.is_(None),
            ]
            metric_id = connection.execute(
                select(metrics.c.metric_id).where(*conditions)
            ).scalar_one_or_none()
            if metric_id is None:
                connection.execute(insert(metrics).values(
                    training_run_id=self.run_id,
                    metric_name=name,
                    metric_value=numeric_value,
                    step=step,
                ))
            else:
                connection.execute(
                    update(metrics)
                    .where(metrics.c.metric_id == metric_id)
                    .values(metric_value=numeric_value)
                )

    def log_model(
        self,
        model_obj_or_path: Any,
        name: str,
        version: str,
        metrics_summary: dict[str, Any] | None = None,
    ) -> int:
        artifact_path = _persist_model(model_obj_or_path, name)
        model_type = _model_type(model_obj_or_path)
        with self.client.engine.begin() as connection:
            model_id = _insert_or_get(
                connection, models, {"name": name},
                {"name": name, "model_type": model_type}, "model_id",
            )
            return _insert_or_get(
                connection, model_versions,
                {"model_id": model_id, "version_no": str(version)},
                {
                    "model_id": model_id,
                    "training_run_id": self.run_id,
                    "version_no": str(version),
                    "artifact_path": artifact_path,
                    "metrics_summary": metrics_summary,
                },
                "model_version_id",
            )

    def verify_reproducibility(self, reference_run_id: int) -> bool:
        with self.client.engine.begin() as connection:
            reference = connection.execute(
                select(
                    training_runs.c.pipeline_version_id,
                    training_runs.c.environment_id,
                    training_runs.c.dataset_version_id,
                ).where(training_runs.c.training_run_id == reference_run_id)
            ).first()
            current = connection.execute(
                select(
                    training_runs.c.pipeline_version_id,
                    training_runs.c.environment_id,
                    training_runs.c.dataset_version_id,
                ).where(training_runs.c.training_run_id == self.run_id)
            ).first()
            if reference is None:
                raise ValueError(f"Reference run {reference_run_id} does not exist")
            if current is None:
                raise ValueError(f"Training run {self.run_id} does not exist")

            labels = ("pipeline_version", "environment", "dataset_version")
            missing = [
                label for label, current_value, reference_value
                in zip(labels, current, reference)
                if current_value != reference_value
            ]
            reproducible = not missing
            result = connection.execute(insert(reproducibility_checks).values(
                training_run_id=self.run_id,
                environment_id=self.client.environment_id,
                reference_training_run_id=reference_run_id,
                is_reproducible=reproducible,
                missing_components=", ".join(missing) or None,
            ))
            check_id = _inserted_id(result, "reproducibility check")
            connection.execute(insert(audit_logs).values(
                user_id=self.client.user_id,
                operation_type="REPRODUCIBILITY_CHECK_RECORDED",
                entity_type="reproducibility_check",
                entity_id=check_id,
                description=f"Compared run {self.run_id} with reference run {reference_run_id}",
            ))
            return reproducible


def init(
    project: str,
    user_email: str,
    database_url: str | None = None,
    engine: Engine | None = None,
    user_name: str | None = None,
) -> ModelTraceClient:
    """Initialize the database if needed and return a ready-to-use tracking client."""
    if engine is None:
        from .db import init_db

        active_engine = init_db(database_url)
    else:
        active_engine = engine
        metadata.create_all(active_engine)
    return ModelTraceClient(active_engine, project, user_email, user_name=user_name)


def _storage_path(data: Any, digest: str) -> str:
    if isinstance(data, os.PathLike):
        return _path_string(data)
    if isinstance(data, str):
        return data
    return f"data://sha256/{digest}"


def _serialize_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)


def _model_type(model: Any) -> str:
    if isinstance(model, (str, os.PathLike)):
        return Path(_path_string(model)).suffix.lstrip(".") or "artifact"
    cls: type[Any] = type(model)
    return f"{cls.__module__}.{cls.__qualname__}"


def _persist_model(model: Any, name: str) -> str:
    if isinstance(model, os.PathLike):
        path = Path(_path_string(model)).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Model artifact does not exist: {path}")
        return str(path)
    if isinstance(model, str):
        path = Path(model).expanduser()
        if path.is_file():
            return str(path.resolve())
        raise FileNotFoundError(f"Model artifact does not exist: {path}")

    payload = pickle.dumps(model, protocol=pickle.HIGHEST_PROTOCOL)
    digest = hashlib.sha256(payload).hexdigest()
    artifact_dir = Path(".modeltrace") / "artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(char if char.isalnum() or char in "-_." else "_" for char in name)
    path = artifact_dir / f"{safe_name}-{digest[:16]}.pkl"
    if not path.exists():
        path.write_bytes(payload)
    return str(path.resolve())


def _path_string(value: Any) -> str:
    path: str | bytes = os.fspath(value)
    return os.fsdecode(path)
