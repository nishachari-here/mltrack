# mltrack

ModelTrace is an ML experiment-tracking project. It includes a PostgreSQL schema, a Python package, a REST API for querying lineage and tracking deployments, and a command-line interface.

## Requirements

- Python 3.10 or newer
- PostgreSQL (local or hosted)

## Set up the Python environment

On macOS or Linux, run these commands from the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[api]"
```

For the API, Parquet, MLflow/OpenML integrations, Scikit-Learn training helper,
and test tools, install the package extras:

```bash
python -m pip install -e ".[api,parquet,mlflow,openml,training,test]"
```

On Windows, activate the virtual environment with
`.venv\Scripts\Activate.ps1` in PowerShell, then use the same `python -m pip`
commands. The checked-in `requirements.txt` is a pinned snapshot of the
existing Windows ETL/training environment; it includes Windows-only packages
such as `pywin32` and is not the install file for macOS/Linux. Use the
platform-independent package extras above instead.

Do not install `requirements.txt` on macOS/Linux. For the prototype SDK/API, the
`api` and `test` extras are sufficient; add other extras only for features you
use.

## Configure PostgreSQL

Create a PostgreSQL database and user, or obtain the connection details for a hosted PostgreSQL instance. For a local installation with `psql` available, you can create a database with:

```powershell
psql -U postgres -c "CREATE DATABASE mltrack;"
```

On macOS/Linux, run the `psql` command in a regular terminal instead. The
initializer reads `DATABASE_URL` from a `.env` file in the repository root. The
`.env` file is ignored by Git; keep your credentials there and never commit
it. Replace the example values with your actual connection details; do not
type angle-bracket placeholders literally:

```dotenv
DATABASE_URL=postgresql+psycopg://USERNAME:PASSWORD@HOST:PORT/DATABASE?sslmode=require
```

Alternatively, export the variable in zsh for the current terminal session,
putting quotes around it. Substitute your actual values before running this:

```bash
export DATABASE_URL='postgresql+psycopg://USERNAME:PASSWORD@HOST:PORT/DATABASE?sslmode=require'
```

Typing `DATABASE_URL=sqlite:///modeltrace.db` by itself creates a shell variable
but does not export it to child processes such as `modeltrace`; use `export` to
make it available in the current terminal, or put it in `.env`. For a local
SQLite prototype, use:

```bash
export DATABASE_URL='sqlite:///modeltrace.db'
modeltrace init
modeltrace serve
```

Then open `http://127.0.0.1:8000/docs`. If the username or password contains
URL-reserved characters (such as `@`, `:`, `/`, or `#`), percent-encode those
characters in the connection URL.

## Initialize the database

With the virtual environment active and `DATABASE_URL` configured, initialize the schema using either the Python package or CLI:

```bash
python -c "import modeltrace; modeltrace.init_db()"
modeltrace init
```

The existing initializer script is also available:

```bash
python database/init_db.py
```

`modeltrace.init_db()` creates the normalized schema on PostgreSQL or SQLite. PostgreSQL uses `database/schema.sql` for repeatable DDL and migrations; SQLite is supported for local development and tests.

If you initialized the database before those relationships were added, run `modeltrace init` again before inspecting runs so the schema migrations are applied.

## Run the API

With `DATABASE_URL` configured and the database initialized:

```bash
modeltrace serve
```

The server listens on `http://127.0.0.1:8000` by default. Interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Use `modeltrace serve --host 0.0.0.0 --port 8000` to configure the bind address and port.

Read endpoints:

- `GET /health`
- `GET /projects` and `GET /projects/{project_id}/experiments`
- `GET /datasets` and `GET /datasets/{dataset_id}/versions`
- `GET /runs` (optional `experiment_id`, `status`, and `dataset_version_id` filters) and `GET /runs/{run_id}`
- `GET /models` and `GET /models/{model_id}/versions`
- `GET /lineage/run/{run_id}` and `GET /lineage/model/{model_version_id}`

Lifecycle endpoints: `POST /datasets/register`, `POST /runs`, `POST /deployments`, `PATCH /deployments/{deployment_id}/status`, and `POST /reproducibility-checks`. Deployment and reproducibility writes create audit-log entries.

## CLI

