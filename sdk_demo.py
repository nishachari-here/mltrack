"""Complete runnable example of the ModelTrace Python SDK."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

import modeltrace as mt


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Exercise the ModelTrace Python SDK")
    parser.add_argument(
        "--database",
        default=None,
        help="SQLite database URL; defaults to DATABASE_URL or an isolated temporary database",
    )
    parser.add_argument(
        "--mlflow-uri",
        default=None,
        help="Optional MLflow tracking URI to import, for example sqlite:///mlruns.db",
    )
    return parser


def resolve_database_url(argument: str | None) -> str:
    load_dotenv()
    if argument:
        return argument
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    return "sqlite:///modeltrace.db"


def main() -> None:
    args = build_argument_parser().parse_args()
    database_url = resolve_database_url(args.database)

    engine = mt.get_engine(database_url)
    mt.init_db(database_url)
    config = mt.ModelTraceConfig(database_url=database_url)
    print(f"Resolved config URL: {config.resolved_database_url()}")

    tracker = mt.init(
        project="sdk-complete-demo",
        user_email="sdk-demo@example.com",
        user_name="SDK Demo",
        engine=engine,
    )

    print(f"Database: {database_url}")
    print(f"Project ID: {tracker.project_id}")
    print(f"Environment ID: {tracker.environment_id}")

    frame = pd.DataFrame(
        {
            "temperature": [18.0, 20.5, 22.0, 19.5],
            "humidity": [55.0, 48.0, 44.0, 52.0],
            "label": [0, 1, 1, 0],
        }
    )
    dataframe_dataset_id = tracker.log_dataset(
        frame,
        name="sdk-temperature-data",
        version="1",
        description="Small DataFrame created by the SDK demo",
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        csv_path = Path(temp_dir) / "training.csv"
        frame.to_csv(csv_path, index=False)
        file_dataset_id = tracker.log_dataset(
            csv_path,
            name="sdk-training-csv",
            version="1",
            description="Training CSV file",
        )

        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"station": "A"},
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                }
            ],
        }
        geojson_path = Path(temp_dir) / "stations.geojson"
        geojson_path.write_text(json.dumps(geojson), encoding="utf-8")
        geojson_dataset_id = tracker.log_dataset(
            geojson,
            name="sdk-station-data",
            version="1",
            description="GeoJSON object",
        )

        uri_dataset_id = tracker.log_dataset(
            "https://example.com/datasets/training.csv",
            name="sdk-external-uri",
            version="1",
            description="Remote URI represented without downloading",
        )

    feature_set_id = tracker.log_features(
        dataframe_dataset_id,
        name="sdk-model-inputs",
        version="1",
        feature_names=["temperature", "humidity"],
        description="Numeric model inputs",
    )
    print(f"Dataset IDs: {dataframe_dataset_id}, {file_dataset_id}, "
          f"{geojson_dataset_id}, {uri_dataset_id}")
    print(f"Feature set ID: {feature_set_id}")

    try:
        from sklearn.linear_model import LogisticRegression

        estimator = LogisticRegression(max_iter=200)
        estimator.fit(frame[["temperature", "humidity"]], frame["label"])
    except ImportError:
        estimator = None

    with tracker.start_run(
        experiment="sdk-complete-experiment",
        dataset_version=dataframe_dataset_id,
        name="sdk-primary-run",
    ) as run:
        run.log_params({"learning_rate": 0.01, "epochs": 20, "seed": 42})
        run.log_metric("accuracy", 0.95, step=10)
        run.log_metric("loss", 0.12, step=10)

        epoch_logger = mt.EpochMetricLogger(run)
        epoch_logger.on_epoch_end(20, {"accuracy": 0.97, "loss": 0.09})

        pytorch_alias_logger = mt.PyTorchMetricLogger(run)
        pyg_alias_logger = mt.PyGMetricLogger(run)
        pytorch_alias_logger.on_epoch_end(21, {"accuracy": 0.98})
        pyg_alias_logger.on_epoch_end(22, {"accuracy": 0.99})

        if estimator is not None:
            sklearn_model_id = mt.log_sklearn_estimator(
                run,
                estimator,
                name="sdk-logistic-regression",
                version="1",
                metrics_summary={"accuracy": 0.98},
            )
        else:
            sklearn_model_id = run.log_model(
                {"weights": [0.25, 0.75]},
                name="sdk-dict-model",
                version="1",
                metrics_summary={"accuracy": 0.98},
            )

        pytorch_model_id = mt.log_pytorch_model(
            run,
            {"weights": [0.1, 0.2, 0.3]},
            name="sdk-pytorch-style-state",
            version="1",
            metrics_summary={"loss": 0.09},
        )

        primary_run_id = run.run_id
        print(f"Primary run ID: {primary_run_id}")
        print(f"Model IDs: {sklearn_model_id}, {pytorch_model_id}")

    try:
        with tracker.start_run(
            experiment="sdk-complete-experiment",
            dataset_version=dataframe_dataset_id,
            name="sdk-failed-run",
        ) as failed_run:
            failed_run.log_params({"intentional_failure": "demonstrated"})
            raise RuntimeError("Intentional SDK demo failure")
    except RuntimeError as exc:
        print(f"Failed-run behavior: {exc}")

    with tracker.start_run(
        experiment="sdk-complete-experiment",
        dataset_version=dataframe_dataset_id,
        name="sdk-reproducibility-run",
    ) as comparison_run:
        comparison_run.log_params({"learning_rate": 0.01, "epochs": 20, "seed": 42})
        comparison_run.log_metric("accuracy", 0.97, step=20)
        reproducible = comparison_run.verify_reproducibility(primary_run_id)
        print(f"Reproducibility result: {reproducible}")

    if args.mlflow_uri:
        imported_count = tracker.import_mlflow(tracking_uri=args.mlflow_uri)
        print(f"MLflow imported runs: {imported_count}")
        repeated_count = tracker.import_mlflow(tracking_uri=args.mlflow_uri)
        print(f"MLflow newly imported on repeated run: {repeated_count}")

    engine.dispose()
    print("SDK demo completed.")


if __name__ == "__main__":
    main()
