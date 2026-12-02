import json

from sqlalchemy import create_engine, text

from etl.ingest_mlflow import sync_mlflow_database


def _sqlite_url(path):
    return f"sqlite:///{path.as_posix()}"


def test_sync_imports_complete_lineage_and_skips_duplicate_runs(tmp_path):
    source_url = _sqlite_url(tmp_path / "mlflow.db")
    target_url = _sqlite_url(tmp_path / "modeltrace.db")
    source = create_engine(source_url)
    target = create_engine(target_url)

    with source.begin() as connection:
        connection.execute(text("""CREATE TABLE experiments (
            experiment_id INTEGER PRIMARY KEY, name TEXT)"""))
        connection.execute(text("""CREATE TABLE runs (
            run_uuid TEXT PRIMARY KEY, experiment_id INTEGER, name TEXT, status TEXT,
            start_time INTEGER, end_time INTEGER, artifact_uri TEXT, lifecycle_stage TEXT)"""))
        connection.execute(text("""CREATE TABLE tags (
            run_uuid TEXT, key TEXT, value TEXT)"""))
        connection.execute(text("""CREATE TABLE params (
            run_uuid TEXT, key TEXT, value TEXT)"""))
        connection.execute(text("""CREATE TABLE metrics (
            run_uuid TEXT, key TEXT, value REAL, timestamp INTEGER, step INTEGER)"""))
        connection.execute(text("INSERT INTO experiments VALUES (1, 'Demo experiment')"))
        connection.execute(text("""INSERT INTO runs VALUES
            ('run-123', 1, 'Iris Random Forest', 'FINISHED', 1000, 2000,
             'file:///mlruns/1/run-123/artifacts', 'active')"""))
        connection.execute(
            text("INSERT INTO tags VALUES ('run-123', :key, :value)"),
            [
                {"key": "modeltrace.demo", "value": "true"},
                {"key": "modeltrace.dataset", "value": json.dumps({
                    "name": "Iris", "description": "Iris demo dataset",
                    "data_type": "tabular", "hash": "iris-hash",
                    "statistics": {"rows": 150}, "storage_path": "sklearn://iris",
                })},
                {"key": "modeltrace.model_name", "value": "Random Forest"},
                {"key": "modeltrace.model_type", "value": "RandomForestClassifier"},
                {"key": "modeltrace.experiment", "value": "Demo experiment"},
                {"key": "modeltrace.pipeline", "value": "Classification pipeline"},
                {"key": "modeltrace.pipeline_version", "value": "1.0"},
                {"key": "modeltrace.environment", "value": json.dumps({
                    "python_version": "3.12", "os": "test", "hardware": "cpu",
                    "libraries": {"scikit-learn": "1.9"},
                })},
                {"key": "modeltrace.feature_set", "value": json.dumps({
                    "name": "Iris features", "description": "Four measurements",
                })},
            ],
        )
        connection.execute(
            text("INSERT INTO params VALUES ('run-123', 'n_estimators', '10')")
        )
        connection.execute(
            text("INSERT INTO metrics VALUES ('run-123', 'accuracy', 0.95, 10, 0)")
        )
        connection.execute(
            text("INSERT INTO metrics VALUES ('run-123', 'accuracy', 0.96, 20, 1)")
        )

    target_tables = {
        "users": "user_id INTEGER PRIMARY KEY, email TEXT, name TEXT, role TEXT, affiliation TEXT",
        "projects": "project_id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT, description TEXT",
        "datasets": "dataset_id INTEGER PRIMARY KEY, name TEXT, description TEXT, data_type TEXT",
        "dataset_versions": "dataset_version_id INTEGER PRIMARY KEY, dataset_id INTEGER, version_no TEXT, hash TEXT, statistics TEXT, storage_path TEXT",
        "feature_sets": "feature_set_id INTEGER PRIMARY KEY, name TEXT, description TEXT, dataset_version_id INTEGER, version_no TEXT NOT NULL",
        "models": "model_id INTEGER PRIMARY KEY, name TEXT, model_type TEXT, description TEXT",
        "pipelines": "pipeline_id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT, description TEXT",
        "pipeline_versions": "pipeline_version_id INTEGER PRIMARY KEY, pipeline_id INTEGER, version_no TEXT, description TEXT, code_path TEXT, hash TEXT",
        "experiments": "experiment_id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT, description TEXT",
        "environments": "environment_id INTEGER PRIMARY KEY, python_version TEXT, os TEXT, hardware TEXT, libraries TEXT",
        "training_runs": "training_run_id INTEGER PRIMARY KEY, experiment_id INTEGER, pipeline_version_id INTEGER, dataset_version_id INTEGER, environment_id INTEGER, source_run_id TEXT UNIQUE, run_number INTEGER, start_time TEXT, end_time TEXT, status TEXT",
        "hyperparameters": "hyperparameter_id INTEGER PRIMARY KEY, training_run_id INTEGER, param_name TEXT, param_value TEXT",
        "metrics": "metric_id INTEGER PRIMARY KEY, training_run_id INTEGER, metric_name TEXT, metric_value REAL",
        "model_versions": "model_version_id INTEGER PRIMARY KEY, model_id INTEGER, training_run_id INTEGER, version_no TEXT, artifact_path TEXT",
        "reproducibility_checks": "check_id INTEGER PRIMARY KEY, training_run_id INTEGER, environment_id INTEGER, is_reproducible BOOLEAN, missing_components TEXT",
        "deployments": "deployment_id INTEGER PRIMARY KEY, model_version_id INTEGER, deployment_name TEXT, endpoint_uri TEXT, status TEXT",
        "audit_logs": "log_id INTEGER PRIMARY KEY, user_id INTEGER, operation_type TEXT, entity_type TEXT, entity_id INTEGER, description TEXT",
    }
    with target.begin() as connection:
        for table, columns in target_tables.items():
            connection.execute(text(f"CREATE TABLE {table} ({columns})"))

    source.dispose()
    target.dispose()
    assert sync_mlflow_database(source_url, target_url) == 1
    assert sync_mlflow_database(source_url, target_url) == 0

    target = create_engine(target_url)
    with target.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM datasets")).scalar_one() == 1
        assert connection.execute(text("SELECT COUNT(*) FROM feature_sets")).scalar_one() == 1
        assert connection.execute(text("SELECT version_no FROM feature_sets")).scalar_one() == "1"
        assert connection.execute(text("SELECT COUNT(*) FROM training_runs")).scalar_one() == 1
        assert connection.execute(text("SELECT COUNT(*) FROM deployments")).scalar_one() == 1
        assert connection.execute(text("SELECT COUNT(*) FROM reproducibility_checks")).scalar_one() == 1
        assert connection.execute(text("SELECT COUNT(*) FROM audit_logs")).scalar_one() == 1
        assert connection.execute(
            text("SELECT metric_value FROM metrics WHERE metric_name = 'accuracy'")
        ).scalar_one() == 0.96
    target.dispose()
