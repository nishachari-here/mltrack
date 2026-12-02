# mltrack

ModelTrace is an ML experiment-tracking project. It includes a local SQLite database by default, a Python package, a REST API for querying lineage and tracking deployments, and a command-line interface.

## Requirements

- Python 3.10 or newer

## Set up the Python environment

Run these commands from the repository root in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[api,mlflow,openml,test,training]"
```

`requirements.txt` contains the pinned environment used by the existing ETL and training scripts. Install it when setting up that full environment:

```powershell
pip install -r requirements.txt
```

## Configure the database

The default setup uses a local SQLite file named `modeltrace.db` in the repository root. Set the following in `.env`:

```dotenv
DATABASE_URL=sqlite:///modeltrace.db
```

No database server or credentials are required. The file is created automatically when the schema is initialized. To use a PostgreSQL database instead, set `DATABASE_URL` to its connection URL:

```dotenv
DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<database>?sslmode=require
```

Keep database credentials private if you switch to PostgreSQL.

## Initialize the database

With the virtual environment active and `DATABASE_URL` configured, initialize the schema using either the Python package or CLI:

```powershell
python -c "import modeltrace; modeltrace.init_db()"
modeltrace init
```

The existing initializer script is also available:

```powershell
python .\database\init_db.py
```

For PostgreSQL, the initializer applies `database/schema.sql`, which uses repeatable table creation and adds run-environment and feature-set dataset-version relationships used by lineage queries. For SQLite, it creates tables from SQLAlchemy metadata and enables foreign-key enforcement.

`modeltrace init` does not alter existing SQLite tables. If an older SQLite database is missing newer columns or relationships, back it up and use a fresh database file or apply an explicit migration before running the demo.

## Python SDK

Install the package from the repository root, then import the package in Python:

```powershell
pip install -e .
```

```python
import modeltrace as mt
```

`mt.init()` initializes the database if needed and creates or reuses the user,
project, source-revision, and Python environment records. It returns a tracking
client:

```python
tracker = mt.init(
    project="forecasting",
    user_email="you@example.com",
    user_name="Your Name",
)
```

By default, `mt.init()` uses `DATABASE_URL`. To use the local SQLite database
from code explicitly:

```python
tracker = mt.init(
    project="forecasting",
    user_email="you@example.com",
    database_url="sqlite:///modeltrace.db",
)
```

You can also pass an existing SQLAlchemy engine:

```python
from sqlalchemy import create_engine

engine = create_engine("sqlite:///modeltrace.db")
tracker = mt.init(
    project="forecasting",
    user_email="you@example.com",
    engine=engine,
)
```

### Register data and features

Register a file, DataFrame, JSON/GeoJSON object, or other supported value:

```python
import pandas as pd

frame = pd.read_csv("data/train.csv")

dataset_version_id = tracker.log_dataset(
    frame,
    name="training-data",
    version="1",
    description="Training observations",
)

feature_set_id = tracker.log_features(
    dataset_version_id,
    name="model-inputs",
    version="1",
    feature_names=["temperature", "humidity"],
)
```

Files and DataFrames are hashed from their contents. Remote URI strings are
hashed as URI strings; the SDK does not download remote data. Re-registering the
same dataset or feature set reuses the existing record. The SDK can also
register GeoJSON and JSON objects and extract basic statistics.

### Create a training run

Use `start_run()` as a context manager to record a completed or failed run:

```python
with tracker.start_run(
    experiment="baseline",
    dataset_version=dataset_version_id,
    name="temperature-baseline",
) as run:
    run.log_params({
        "learning_rate": 0.01,
        "epochs": 20,
    })
    run.log_metric("accuracy", 0.95, step=20)

    model_version_id = run.log_model(
        model,  # A fitted model, state dict, or existing model file
        name="forecast-model",
        version="1",
        metrics_summary={"accuracy": 0.95},
    )
