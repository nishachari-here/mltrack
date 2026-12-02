from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from typing import Any

import mlflow
import mlflow.sklearn
import numpy as np
from sklearn.datasets import load_breast_cancer, load_iris, load_wine
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
    matthews_corrcoef,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC


DATASETS = (load_breast_cancer, load_iris, load_wine)


def classification_metrics(
    y_true: np.ndarray,
    predictions: np.ndarray,
    probabilities: np.ndarray,
    labels: list[int],
    elapsed_seconds: float,
    train_samples: int,
    feature_count: int,
) -> dict[str, float]:
    report = classification_report(
        y_true, predictions, labels=labels, output_dict=True, zero_division=0
    )
    matrix = confusion_matrix(y_true, predictions, labels=labels)
    metrics = {
        "accuracy": accuracy_score(y_true, predictions),
        "balanced_accuracy": balanced_accuracy_score(y_true, predictions),
        "precision_macro": precision_score(y_true, predictions, average="macro", zero_division=0),
        "recall_macro": recall_score(y_true, predictions, average="macro", zero_division=0),
        "f1_macro": f1_score(y_true, predictions, average="macro", zero_division=0),
        "f1_weighted": f1_score(y_true, predictions, average="weighted", zero_division=0),
        "matthews_corrcoef": matthews_corrcoef(y_true, predictions),
        "log_loss": log_loss(y_true, probabilities, labels=labels),
        "training_seconds": elapsed_seconds,
        "train_samples": float(train_samples),
        "feature_count": float(feature_count),
    }
    if len(labels) == 2:
        metrics["roc_auc_ovr_macro"] = roc_auc_score(y_true, probabilities[:, 1])
    else:
        metrics["roc_auc_ovr_macro"] = roc_auc_score(
            y_true, probabilities, labels=labels, multi_class="ovr", average="macro"
        )
    for label in labels:
        class_report = report[str(label)]
        for metric in ("precision", "recall", "f1-score"):
            metrics[f"class_{label}_{metric.replace('-', '_')}"] = class_report[metric]
    for actual_index, actual_label in enumerate(labels):
        for predicted_index, predicted_label in enumerate(labels):
            metrics[f"confusion_true_{actual_label}_pred_{predicted_label}"] = float(
                matrix[actual_index, predicted_index]
            )
    return {name: float(value) for name, value in metrics.items()}


def model_candidates(dataset_index: int) -> list[tuple[str, Any, dict[str, Any]]]:
    return [
        (
            "Logistic Regression",
            make_pipeline(
                StandardScaler(),
                LogisticRegression(
                    C=(0.5, 1.0, 1.5)[dataset_index],
                    max_iter=1000,
                    random_state=42,
                ),
            ),
            {"C": (0.5, 1.0, 1.5)[dataset_index], "max_iter": 1000},
        ),
        (
            "Random Forest",
            RandomForestClassifier(
                n_estimators=(120, 160, 200)[dataset_index],
                max_depth=(5, 8, None)[dataset_index],
                min_samples_split=(2, 4, 6)[dataset_index],
                random_state=42,
            ),
            {
                "n_estimators": (120, 160, 200)[dataset_index],
                "max_depth": (5, 8, None)[dataset_index],
                "min_samples_split": (2, 4, 6)[dataset_index],
                "random_state": 42,
            },
        ),
        (
            "Gradient Boosting",
            GradientBoostingClassifier(
                n_estimators=(80, 100, 120)[dataset_index],
                learning_rate=(0.05, 0.1, 0.08)[dataset_index],
                max_depth=(2, 3, 4)[dataset_index],
                random_state=42,
            ),
            {
                "n_estimators": (80, 100, 120)[dataset_index],
                "learning_rate": (0.05, 0.1, 0.08)[dataset_index],
                "max_depth": (2, 3, 4)[dataset_index],
                "random_state": 42,
            },
        ),
        (
            "Support Vector Classifier",
            make_pipeline(
                StandardScaler(),
                SVC(
                    C=(0.5, 1.0, 1.5)[dataset_index],
                    kernel="rbf",
                    probability=True,
                    random_state=42,
                ),
            ),
            {"C": (0.5, 1.0, 1.5)[dataset_index], "kernel": "rbf", "probability": True},
        ),
    ]


