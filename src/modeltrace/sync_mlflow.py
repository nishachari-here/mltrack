from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import select, update

from .db import training_runs

if TYPE_CHECKING:
    from .tracker import ModelTraceClient


def import_mlflow(
    client: "ModelTraceClient",
    tracking_uri: str = "sqlite:///mlruns.db",
) -> int:
    """Import MLflow run parameters and latest metric values; return imported run count."""
    try:
        from mlflow.tracking import MlflowClient
    except ImportError as exc:
        raise RuntimeError(
            "MLflow integration requires the optional dependency; install modeltrace[mlflow]"
        ) from exc

    mlflow_client = MlflowClient(tracking_uri=tracking_uri)
    imported = 0
    for experiment in mlflow_client.search_experiments():
        runs = mlflow_client.search_runs(
            experiment_ids=[experiment.experiment_id],
            order_by=["attributes.start_time ASC"],
        )
        for source_run in runs:
            source_run_id = source_run.info.run_id
            with client.engine.connect() as connection:
                exists = connection.execute(
                    select(training_runs.c.training_run_id)
                    .where(training_runs.c.source_run_id == source_run_id)
                ).scalar_one_or_none()
            if exists is not None:
                continue

            run_name = source_run.data.tags.get("mlflow.runName") or source_run_id[:8]
            with client.start_run(
                experiment=f"MLflow/{experiment.name}",
                name=run_name,
            ) as run:
                run.log_params(source_run.data.params)
                for metric_name, metric_value in source_run.data.metrics.items():
                    run.log_metric(metric_name, metric_value)

            source_start = _timestamp(source_run.info.start_time)
            source_end = _timestamp(source_run.info.end_time)
            status = {
                "FINISHED": "COMPLETED",
                "FAILED": "FAILED",
            }.get(source_run.info.status, "RUNNING")
            with client.engine.begin() as connection:
                connection.execute(
                    update(training_runs)
                    .where(training_runs.c.training_run_id == run.run_id)
                    .values(
                        source_run_id=source_run_id,
                        start_time=source_start,
                        end_time=source_end,
                        status=status,
                    )
                )
            imported += 1
    return imported


def _timestamp(value: int | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).replace(tzinfo=None)
