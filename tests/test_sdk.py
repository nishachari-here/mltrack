from __future__ import annotations

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

import modeltrace


def test_sdk_creates_lineage_and_reuses_registrations(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database_url = f"sqlite:///{tmp_path / 'modeltrace.db'}"
    engine = create_engine(database_url)
    tracker = modeltrace.init(
        project="sdk-test",
        user_email="sdk@example.com",
        engine=engine,
    )
    second_tracker = modeltrace.init(
        project="sdk-test",
        user_email="sdk@example.com",
        engine=engine,
    )
    assert tracker.user_id == second_tracker.user_id
    assert tracker.project_id == second_tracker.project_id
    assert tracker.environment_id == second_tracker.environment_id

    frame = pd.DataFrame({"x": [1, 2], "y": [3, 4]})
    dataset_version_id = tracker.log_dataset(frame, name="tiny")
    assert tracker.log_dataset(frame.copy(), name="tiny") == dataset_version_id
    feature_set_id = tracker.log_features(
        dataset_version_id, "features", "1", ["x", "y"]
    )
    assert tracker.log_features(
        dataset_version_id, "features", "1", ["x", "y"]
    ) == feature_set_id
    with pytest.raises(ValueError, match="different features"):
        tracker.log_features(dataset_version_id, "features", "1", ["y", "x"])

    with tracker.start_run("baseline", dataset_version_id) as run:
        run.log_params({"learning_rate": 0.01, "seed": 42})
        run.log_params({"learning_rate": 0.01})
        run.log_metric("accuracy", 0.95, step=1)
        run.log_metric("accuracy", 0.95, step=1)
        model_version_id = run.log_model(
            {"weights": [0.1, 0.2]},
            name="tiny-model",
            version="1",
            metrics_summary={"accuracy": 0.95},
        )

    with tracker.start_run("baseline", dataset_version_id) as comparison:
        assert comparison.verify_reproducibility(run.run_id) is True

    with engine.connect() as connection:
        rows = connection.execute(text("""
            SELECT tr.status, COUNT(DISTINCT hp.hyperparameter_id) AS params,
                   COUNT(DISTINCT m.metric_id) AS metrics,
                   COUNT(DISTINCT rc.check_id) AS checks
            FROM training_runs tr
            LEFT JOIN hyperparameters hp ON hp.training_run_id = tr.training_run_id
            LEFT JOIN metrics m ON m.training_run_id = tr.training_run_id
            LEFT JOIN reproducibility_checks rc ON rc.training_run_id = tr.training_run_id
            WHERE tr.training_run_id = :run_id
            GROUP BY tr.status
        """), {"run_id": run.run_id}).mappings().one()
        assert rows["status"] == "COMPLETED"
        assert rows["params"] == 2
        assert rows["metrics"] == 1
        assert connection.execute(text(
            "SELECT COUNT(*) FROM model_versions WHERE model_version_id = :model_id"
        ), {"model_id": model_version_id}).scalar_one() == 1
        assert connection.execute(text(
            "SELECT COUNT(*) FROM audit_logs WHERE entity_type = 'training_run'"
        )).scalar_one() == 4
    engine.dispose()


def test_run_failure_is_recorded_and_invalid_dataset_is_rejected(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'failures.db'}")
    tracker = modeltrace.init(
        project="failure-test",
        user_email="failure@example.com",
        engine=engine,
    )

    with pytest.raises(ValueError, match="does not exist"):
        tracker.start_run("invalid", dataset_version=999)

    with pytest.raises(RuntimeError, match="training failed"):
        with tracker.start_run("failure") as run:
            raise RuntimeError("training failed")

    with engine.connect() as connection:
        status = connection.execute(text(
            "SELECT status FROM training_runs WHERE training_run_id = 1"
        )).scalar_one()
        assert status == "FAILED"
    engine.dispose()


def test_init_db_bootstraps_sqlite(tmp_path):
    engine = modeltrace.init_db(f"sqlite:///{tmp_path / 'bootstrap.db'}")
    with engine.connect() as connection:
        table_count = connection.execute(text(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'training_runs'"
        )).scalar_one()
    assert table_count == 1
    engine.dispose()