```

`log_params()` stores hyperparameters. `log_metric()` stores a metric and an
optional integer training step. `log_model()` persists a Python object under
`.modeltrace/artifacts/` as a pickle, or registers an existing model file without
copying it. Only load trusted pickle artifacts.

If an exception leaves the context, the run is marked `FAILED`; otherwise it is
marked `COMPLETED`.

### Framework integration helpers

The integration helpers are optional and can be imported without installing
PyTorch or Scikit-Learn:

```python
from modeltrace import (
    EpochMetricLogger,
    PyGMetricLogger,
    PyTorchMetricLogger,
    log_pytorch_model,
    log_sklearn_estimator,
)
```

Use the Scikit-Learn helper with a fitted estimator:

```python
model_version_id = log_sklearn_estimator(
    run,
    fitted_estimator,
    name="classifier",
    version="1",
    metrics_summary={"accuracy": 0.95},
)
```

The helper logs `get_params(deep=True)` as run parameters and persists the fitted
estimator.

Use the metric logger from a PyTorch or PyG epoch loop:

```python
metrics = EpochMetricLogger(run)
metrics.on_epoch_end(1, {"loss": 0.12, "accuracy": 0.95})
```

`PyTorchMetricLogger` and `PyGMetricLogger` are aliases for
`EpochMetricLogger`. Log a model or state dictionary with:

```python
model_version_id = log_pytorch_model(
    run,
    trained_model.state_dict(),
    name="network",
    version="1",
)
```

Metric values passed to `on_epoch_end()` must be scalar-convertible.

### Import existing MLflow runs

After installing the `mlflow` extra:

```powershell
pip install -e ".[mlflow]"
```

Import runs from an MLflow tracking store through the tracker:

```python
imported_count = tracker.import_mlflow(tracking_uri="sqlite:///mlruns.db")
print(imported_count)
```

You can also use the CLI:

```powershell
modeltrace sync-mlflow --uri sqlite:///mlruns.db
```

Repeated imports skip MLflow run IDs that are already recorded.

Run the repository's complete SDK walkthrough with:

```powershell
python .\sdk_demo.py
python .\sdk_demo.py --database sqlite:///my-sdk.db
python .\sdk_demo.py --mlflow-uri sqlite:///mlruns.db
```

By default, `sdk_demo.py` loads `.env` and uses `DATABASE_URL`. The normal
project setup sets `DATABASE_URL=sqlite:///modeltrace.db`, so SDK records appear
in the UI after the demo runs. Start or restart `modeltrace serve` if it was
started before changing the database configuration.

## Run the API and web UI

With the `api` extra installed, `DATABASE_URL` configured, and the database initialized:

```powershell
modeltrace serve
```

The server listens on `http://127.0.0.1:8000` by default. Interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Use `modeltrace serve --host 0.0.0.0 --port 8000` to configure the bind address and port.

