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
pip install -e .
```

For the optional MLflow/OpenML integrations and test tools, install the package extras:

```powershell
pip install -e ".[mlflow,openml,test]"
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

The initializer applies `database/schema.sql`, which uses repeatable table creation and adds run-environment and feature-set dataset-version relationships used by lineage queries. SQLite setup enables foreign-key enforcement and translates the schema's PostgreSQL serial/JSON types appropriately.

If you initialized the database before those relationships were added, run `modeltrace init` again before inspecting runs so the schema migrations are applied.

## Run the API

With `DATABASE_URL` configured and the database initialized:

```powershell
modeltrace serve
```

The server listens on `http://127.0.0.1:8000` by default. Interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Use `modeltrace serve --host 0.0.0.0 --port 8000` to configure the bind address and port.

## Frontend data workspace

The ModelTrace web workspace is as served by the same FastAPI application at `http://127.0.0.1:8000/ui/`. It provides a dashboard, a clickable relationship web for all database tables and their foreign keys, searchable and paginated table views, and create/edit forms backed by the `/admin/tables` API. Table views support column sorting and compound AND/OR filters with text matching, comparisons, ranges, lists, and null/blank checks. Existing CLI commands, package methods, and API routes remain available.

Table browsing and editing require no separate login when connecting directly from localhost. The admin table endpoints reject non-local clients; don't expose them through a public reverse proxy without adding suitable authentication at that proxy. Run the server on localhost for personal use:

```powershell
modeltrace serve --host 127.0.0.1
```

The table API supports create and edit only; generated primary keys are read-only and deletes are not provided. Keep the API on localhost unless remote access is protected by an authentication layer.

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

## Run the multi-model demo

After installing the `mlflow` extra, initialize the local database and run the demo:

```powershell
modeltrace init
python .\train_model.py
modeltrace sync-mlflow --uri sqlite:///mlruns.db
modeltrace status
```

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
- `etl/ingest_mlflow.py` — Imports runs, parameters, metrics, and related lineage from a local MLflow SQLite database into PostgreSQL.
- `etl/ingest_lineage.py` — Adds sample pipeline, environment, model, deployment, reproducibility, and audit lineage records.

`DATABASE_URL` points the scripts to the configured database. The OpenML and sample-lineage ETL scripts may insert duplicate records if rerun.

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
