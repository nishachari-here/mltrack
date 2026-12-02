from __future__ import annotations

from typing import Any, Mapping, cast

from .tracker import TrainingRun


def log_sklearn_estimator(
    run: TrainingRun,
    estimator: Any,
    name: str,
    version: str = "1",
    metrics_summary: Mapping[str, Any] | None = None,
) -> int:
    """Log a fitted Scikit-Learn-compatible estimator and its parameters."""
    get_params = getattr(estimator, "get_params", None)
    if not callable(get_params):
        raise TypeError("estimator must provide a callable get_params method")
    params = get_params(deep=True)
    if not isinstance(params, dict):
        raise TypeError("estimator.get_params(deep=True) must return a dictionary")
    normalized_params: dict[str, Any] = {
        str(key): value for key, value in cast(dict[Any, Any], params).items()
    }
    run.log_params(normalized_params)
    return run.log_model(
        estimator,
        name=name,
        version=version,
        metrics_summary=dict(metrics_summary) if metrics_summary is not None else None,
    )


class EpochMetricLogger:
    """Small callback-compatible helper for PyTorch/PyG training loops."""

    def __init__(self, run: TrainingRun) -> None:
        self.run = run

    def on_epoch_end(self, epoch: int, metrics: Mapping[str, Any]) -> None:
        for name, value in metrics.items():
            scalar = value.item() if callable(getattr(value, "item", None)) else value
            self.run.log_metric(str(name), float(scalar), step=int(epoch))


PyTorchMetricLogger = EpochMetricLogger
PyGMetricLogger = EpochMetricLogger


def log_pytorch_model(
    run: TrainingRun,
    model: Any,
    name: str,
    version: str = "1",
    metrics_summary: Mapping[str, Any] | None = None,
) -> int:
    """Log a PyTorch or PyG model object through the run's artifact logger."""
    return run.log_model(
        model,
        name=name,
        version=version,
        metrics_summary=dict(metrics_summary) if metrics_summary is not None else None,
    )