The web workspace is available at [http://127.0.0.1:8000/ui/](http://127.0.0.1:8000/ui/). The root URL redirects to the UI. It includes a dashboard, a clickable relationship web for database tables and foreign keys, searchable and paginated table views, and create/edit forms backed by the `/admin/tables` API. Table views support column sorting and compound AND/OR filters with text matching, comparisons, ranges, lists, and null/blank checks.

Table browsing and editing require no separate login when connecting directly from localhost. Admin table endpoints reject non-local clients; don't expose them through a public reverse proxy without adding suitable authentication at that proxy. Run the server on localhost for personal use:

```powershell
modeltrace serve --host 127.0.0.1
```

The table API supports create and edit only; generated primary keys are read-only and deletes are not provided. Keep the API on localhost unless remote access is protected by an authentication layer.

REST read endpoints:

- `GET /health`
- `GET /projects` and `GET /projects/{project_id}/experiments`
- `GET /datasets` and `GET /datasets/{dataset_id}/versions`
- `GET /runs` (optional `experiment_id`, `status`, and `dataset_version_id` filters) and `GET /runs/{run_id}`
- `GET /models` and `GET /models/{model_id}/versions`
- `GET /lineage/run/{run_id}` and `GET /lineage/model/{model_version_id}`

Lifecycle endpoints: `POST /datasets/register`, `POST /runs`, `POST /deployments`, `PATCH /deployments/{deployment_id}/status`, and `POST /reproducibility-checks`. Deployment and reproducibility writes create audit-log entries.

For an end-to-end walkthrough of the SDK, 12-run training demo, MLflow import, CLI, REST API, and UI, see [DEMO_STEPS.txt](DEMO_STEPS.txt).

## CLI

- `modeltrace init` initializes the schema.
- `modeltrace status` checks database connectivity and prints table row counts.
- `modeltrace serve` starts the API.
- `modeltrace sync-mlflow --uri sqlite:///mlruns.db` runs the existing MLflow ETL importer.
- `modeltrace inspect-run <run_id>` prints the run's lineage.

## Validate the project

Run the test suite from the repository root:

```powershell
python -m pytest -q
```

The tests cover SQLite schema and foreign-key behavior, the SDK and integrations, MLflow synchronization, demo metrics, REST endpoints, and local-only table editing.

## Run the multi-model demo

After installing the `mlflow` extra, initialize the local database and run the demo:

```powershell
$env:DATABASE_URL = "sqlite:///modeltrace-demo.db"
modeltrace init
$env:MLFLOW_TRACKING_URI = "sqlite:///modeltrace-demo-mlruns.db"
python .\train_model.py --tracking-uri $env:MLFLOW_TRACKING_URI
modeltrace sync-mlflow --uri $env:MLFLOW_TRACKING_URI
modeltrace status
```

The SDK and CLI both use the ModelTrace database selected by `DATABASE_URL`.
`train_model.py` writes its source run metadata to a separate MLflow tracking
database; `modeltrace sync-mlflow` imports those runs into the shared
ModelTrace database. The trainer prints these CLI commands after it finishes.
Run `sdk_demo.py` with the same `DATABASE_URL` to add direct SDK examples to
that database as well.

The trainer logs 12 runs: logistic regression, random forest, gradient boosting, and support vector classifiers on the breast-cancer, iris, and wine datasets. Each run has dataset/version and environment metadata, varying hyperparameters, model artifacts, confusion matrices, and evaluation metrics including accuracy, balanced accuracy, precision, recall, F1, ROC AUC, log loss, and per-class scores.

Syncing imports linked users, projects, datasets and versions, feature sets, pipelines and versions, experiments, environments, runs, hyperparameters, metrics, models and versions, demo deployment records, reproducibility checks, and audit entries. Demo deployment records have `DEMO` status and no live endpoint. Re-running sync skips MLflow run IDs already imported.

Use `GET /runs` or `modeltrace status` to see imported records, then inspect a particular lineage tree with `modeltrace inspect-run <training_run_id>`.

## Inspect table row counts

For the local SQLite database, inspect exact row counts with the CLI:

```powershell
modeltrace status
```

For PostgreSQL, estimated row counts can be listed with [etl/SELECT.pgsql](etl/SELECT.pgsql):

```sql
SELECT
    schemaname,
    relname AS table_name,
    n_live_tup AS row_count
FROM
    pg_stat_user_tables
ORDER BY
    n_live_tup DESC;
```

The values in `n_live_tup` are estimates maintained by PostgreSQL statistics and may not match exact `COUNT(*)` results until the statistics are refreshed.

## ETL scripts

- `etl/ingest_openml.py` — Imports public datasets from OpenML.
- `etl/ingest_mlflow.py` — Imports runs, parameters, metrics, and related lineage from a local MLflow SQLite database into the database selected by `DATABASE_URL`.
- `etl/ingest_lineage.py` — Adds sample pipeline, environment, model, deployment, reproducibility, and audit lineage records.

`DATABASE_URL` points the scripts to the configured database. The OpenML and sample-lineage ETL scripts may insert duplicate records if rerun. OpenML ingestion requires network access; it is separate from the local multi-model demo.

The multi-model demo can be run again; already-synced MLflow run IDs are skipped. The other ETL scripts may insert duplicates if rerun. Create the local MLflow tracking database and run the demo with:

```powershell
& .\.venv\Scripts\python.exe .\train_model.py
modeltrace sync-mlflow --uri sqlite:///mlruns.db
```

Run the OpenML or sample-lineage scripts only when intentionally adding those records.

## Project files

- `database/schema.sql` — PostgreSQL tables for users, projects, datasets, pipelines, experiments, training runs, models, deployments, and audit logs.
- `database/init_db.py` — Loads `DATABASE_URL` from `.env` and applies the schema.
- `src/modeltrace/api/` — FastAPI routes, Pydantic schemas, and relational queries.
- `src/modeltrace/cli.py` — `modeltrace` command-line entry point.
- `pyproject.toml` — Installable package metadata, dependencies, and console script.
- `etl/SELECT.pgsql` — Lists user tables ordered by estimated live-row count.
- `train_model.py` — Training entry point.
- `requirements.txt` — Python dependencies.
