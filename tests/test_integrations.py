from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

from sqlalchemy import create_engine, text

import modeltrace


class RecordingRun:
    def __init__(self) -> None:
        self.params: dict[str, object] = {}
        self.metrics: list[tuple[str, float, int | None]] = []
        self.models: list[tuple[object, str, str, object]] = []

    def log_params(self, values):
        self.params.update(values)

    def log_metric(self, name, value, step=None):
        self.metrics.append((name, value, step))

    def log_model(self, model, name, version, metrics_summary=None):
        self.models.append((model, name, version, metrics_summary))
        return len(self.models)


def test_framework_helpers_use_common_run_api():
    run = RecordingRun()

    class Estimator:
        def get_params(self, deep=True):
            assert deep is True
            return {"max_depth": 4}

    modeltrace.log_sklearn_estimator(
        run,
        Estimator(),
        name="tree",
        metrics_summary={"accuracy": 0.9},
    )
    logger = modeltrace.PyTorchMetricLogger(run)
    logger.on_epoch_end(3, {"loss": 0.2, "accuracy": 0.9})
    modeltrace.log_pytorch_model(run, {"weights": [1]}, "network")

    assert run.params == {"max_depth": 4}
    assert run.metrics == [("loss", 0.2, 3), ("accuracy", 0.9, 3)]
    assert run.models[0][1:] == ("tree", "1", {"accuracy": 0.9})
    assert run.models[1][1:3] == ("network", "1")


def test_mlflow_import_is_idempotent_without_mlflow_install(tmp_path, monkeypatch):
    source_run = SimpleNamespace(
        info=SimpleNamespace(
            run_id="mlflow-run-123",
            start_time=1_700_000_000_000,
            end_time=1_700_000_001_000,
            status="FINISHED",
        ),
        data=SimpleNamespace(
            tags={"mlflow.runName": "imported"},
            params={"alpha": "0.1"},
            metrics={"accuracy": 0.93},
        ),
    )

    class FakeMlflowClient:
        def __init__(self, tracking_uri):
            assert tracking_uri == "sqlite:///source.db"

        def search_experiments(self):
            return [SimpleNamespace(experiment_id="7", name="source-exp")]

        def search_runs(self, experiment_ids, order_by):
            assert experiment_ids == ["7"]
            assert order_by == ["attributes.start_time ASC"]
            return [source_run]

    mlflow_module = ModuleType("mlflow")
    tracking_module = ModuleType("mlflow.tracking")
    tracking_module.MlflowClient = FakeMlflowClient
    mlflow_module.tracking = tracking_module
    monkeypatch.setitem(sys.modules, "mlflow", mlflow_module)
    monkeypatch.setitem(sys.modules, "mlflow.tracking", tracking_module)

    engine = create_engine(f"sqlite:///{tmp_path / 'target.db'}")
    tracker = modeltrace.init(
        project="mlflow-test",
        user_email="mlflow@example.com",
        engine=engine,
    )

    assert tracker.import_mlflow("sqlite:///source.db") == 1
    assert tracker.import_mlflow("sqlite:///source.db") == 0
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT tr.status, tr.source_run_id, hp.param_value, m.metric_value
            FROM training_runs tr
            JOIN hyperparameters hp ON hp.training_run_id = tr.training_run_id
            JOIN metrics m ON m.training_run_id = tr.training_run_id
            WHERE tr.source_run_id = 'mlflow-run-123'
        """)).mappings().one()
        assert row["status"] == "COMPLETED"
        assert row["source_run_id"] == "mlflow-run-123"
        assert row["param_value"] == "0.1"
        assert row["metric_value"] == 0.93
    engine.dispose()