- `modeltrace init` initializes the schema.
- `modeltrace status` checks database connectivity and prints table row counts.
- `modeltrace serve` starts the API.
- `modeltrace sync-mlflow --uri sqlite:///mlruns.db` runs the existing MLflow ETL importer.
- `modeltrace inspect-run <run_id>` prints the run's lineage.

## Inspect table row counts

To list PostgreSQL tables and their estimated live-row counts, run [etl/SELECT.pgsql](etl/SELECT.pgsql) with `psql` or open it in a PostgreSQL-aware editor:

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
- `etl/ingest_mlflow.py` — Copies runs, parameters, and metrics from a local MLflow SQLite database into PostgreSQL.
- `etl/ingest_lineage.py` — Adds sample pipeline, environment, model, deployment, reproducibility, and audit lineage records.

The database is hosted on Aiven, and `DATABASE_URL` points the scripts to that database. Do not rerun the ETL scripts if they have already been executed and the database contents are current; rerunning the current scripts may insert duplicate records.

Only run an ETL script again after initializing a new/empty database or intentionally adding new source data:

```bash
python etl/ingest_openml.py

# Create mlruns.db before syncing local MLflow metadata.
python train_model.py
python etl/ingest_mlflow.py

python etl/ingest_lineage.py
```

## Python SDK

The SDK can create its schema and resolve the user, project, source revision, and
Python environment when initialized:

```python
import modeltrace as mt

tracker = mt.init(project="forecasting", user_email="you@example.com")
dataset_version_id = tracker.log_dataset("data/train.csv", name="training-data", version="1")
tracker.log_features(
    dataset_version_id,
    name="model-inputs",
    version="1",
    feature_names=["temperature", "humidity"],
)

with tracker.start_run(experiment="baseline", dataset_version=dataset_version_id) as run:
    run.log_params({"learning_rate": 0.01, "epochs": 20})
    run.log_metric("accuracy", 0.95, step=20)
    run.log_model(
        model,  # your fitted model object
        name="forecast-model",
        version="1",
        metrics_summary={"accuracy": 0.95},
    )
```

`mt.init(..., database_url="sqlite:///modeltrace.db")` or
`mt.init(..., engine=sqlalchemy_engine)` can be used instead of `DATABASE_URL`.
Dataset files are hashed from their contents; a remote URI is hashed as its URI
string (the SDK does not download remote data). DataFrame and GeoJSON summaries
are captured without requiring framework-specific integrations. Model objects
are serialized with Python pickle into `.modeltrace/artifacts/`; only load
trusted pickle artifacts. Existing model paths are registered without copying.
Use `tracker.import_mlflow(tracking_uri=...)` after installing the `mlflow` extra
to import an MLflow tracking store; repeated imports skip previously imported
run IDs.

Framework helpers are intentionally lightweight and do not require installing
the frameworks for import:

```python
from modeltrace import EpochMetricLogger, log_pytorch_model, log_sklearn_estimator

with tracker.start_run(experiment="framework-demo") as run:
    # Call this from a PyTorch/PyG training loop after each epoch.
    metrics = EpochMetricLogger(run)
    metrics.on_epoch_end(1, {"loss": 0.12, "accuracy": 0.95})

    # For Scikit-Learn, log the fitted estimator and its get_params() values.
    log_sklearn_estimator(run, fitted_estimator, name="classifier", version="1")

    # For PyTorch/PyG, persist a model (or a state_dict) using the common artifact logger.
    log_pytorch_model(run, trained_model.state_dict(), name="network", version="1")
```

These are opt-in helpers; existing framework training loops remain under the
user's control. Metric values must be scalar-convertible.

## Project files

- `database/schema.sql` — PostgreSQL tables for users, projects, datasets, pipelines, experiments, training runs, models, deployments, and audit logs.
- `database/init_db.py` — Loads `DATABASE_URL` from `.env` and applies the schema.
- `src/modeltrace/api/` — FastAPI routes, Pydantic schemas, and relational queries.
- `src/modeltrace/cli.py` — `modeltrace` command-line entry point.
- `pyproject.toml` — Installable package metadata, dependencies, and console script.
- `etl/SELECT.pgsql` — Lists user tables ordered by estimated live-row count.
- `train_model.py` — Training entry point.
- `requirements.txt` — Python dependencies.