def train_and_log_models(tracking_uri: str = "sqlite:///mlruns.db") -> int:
    mlflow.set_tracking_uri(tracking_uri)
    experiment_name = "ModelTrace Multi-Dataset Demo"
    mlflow.set_experiment(experiment_name)
    total_runs = 0

    for dataset_index, load_dataset in enumerate(DATASETS):
        dataset = load_dataset()
        features = dataset.data
        labels = dataset.target
        class_labels = [int(value) for value in np.unique(labels)]
        x_train, x_test, y_train, y_test = train_test_split(
            features,
            labels,
            test_size=0.2,
            random_state=42,
            stratify=labels,
        )
        dataset_hash = hashlib.sha256(
            np.ascontiguousarray(features).tobytes() + np.ascontiguousarray(labels).tobytes()
        ).hexdigest()
        dataset_metadata = {
            "name": dataset.DESCR.splitlines()[0].strip() or load_dataset.__name__,
            "description": f"Built-in scikit-learn dataset: {load_dataset.__name__}",
            "data_type": "tabular classification",
            "hash": dataset_hash,
            "statistics": {
                "rows": int(features.shape[0]),
                "features": int(features.shape[1]),
                "classes": len(class_labels),
                "class_counts": {
                    str(label): int(np.count_nonzero(labels == label)) for label in class_labels
                },
            },
            "storage_path": f"sklearn://{load_dataset.__name__}",
        }

        for model_name, model, hyperparameters in model_candidates(dataset_index):
            run_name = f"{load_dataset.__name__} - {model_name}"
            with mlflow.start_run(run_name=run_name) as run:
                mlflow.set_tags(
                    {
                        "modeltrace.demo": "true",
                        "modeltrace.dataset": json.dumps(dataset_metadata),
                        "modeltrace.model_name": model_name,
                        "modeltrace.model_type": (
                            model.steps[-1][1].__class__.__name__
                            if hasattr(model, "steps")
                            else model.__class__.__name__
                        ),
                        "modeltrace.experiment": experiment_name,
                        "modeltrace.pipeline": "sklearn classification pipeline",
                        "modeltrace.pipeline_version": "1.0",
                        "modeltrace.environment": json.dumps(
                            {
                                "python_version": platform.python_version(),
                                "os": platform.platform(),
                                "hardware": platform.machine() or "unknown",
                                "libraries": {
                                    "scikit-learn": __import__("sklearn").__version__,
                                    "mlflow": mlflow.__version__,
                                    "numpy": np.__version__,
                                },
                            }
                        ),
                        "modeltrace.feature_set": json.dumps(
                            {
                                "name": f"{load_dataset.__name__} numeric features",
                                "description": ", ".join(
                                    str(name) for name in getattr(dataset, "feature_names", [])
                                ),
                            }
                        ),
                    }
                )
                mlflow.log_params(
                    {
                        **hyperparameters,
                        "dataset_name": load_dataset.__name__,
                        "dataset_version": "1",
                        "test_size": 0.2,
                        "random_state": 42,
                        "feature_count": features.shape[1],
                        "train_samples": len(x_train),
                        "test_samples": len(x_test),
                    }
                )
                started = time.perf_counter()
                model.fit(x_train, y_train)
                elapsed = time.perf_counter() - started
                predictions = model.predict(x_test)
                probabilities = model.predict_proba(x_test)
                metrics = classification_metrics(
                    y_test,
                    predictions,
                    probabilities,
                    class_labels,
                    elapsed,
                    len(x_train),
                    features.shape[1],
                )
                mlflow.log_metrics(metrics)
                mlflow.log_dict(
                    {
                        "class_labels": class_labels,
                        "matrix": confusion_matrix(
                            y_test, predictions, labels=class_labels
                        ).tolist(),
                    },
                    "evaluation/confusion_matrix.json",
                )
                mlflow.sklearn.log_model(
                    model,
                    artifact_path="model",
                    skops_trusted_types=["sklearn.tree._tree.Tree"],
                )
                total_runs += 1
                print(
                    f"{run_name}: run_id={run.info.run_id}, "
                    f"accuracy={metrics['accuracy']:.3f}, f1_macro={metrics['f1_macro']:.3f}"
                )

    print(f"Logged {total_runs} runs to {tracking_uri} in experiment '{experiment_name}'.")
    return total_runs


def main() -> None:
    parser = argparse.ArgumentParser(description="Train demo models and log them to MLflow.")
    parser.add_argument(
        "--tracking-uri",
        default="sqlite:///mlruns.db",
        help="MLflow tracking URI (default: sqlite:///mlruns.db)",
    )
    args = parser.parse_args()
    train_and_log_models(args.tracking_uri)
    print(
        "\nTo import these runs into the ModelTrace database configured by DATABASE_URL "
        "(the same target used by the Python SDK), run:"
    )
    print(f"  modeltrace sync-mlflow --uri {args.tracking_uri}")
    print("  modeltrace status")
    print("  modeltrace inspect-run <training_run_id>")


if __name__ == "__main__":
    main()
