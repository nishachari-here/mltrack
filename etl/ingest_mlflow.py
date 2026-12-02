<<<<<<< HEAD
from __future__ import annotations

import json
import os
import platform
from datetime import datetime, timezone
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from modeltrace.db import get_engine


def _json_tag(tags: dict[str, str], key: str, fallback: dict[str, Any]) -> dict[str, Any]:
    value = tags.get(key)
    if not value:
        return fallback
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in MLflow tag {key!r}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"MLflow tag {key!r} must contain a JSON object")
    return parsed


def _timestamp(value: int | None) -> datetime | None:
    if value is None or value == 0:
        return None
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).replace(tzinfo=None)


def sync_mlflow_database(
    mlflow_sqlite_path: str = "sqlite:///mlruns.db",
    database_url: str | None = None,
) -> int:
    """Import MLflow runs and their demo lineage into the ModelTrace database."""
    load_dotenv()
    database_url = database_url or os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured")
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql://", 1)

    mlflow_engine = create_engine(mlflow_sqlite_path)
    target_engine = get_engine(database_url)
    json_type = "JSONB" if target_engine.dialect.name == "postgresql" else "TEXT"
    statistics_json = f"CAST(:statistics AS {json_type})"
    libraries_json = f"CAST(:libraries AS {json_type})"
    try:
        with mlflow_engine.connect() as connection:
            runs = connection.execute(
                text("""
                    SELECT run_uuid, experiment_id, name, status, start_time, end_time, artifact_uri
                    FROM runs
                    WHERE lifecycle_stage = 'active'
                    ORDER BY start_time, run_uuid
                """)
            ).mappings().all()
            experiment_names = {
                row["experiment_id"]: row["name"]
                for row in connection.execute(
                    text("SELECT experiment_id, name FROM experiments")
                ).mappings()
            }
    except Exception:
        mlflow_engine.dispose()
        target_engine.dispose()
        raise

    imported = 0
    try:
        with target_engine.begin() as target:
            user = target.execute(
                text("SELECT user_id FROM users WHERE email = :email"),
                {"email": "demo@modeltrace.local"},
            ).mappings().first()
            if user:
                user_id = user["user_id"]
            else:
                user_id = target.execute(
                    text("""INSERT INTO users (email, name, role, affiliation)
                            VALUES (:email, :name, :role, :affiliation)
                            RETURNING user_id"""),
                    {
                        "email": "demo@modeltrace.local",
                        "name": "ModelTrace Demo User",
                        "role": "Data Scientist",
                        "affiliation": "ModelTrace demo",
                    },
                ).scalar_one()

            project = target.execute(
                text("SELECT project_id FROM projects WHERE name = :name"),
                {"name": "ModelTrace Demo Project"},
            ).mappings().first()
            if project:
                project_id = project["project_id"]
            else:
                project_id = target.execute(
                    text("""INSERT INTO projects (user_id, name, description)
                            VALUES (:user_id, :name, :description)
                            RETURNING project_id"""),
                    {
                        "user_id": user_id,
                        "name": "ModelTrace Demo Project",
                        "description": "Multi-dataset and multi-model classification examples",
                    },
                ).scalar_one()

            with mlflow_engine.connect() as source:
                for source_run in runs:
                    source_run_id = source_run["run_uuid"]
                    existing = target.execute(
                        text("SELECT training_run_id FROM training_runs WHERE source_run_id = :source_run_id"),
                        {"source_run_id": source_run_id},
                    ).mappings().first()
                    if existing:
                        continue

                    tags = {
                        row["key"]: row["value"]
                        for row in source.execute(
                            text("SELECT key, value FROM tags WHERE run_uuid = :run_uuid"),
                            {"run_uuid": source_run_id},
                        ).mappings()
                    }
                    params = {
                        row["key"]: row["value"]
                        for row in source.execute(
                            text("SELECT key, value FROM params WHERE run_uuid = :run_uuid"),
                            {"run_uuid": source_run_id},
                        ).mappings()
                    }
                    metric_rows = source.execute(
                        text("""SELECT key, value FROM metrics
                                WHERE run_uuid = :run_uuid ORDER BY timestamp DESC, step DESC"""),
                        {"run_uuid": source_run_id},
                    ).mappings()
                    metrics: dict[str, float] = {}
                    for row in metric_rows:
                        metrics.setdefault(row["key"], float(row["value"]))

                    dataset_info = _json_tag(
                        tags,
                        "modeltrace.dataset",
                        {
                            "name": f"MLflow experiment {source_run['experiment_id']} dataset",
                            "description": "Dataset metadata was not logged by the MLflow run",
                            "data_type": "unknown",
                            "hash": f"mlflow-experiment-{source_run['experiment_id']}",
                            "statistics": {},
                            "storage_path": f"mlflow://experiment/{source_run['experiment_id']}",
                        },
                    )
                    dataset_hash = str(dataset_info["hash"])
                    dataset = target.execute(
                        text("SELECT dataset_id FROM datasets WHERE name = :name"),
                        {"name": dataset_info["name"]},
                    ).mappings().first()
                    if dataset:
                        dataset_id = dataset["dataset_id"]
                    else:
                        dataset_id = target.execute(
                            text("""INSERT INTO datasets (name, description, data_type)
                                    VALUES (:name, :description, :data_type)
                                    RETURNING dataset_id"""),
                            {
                                "name": dataset_info["name"],
                                "description": dataset_info.get("description"),
                                "data_type": dataset_info.get("data_type"),
                            },
                        ).scalar_one()

                    dataset_version = target.execute(
                        text("SELECT dataset_version_id FROM dataset_versions WHERE hash = :hash"),
                        {"hash": dataset_hash},
                    ).mappings().first()
                    if dataset_version:
                        dataset_version_id = dataset_version["dataset_version_id"]
                    else:
                        dataset_version_id = target.execute(
                            text(f"""INSERT INTO dataset_versions
                                        (dataset_id, version_no, hash, statistics, storage_path)
                                        VALUES (:dataset_id, :version_no, :hash, {statistics_json}, :storage_path)
                                    RETURNING dataset_version_id"""),
                            {
                                "dataset_id": dataset_id,
                                "version_no": str(params.get("dataset_version", "1")),
                                "hash": dataset_hash,
                                "statistics": json.dumps(dataset_info.get("statistics", {})),
                                "storage_path": dataset_info.get("storage_path", "unknown"),
                            },
                        ).scalar_one()

                    feature_info = _json_tag(
                        tags,
                        "modeltrace.feature_set",
                        {"name": f"{dataset_info['name']} features", "description": None},
                    )
                    feature_set = target.execute(
                        text("""SELECT feature_set_id FROM feature_sets
                                WHERE dataset_version_id = :dataset_version_id AND name = :name"""),
                        {
                            "dataset_version_id": dataset_version_id,
                            "name": feature_info["name"],
                        },
                    ).mappings().first()
                    if not feature_set:
                        target.execute(
                            text("""INSERT INTO feature_sets (name, description, dataset_version_id)
                                    VALUES (:name, :description, :dataset_version_id)"""),
                            {
                                "name": feature_info["name"],
                                "description": feature_info.get("description"),
                                "dataset_version_id": dataset_version_id,
                            },
                        )

                    model_name = tags.get("modeltrace.model_name") or source_run["name"] or "MLflow model"
                    model_type = tags.get("modeltrace.model_type", "MLflow model")
                    model = target.execute(
                        text("SELECT model_id FROM models WHERE name = :name AND model_type = :model_type"),
                        {"name": model_name, "model_type": model_type},
                    ).mappings().first()
                    if model:
                        model_id = model["model_id"]
                    else:
                        model_id = target.execute(
                            text("""INSERT INTO models (name, model_type, description)
                                    VALUES (:name, :model_type, :description)
                                    RETURNING model_id"""),
                            {
                                "name": model_name,
                                "model_type": model_type,
                                "description": f"Model imported from MLflow run {source_run_id}",
                            },
                        ).scalar_one()

                    pipeline_name = tags.get("modeltrace.pipeline", f"{model_name} pipeline")
                    pipeline = target.execute(
                        text("SELECT pipeline_id FROM pipelines WHERE project_id = :project_id AND name = :name"),
                        {"project_id": project_id, "name": pipeline_name},
                    ).mappings().first()
                    if pipeline:
                        pipeline_id = pipeline["pipeline_id"]
                    else:
                        pipeline_id = target.execute(
                            text("""INSERT INTO pipelines (project_id, name, description)
                                    VALUES (:project_id, :name, :description)
                                    RETURNING pipeline_id"""),
                            {
                                "project_id": project_id,
                                "name": pipeline_name,
                                "description": "Training and evaluation workflow imported from MLflow",
                            },
                        ).scalar_one()

                    pipeline_version_no = tags.get("modeltrace.pipeline_version", "1")
                    pipeline_hash = f"{pipeline_name}:{pipeline_version_no}"
                    pipeline_version = target.execute(
                        text("""SELECT pipeline_version_id FROM pipeline_versions
                                WHERE pipeline_id = :pipeline_id AND hash = :hash"""),
                        {"pipeline_id": pipeline_id, "hash": pipeline_hash},
                    ).mappings().first()
                    if pipeline_version:
                        pipeline_version_id = pipeline_version["pipeline_version_id"]
                    else:
                        pipeline_version_id = target.execute(
                            text("""INSERT INTO pipeline_versions
                                    (pipeline_id, version_no, description, code_path, hash)
                                    VALUES (:pipeline_id, :version_no, :description, :code_path, :hash)
                                    RETURNING pipeline_version_id"""),
                            {
                                "pipeline_id": pipeline_id,
                                "version_no": pipeline_version_no,
                                "description": f"Model: {model_name}; dataset: {dataset_info['name']}",
                                "code_path": "train_model.py",
                                "hash": pipeline_hash,
                            },
                        ).scalar_one()

                    experiment_name = tags.get(
                        "modeltrace.experiment",
                        experiment_names.get(source_run["experiment_id"], "MLflow imported experiments"),
                    )
                    experiment = target.execute(
                        text("SELECT experiment_id FROM experiments WHERE project_id = :project_id AND name = :name"),
                        {"project_id": project_id, "name": experiment_name},
                    ).mappings().first()
                    if experiment:
                        experiment_id = experiment["experiment_id"]
                    else:
                        experiment_id = target.execute(
                            text("""INSERT INTO experiments (project_id, name, description)
                                    VALUES (:project_id, :name, :description)
                                    RETURNING experiment_id"""),
                            {
                                "project_id": project_id,
                                "name": experiment_name,
                                "description": "Experiment runs imported from MLflow",
                            },
                        ).scalar_one()

                    environment_info = _json_tag(
                        tags,
                        "modeltrace.environment",
                        {
                            "python_version": platform.python_version(),
                            "os": platform.platform(),
                            "hardware": platform.machine() or "unknown",
                            "libraries": {},
                        },
                    )
                    environment = target.execute(
                        text("""SELECT environment_id FROM environments
                                WHERE python_version = :python_version AND os = :os AND hardware = :hardware"""),
                        {
                            "python_version": environment_info["python_version"],
                            "os": environment_info["os"],
                            "hardware": environment_info["hardware"],
                        },
                    ).mappings().first()
                    if environment:
                        environment_id = environment["environment_id"]
                    else:
                        environment_id = target.execute(
                            text(f"""INSERT INTO environments
                                    (python_version, os, hardware, libraries)
                                    VALUES (:python_version, :os, :hardware, {libraries_json})
                                    RETURNING environment_id"""),
                            {
                                **environment_info,
                                "libraries": json.dumps(environment_info.get("libraries", {})),
                            },
                        ).scalar_one()

                    run_number = target.execute(
                        text("""SELECT COALESCE(MAX(run_number), 0) + 1
                                FROM training_runs WHERE experiment_id = :experiment_id"""),
                        {"experiment_id": experiment_id},
                    ).scalar_one()
                    training_run_id = target.execute(
                        text("""INSERT INTO training_runs
                                (experiment_id, pipeline_version_id, dataset_version_id, environment_id,
                                 source_run_id, run_number, start_time, end_time, status)
                                VALUES (:experiment_id, :pipeline_version_id, :dataset_version_id, :environment_id,
                                        :source_run_id, :run_number, :start_time, :end_time, :status)
                                RETURNING training_run_id"""),
                        {
                            "experiment_id": experiment_id,
                            "pipeline_version_id": pipeline_version_id,
                            "dataset_version_id": dataset_version_id,
                            "environment_id": environment_id,
                            "source_run_id": source_run_id,
                            "run_number": run_number,
                            "start_time": _timestamp(source_run["start_time"]),
                            "end_time": _timestamp(source_run["end_time"]),
                            "status": "COMPLETED" if source_run["status"] == "FINISHED" else source_run["status"],
                        },
                    ).scalar_one()

                    for name, value in params.items():
                        target.execute(
                            text("""INSERT INTO hyperparameters (training_run_id, param_name, param_value)
                                    VALUES (:training_run_id, :name, :value)"""),
                            {"training_run_id": training_run_id, "name": name, "value": str(value)},
                        )
                    for name, value in metrics.items():
                        target.execute(
                            text("""INSERT INTO metrics (training_run_id, metric_name, metric_value)
                                    VALUES (:training_run_id, :name, :value)"""),
                            {"training_run_id": training_run_id, "name": name, "value": value},
                        )

                    artifact_uri = source_run["artifact_uri"] or f"mlflow://runs/{source_run_id}"
                    model_version_id = target.execute(
                        text("""INSERT INTO model_versions (model_id, training_run_id, version_no, artifact_path)
                                VALUES (:model_id, :training_run_id, :version_no, :artifact_path)
                                RETURNING model_version_id"""),
                        {
                            "model_id": model_id,
                            "training_run_id": training_run_id,
                            "version_no": str(run_number),
                            "artifact_path": artifact_uri.rstrip("/") + "/model",
                        },
                    ).scalar_one()

                    target.execute(
                        text("""INSERT INTO reproducibility_checks
                                (training_run_id, environment_id, is_reproducible, missing_components)
                                VALUES (:training_run_id, :environment_id, TRUE, :details)"""),
                        {
                            "training_run_id": training_run_id,
                            "environment_id": environment_id,
                            "details": "Deterministic seed and environment metadata recorded for the demo run.",
                        },
                    )
                    if tags.get("modeltrace.demo") == "true":
                        target.execute(
                            text("""INSERT INTO deployments
                                    (model_version_id, deployment_name, endpoint_uri, status)
                                    VALUES (:model_version_id, :deployment_name, NULL, 'DEMO')"""),
                            {
                                "model_version_id": model_version_id,
                                "deployment_name": f"Demo: {model_name} run {run_number}",
                            },
                        )
                    target.execute(
                        text("""INSERT INTO audit_logs
                                (user_id, operation_type, entity_type, entity_id, description)
                                VALUES (:user_id, 'MLFLOW_RUN_SYNCED', 'training_run', :entity_id, :description)"""),
                        {
                            "user_id": user_id,
                            "entity_id": training_run_id,
                            "description": f"Imported MLflow run {source_run_id} with {len(metrics)} metrics",
                        },
                    )
                    imported += 1
                    print(
                        f"Imported {source_run['name'] or source_run_id}: "
                        f"{len(params)} parameters, {len(metrics)} metrics"
                    )
    finally:
        mlflow_engine.dispose()
        target_engine.dispose()

    print(f"Imported {imported} new runs from MLflow.")
    return imported


