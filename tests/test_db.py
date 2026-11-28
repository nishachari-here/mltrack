from sqlalchemy import inspect, text

from modeltrace.db import init_db


def test_init_db_initializes_sqlite_schema_with_foreign_keys(tmp_path):
    database_path = tmp_path / "modeltrace.db"
    engine = init_db(f"sqlite:///{database_path}")
    try:
        inspector = inspect(engine)
        expected_tables = {
            "users",
            "projects",
            "datasets",
            "dataset_versions",
            "feature_sets",
            "environments",
            "pipelines",
            "pipeline_versions",
            "experiments",
            "training_runs",
            "hyperparameters",
            "metrics",
            "models",
            "model_versions",
            "deployments",
            "reproducibility_checks",
            "audit_logs",
        }
        assert expected_tables <= set(inspector.get_table_names())
        assert {column["name"] for column in inspector.get_columns("training_runs")} >= {
            "environment_id",
            "source_run_id",
        }
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO users (name, email) VALUES ('Demo', 'demo@example.test')"))
            assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
            assert connection.execute(text("SELECT user_id FROM users")).scalar_one() == 1
    finally:
        engine.dispose()