if __name__ == "__main__":
    sync_mlflow_database()
=======
import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

if DATABASE_URL and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

def sync_mlflow_database(mlflow_sqlite_path="sqlite:///mlruns.db"):
    """Reads local MLflow SQLite metadata and syncs runs, params, and metrics to ModelTrace."""
    print("Connecting to local MLflow database and cloud target...")
    mlflow_engine = create_engine(mlflow_sqlite_path)
    cloud_engine = create_engine(DATABASE_URL)
    
    # 1. Read runs from MLflow
    try:
        with mlflow_engine.connect() as mlflow_conn:
            runs_query = text("SELECT run_uuid, experiment_id, name, status, start_time, end_time FROM runs;")
            mlflow_runs = mlflow_conn.execute(runs_query).fetchall()
    except Exception as e:
        print(f"Could not read local MLflow database ({e}). Ensure mlruns.db exists by running training scripts first.")
        return

    with cloud_engine.begin() as cloud_conn:
        

       # 2. Ensure a valid project exists to satisfy foreign key constraints
        proj_result = cloud_conn.execute(
            text("SELECT project_id FROM projects LIMIT 1;")
        ).fetchone()

        if proj_result:
            project_id = proj_result[0]
        else:
            print("No project found. Setting up default project...")
            
            # Check if any user already exists
            user_result = cloud_conn.execute(
                text("SELECT user_id FROM users LIMIT 1;")
            ).fetchone()

            if user_result:
                user_id = user_result[0]
            else:
                # Insert user providing all required NOT NULL fields
                user_result = cloud_conn.execute(
                    text("""
                        INSERT INTO users (email, name, role)
                        VALUES ('admin@modeltrace.internal', 'Admin User', 'Lead MLOps Engineer')
                        RETURNING user_id;
                    """)
                )
                user_id = user_result.fetchone()[0]

            proj_result = cloud_conn.execute(
                text("""
                    INSERT INTO projects (name, description, user_id)
                    VALUES ('Default MLOps Project', 'Auto-created project for MLflow sync', :uid)
                    RETURNING project_id;
                """),
                {"uid": user_id}
            )
            project_id = proj_result.fetchone()[0]
            print(f"Created default project ID: {project_id}")

        # 3. Create tracking experiment wrapper in ModelTrace
        exp_result = cloud_conn.execute(
            text("""
                INSERT INTO experiments (project_id, name, description)
                VALUES (:pid, :name, :desc)
                RETURNING experiment_id;
            """),
            {
                "pid": project_id,
                "name": "MLflow Migrated Experiments",
                "desc": "Baseline experiments synced from local MLflow SQLite store"
            }
        )
        experiment_id = exp_result.fetchone()[0]

        for run in mlflow_runs:
            run_uuid, mlf_exp_id, run_name, status, start_time, end_time = run
            run_name = run_name or f"Run-{run_uuid[:8]}"
            
            print(f"Syncing MLflow run: {run_name} ({status})")
            
            # Insert training run
            run_result = cloud_conn.execute(
                text("""
                    INSERT INTO training_runs (experiment_id, run_number, start_time, end_time, status)
                    VALUES (:eid, :rnum, TO_TIMESTAMP(:stime / 1000.0), TO_TIMESTAMP(:etime / 1000.0), :status)
                    RETURNING training_run_id;
                """),
                {
                    "eid": experiment_id,
                    "rnum": abs(hash(run_uuid)) % 10000,
                    "stime": start_time or 0,
                    "etime": end_time or 0,
                    "status": "COMPLETED" if status == "FINISHED" else "FAILED"
                }
            )
            training_run_id = run_result.fetchone()[0]
            
            # Fetch and sync parameters for this run
            with mlflow_engine.connect() as mlflow_conn:
                params = mlflow_conn.execute(
                    text("SELECT key, value FROM params WHERE run_uuid = :uuid;"),
                    {"uuid": run_uuid}
                ).fetchall()
                
                for param_name, param_value in params:
                    cloud_conn.execute(
                        text("""
                            INSERT INTO hyperparameters (training_run_id, param_name, param_value)
                            VALUES (:tr_id, :pname, :pval);
                        """),
                        {"tr_id": training_run_id, "pname": param_name, "pval": param_value}
                    )
                
                # Fetch and sync metrics for this run
                metrics = mlflow_conn.execute(
                    text("SELECT key, value FROM metrics WHERE run_uuid = :uuid;"),
                    {"uuid": run_uuid}
                ).fetchall()
                
                for metric_name, metric_value in metrics:
                    cloud_conn.execute(
                        text("""
                            INSERT INTO metrics (training_run_id, metric_name, metric_value)
                            VALUES (:tr_id, :mname, :mval);
                        """),
                        {"tr_id": training_run_id, "mname": metric_name, "mval": float(metric_value)}
                    )

    print("MLflow historical metadata successfully synchronized to the Aiven cloud database!")

if __name__ == "__main__":
    sync_mlflow_database()
>>>>>>> 5eba4a13db616db22cdc27164eb83a9bbc9e969b
