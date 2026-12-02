from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, time
import ipaddress
import json
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    Integer,
    JSON,
    MetaData,
    Numeric,
    String,
    Table,
    Time,
    and_,
    cast,
    func,
    literal,
    not_,
    or_,
    select,
    text,
    union_all,
)
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.sql.schema import Column

from ..db import get_engine
from .queries import QueryEngine
from .schemas import (
    DatasetRegisterRequest, DeploymentCreateRequest, DeploymentStatusRequest,
    ReproducibilityCheckRequest, RunCreateRequest,
)

ADMIN_TABLE_NAMES = (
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
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        app.state.engine = get_engine()
        app.state.queries = QueryEngine(app.state.engine)
        app.state.admin_tables = None
    except RuntimeError:
        app.state.engine = None
        app.state.queries = None
        app.state.admin_tables = None
    yield


app = FastAPI(title="ModelTrace API", version="0.1.0", lifespan=lifespan)

@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/ui/")


def _require_local_admin(request: Request) -> None:
    client = request.client
    try:
        is_local = client is not None and ipaddress.ip_address(client.host).is_loopback
    except ValueError:
        is_local = False
    if not is_local:
        raise HTTPException(
            status_code=403,
            detail="Table editing is available only through a direct localhost connection.",
        )


def _get_admin_tables() -> dict[str, Table]:
    engine = getattr(app.state, "engine", None)
    if engine is None:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    tables = getattr(app.state, "admin_tables", None)
    if tables is None:
        metadata = MetaData()
        metadata.reflect(
            bind=engine,
            only=lambda name, _: name in ADMIN_TABLE_NAMES,
        )
        tables = {name: metadata.tables[name] for name in ADMIN_TABLE_NAMES if name in metadata.tables}
        app.state.admin_tables = tables
    return tables


def _get_admin_table(table_name: str) -> Table:
    if table_name not in ADMIN_TABLE_NAMES:
        raise HTTPException(status_code=404, detail="Unknown table")
    tables = _get_admin_tables()
    table = tables.get(table_name)
    if table is None:
        raise HTTPException(
            status_code=404,
            detail=f"Table {table_name!r} does not exist. Initialize the database schema first.",
        )
    return table


def _is_generated(column: Column[Any]) -> bool:
    return bool(
        column.primary_key
        or column.autoincrement is True
        or column.identity is not None
        or column.computed is not None
    )


def _coerce_column_value(column: Column[Any], value: Any) -> Any:
    if value is None:
        if not column.nullable and not _is_generated(column):
            raise HTTPException(status_code=422, detail=f"{column.name} cannot be null")
        return None

    column_type = column.type
    try:
        if isinstance(column_type, JSON):
            return json.loads(value) if isinstance(value, str) else value
        if isinstance(column_type, DateTime):
            return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        if isinstance(column_type, Date):
            return date.fromisoformat(value) if isinstance(value, str) else value
        if isinstance(column_type, Time):
            return time.fromisoformat(value) if isinstance(value, str) else value
        if isinstance(column_type, Boolean):
            if isinstance(value, str):
                normalized = value.strip().lower()
                if normalized not in {"true", "false"}:
                    raise ValueError("expected true or false")
                return normalized == "true"
            return bool(value)
        if isinstance(column_type, Integer):
            return int(value)
        if isinstance(column_type, (Float, Numeric)):
            return float(value)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid value for {column.name}: {exc}",
        ) from exc
    return value


def _validate_write_values(table: Table, values: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    if not isinstance(values, dict) or not values:
        raise HTTPException(status_code=422, detail="Provide at least one column value")

    unknown_columns = set(values) - set(table.c.keys())
    if unknown_columns:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown column(s): {', '.join(sorted(unknown_columns))}",
        )
    generated_columns = {column.name for column in table.columns if _is_generated(column)}
    if not creating:
        protected = set(values) & generated_columns
        if protected:
            raise HTTPException(
                status_code=422,
                detail=f"Generated/primary-key column(s) cannot be edited: {', '.join(sorted(protected))}",
            )
    elif set(values) & generated_columns:
        raise HTTPException(
            status_code=422,
            detail=f"Generated column(s) cannot be supplied: {', '.join(sorted(set(values) & generated_columns))}",
        )

    return {
        name: _coerce_column_value(table.c[name], value)
        for name, value in values.items()
    }


def _primary_key(table: Table) -> Column[Any]:
    primary_keys = list(table.primary_key.columns)
    if len(primary_keys) != 1:
        raise HTTPException(status_code=409, detail="Only tables with a single primary key are supported")
    return primary_keys[0]


def _primary_key_value(column: Column[Any], record_id: str) -> Any:
    try:
        if isinstance(column.type, Integer):
            return int(record_id)
        return _coerce_column_value(column, record_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid record ID") from exc


def _column_filter(column: Column[Any], rule: dict[str, Any]):
    operator = rule.get("operator")
    value = rule.get("value")
    allowed_operators = {
        "eq", "ne", "contains", "not_contains", "starts_with", "ends_with",
        "gt", "gte", "lt", "lte", "between", "in", "not_in",
        "is_null", "is_not_null", "is_empty", "is_not_empty",
    }
    if operator not in allowed_operators:
        raise HTTPException(status_code=422, detail=f"Unsupported filter operator: {operator}")

    if operator == "is_null":
        return column.is_(None)
    if operator == "is_not_null":
        return column.is_not(None)
    if operator == "is_empty":
        if not isinstance(column.type, String):
            raise HTTPException(status_code=422, detail=f"{column.name} does not support empty-string filters")
        return column == ""
    if operator == "is_not_empty":
        if not isinstance(column.type, String):
            raise HTTPException(status_code=422, detail=f"{column.name} does not support empty-string filters")
        return column != ""

    if operator in {"contains", "not_contains", "starts_with", "ends_with"}:
        if not isinstance(column.type, String):
            raise HTTPException(status_code=422, detail=f"{column.name} does not support text filters")
        if not isinstance(value, str):
            raise HTTPException(status_code=422, detail=f"{operator} requires a text value")
        escaped_value = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        if operator in {"contains", "not_contains"}:
            pattern = f"%{escaped_value}%"
        elif operator == "starts_with":
            pattern = f"{escaped_value}%"
        else:
            pattern = f"%{escaped_value}"
        expression = column.ilike(pattern, escape="\\")
        return expression if operator != "not_contains" else not_(expression)

    if operator in {"in", "not_in"}:
        if not isinstance(value, list) or not value or len(value) > 100 or any(item is None for item in value):
            raise HTTPException(status_code=422, detail=f"{operator} requires a list of 1 to 100 values")
        converted = [_coerce_column_value(column, item) for item in value]
        expression = column.in_(converted)
        return expression if operator == "in" else not_(expression)

    if operator == "between":
        if not isinstance(value, list) or len(value) != 2:
            raise HTTPException(status_code=422, detail="between requires exactly two values")
        if any(item is None for item in value):
            raise HTTPException(status_code=422, detail="between values cannot be null")
        if not isinstance(column.type, (String, Integer, Float, Numeric, DateTime, Date, Time)):
            raise HTTPException(status_code=422, detail=f"between is not supported for {column.name}")
        lower = _coerce_column_value(column, value[0])
        upper = _coerce_column_value(column, value[1])
        return column.between(lower, upper)

    if value is None:
        raise HTTPException(status_code=422, detail=f"{operator} requires a non-null value")
    converted = _coerce_column_value(column, value)
    if operator == "eq":
        return column == converted
    if operator == "ne":
        return column != converted

    if not isinstance(column.type, (String, Integer, Float, Numeric, DateTime, Date, Time)):
        raise HTTPException(status_code=422, detail=f"{operator} is not supported for {column.name}")
    if operator == "gt":
        return column > converted
    if operator == "gte":
        return column >= converted
    if operator == "lt":
        return column < converted
    return column <= converted


def _table_count_query(tables: dict[str, Table]):
    counts = union_all(
        *[
            select(literal(name).label("table_name"), func.count().label("record_count"))
            .select_from(table)
            for name, table in tables.items()
        ]
    )
    count_rows = counts.subquery()
    return select(count_rows.c.table_name, count_rows.c.record_count)


@app.get("/admin/tables", dependencies=[Depends(_require_local_admin)])
def admin_tables() -> list[dict[str, Any]]:
    tables = _get_admin_tables()
    if not tables:
        return []
    with app.state.engine.connect() as connection:
        return [
            {"name": row.table_name, "count": row.record_count}
            for row in connection.execute(_table_count_query(tables))
        ]


@app.get("/admin/relationships", dependencies=[Depends(_require_local_admin)])
def admin_relationships() -> dict[str, Any]:
    tables = _get_admin_tables()
    with app.state.engine.connect() as connection:
        counts = {
            row.table_name: row.record_count
            for row in connection.execute(_table_count_query(tables))
        } if tables else {}
    edges = []
    for table_name, table in tables.items():
        for column in table.columns:
            for foreign_key in column.foreign_keys:
                target_parts = foreign_key.target_fullname.rsplit(".", 1)
                target_table = target_parts[0].split(".")[-1]
                target_column = target_parts[-1]
                if target_table in tables:
                    edges.append(
                        {
                            "from_table": table_name,
                            "from_column": column.name,
                            "to_table": target_table,
                            "to_column": target_column,
                        }
                    )
    return {
        "tables": [
            {"name": name, "count": counts.get(name, 0)}
            for name in tables
        ],
        "relationships": edges,
    }


@app.get("/admin/relationships/records", dependencies=[Depends(_require_local_admin)])
def admin_relationship_records(
    table_name: str = Query(alias="table"),
    record_id: str = Query(...),
) -> dict[str, Any]:
    tables = _get_admin_tables()
    table = tables.get(table_name)
    if table is None:
        raise HTTPException(status_code=404, detail="Unknown table")
    primary_key = _primary_key(table)
    key_value = _primary_key_value(primary_key, record_id)
    max_depth = 2
    max_nodes = 100

    def node_id(node_table: Table, record: Any) -> str:
        value = record[_primary_key(node_table).name]
        return f"{node_table.name}:{json.dumps(value, default=str)}"

    with app.state.engine.connect() as connection:
        root = connection.execute(
            select(table).where(primary_key == key_value)
        ).mappings().first()
        if root is None:
            raise HTTPException(status_code=404, detail="Record not found")

        root_record = dict(root)
        root_id = node_id(table, root_record)
        nodes = {
            root_id: {
                "id": root_id,
                "table": table.name,
                "primary_key": primary_key.name,
                "value": root_record[primary_key.name],
                "depth": 0,
            }
        }
        queue = [(table, root_record, 0)]
        edges: dict[tuple[str, str, str, str], dict[str, str]] = {}
        truncated = False

        while queue:
            current_table, current_record, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            current_id = node_id(current_table, current_record)
            linked_records: list[tuple[Table, Any, str, str, bool]] = []

            for column in current_table.columns:
                for foreign_key in column.foreign_keys:
                    target_parts = foreign_key.target_fullname.rsplit(".", 1)
                    target_table_name = target_parts[0].split(".")[-1]
                    target_column_name = target_parts[-1]
                    target_table = tables.get(target_table_name)
                    value = current_record[column.name]
                    if target_table is None or value is None:
                        continue
                    parent = connection.execute(
                        select(target_table)
                        .where(target_table.c[target_column_name] == value)
                        .limit(1)
                    ).mappings().first()
                    if parent is not None:
                        linked_records.append((
                            target_table, parent, column.name, target_column_name, True,
                        ))

            for child_table in tables.values():
                for child_column in child_table.columns:
                    for foreign_key in child_column.foreign_keys:
                        target_parts = foreign_key.target_fullname.rsplit(".", 1)
                        target_table_name = target_parts[0].split(".")[-1]
                        target_column_name = target_parts[-1]
                        if target_table_name != current_table.name:
                            continue
                        value = current_record[target_column_name]
                        if value is None:
                            continue
                        remaining = max_nodes - len(nodes)
                        children = connection.execute(
                            select(child_table)
                            .where(child_column == value)
                            .limit(remaining + 1)
                        ).mappings().all()
                        if len(children) > remaining:
                            truncated = True
                        for child in children:
                            linked_records.append((
                                child_table, child, child_column.name, target_column_name, False,
                            ))

            for linked_table, linked_row, from_column, to_column, from_is_current in linked_records:
                linked_record = dict(linked_row)
                linked_id = node_id(linked_table, linked_record)
                if linked_id not in nodes:
                    if len(nodes) >= max_nodes:
                        truncated = True
                        continue
                    nodes[linked_id] = {
                        "id": linked_id,
                        "table": linked_table.name,
                        "primary_key": _primary_key(linked_table).name,
                        "value": linked_record[_primary_key(linked_table).name],
                        "depth": depth + 1,
                    }
                    queue.append((linked_table, linked_record, depth + 1))

                if from_is_current:
                    from_id, to_id = current_id, linked_id
                else:
                    from_id, to_id = linked_id, current_id
                edge_key = (from_id, to_id, from_column, to_column)
                edges[edge_key] = {
                    "from_id": from_id,
                    "from_column": from_column,
                    "to_id": to_id,
                    "to_column": to_column,
                }

    return {
        "root_id": root_id,
        "nodes": list(nodes.values()),
        "relationships": list(edges.values()),
        "truncated": truncated,
    }


@app.get("/admin/tables/{table_name}/schema", dependencies=[Depends(_require_local_admin)])
def admin_table_schema(table_name: str) -> dict[str, Any]:
    table = _get_admin_table(table_name)
    columns = []
    for column in table.columns:
        foreign_key = next(iter(column.foreign_keys), None)
        columns.append(
            {
                "name": column.name,
                "type": str(column.type),
                "nullable": column.nullable,
                "primary_key": column.primary_key,
                "generated": _is_generated(column),
                "has_default": column.default is not None or column.server_default is not None,
                "foreign_key": (
                    {
                        "table": foreign_key.column.table.name,
                        "column": foreign_key.column.name,
                    }
                    if foreign_key is not None
                    else None
                ),
            }
        )
    return {
        "name": table.name,
        "primary_key": _primary_key(table).name,
        "columns": columns,
    }


@app.get("/admin/tables/{table_name}", dependencies=[Depends(_require_local_admin)])
def admin_table_records(
    table_name: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, max_length=200),
    filters: str | None = Query(default=None, max_length=8000),
    filter_logic: Literal["and", "or"] = "and",
    sort_by: str | None = Query(default=None),
    sort_order: Literal["asc", "desc"] = "asc",
) -> dict[str, Any]:
    table = _get_admin_table(table_name)
    conditions = []
    if search:
        searchable_columns = [
            column for column in table.columns
            if isinstance(column.type, String)
        ]
        if searchable_columns:
            conditions.append(
                or_(*[cast(column, String).ilike(f"%{search}%") for column in searchable_columns])
            )

    if filters:
        try:
            filter_rules = json.loads(filters)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail="filters must be valid JSON") from exc
        if not isinstance(filter_rules, list) or len(filter_rules) > 20:
            raise HTTPException(status_code=422, detail="filters must be a list of at most 20 rules")
        filter_conditions = []
        for rule in filter_rules:
            if not isinstance(rule, dict) or not isinstance(rule.get("column"), str):
                raise HTTPException(status_code=422, detail="Each filter requires a column and operator")
            column_name = rule["column"]
            if column_name not in table.c:
                raise HTTPException(status_code=422, detail=f"Unknown filter column: {column_name}")
            filter_conditions.append(_column_filter(table.c[column_name], rule))
        if filter_conditions:
            conditions.append(
                and_(*filter_conditions) if filter_logic == "and" else or_(*filter_conditions)
            )

    statement = select(table)
    count_statement = select(func.count()).select_from(table)
    if conditions:
        statement = statement.where(*conditions)
        count_statement = count_statement.where(*conditions)
    primary_key = _primary_key(table)
    if sort_by is not None and sort_by not in table.c:
        raise HTTPException(status_code=422, detail=f"Unknown sort column: {sort_by}")
    sort_column = table.c[sort_by] if sort_by else primary_key
    ordering = sort_column.desc() if sort_order == "desc" else sort_column.asc()
    statement = statement.order_by(ordering)
    if sort_column is not primary_key:
        statement = statement.order_by(primary_key.asc())
    statement = statement.limit(limit).offset(offset)
    with app.state.engine.connect() as connection:
        total = connection.execute(count_statement).scalar_one()
        records = [dict(row._mapping) for row in connection.execute(statement)]
    return {"records": records, "total": total, "limit": limit, "offset": offset}


@app.post("/admin/tables/{table_name}", status_code=201, dependencies=[Depends(_require_local_admin)])
def admin_create_record(
    table_name: str,
    values: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    table = _get_admin_table(table_name)
    validated = _validate_write_values(table, values, creating=True)
    try:
        with app.state.engine.begin() as connection:
            result = connection.execute(table.insert().values(**validated).returning(table))
            return dict(result.mappings().one())
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail=f"Database constraint rejected the record: {exc.orig}") from exc
    except StatementError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid record values: {exc.orig}") from exc


@app.patch(
    "/admin/tables/{table_name}/{record_id}",
    dependencies=[Depends(_require_local_admin)],
)
def admin_update_record(
    table_name: str,
    record_id: str,
    values: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    table = _get_admin_table(table_name)
    validated = _validate_write_values(table, values, creating=False)
    primary_key = _primary_key(table)
    key_value = _primary_key_value(primary_key, record_id)
    try:
        with app.state.engine.begin() as connection:
            result = connection.execute(
                table.update()
                .where(primary_key == key_value)
                .values(**validated)
                .returning(table)
            )
            updated = result.mappings().first()
            if updated is None:
                raise HTTPException(status_code=404, detail="Record not found")
            return dict(updated)
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail=f"Database constraint rejected the update: {exc.orig}") from exc
    except StatementError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid record values: {exc.orig}") from exc


@app.get("/health")
def health() -> dict[str, str]:
    engine = getattr(app.state, "engine", None)
    if engine is None:
        return {"status": "ok", "database": "not_configured"}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"database unavailable: {exc}") from exc


@app.get("/projects")
def projects() -> list[dict[str, Any]]:
    if app.state.queries is None:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    return app.state.queries.projects()


@app.get("/projects/{project_id}/experiments")
def experiments(project_id: int) -> list[dict[str, Any]]:
    return app.state.queries.experiments(project_id)


@app.get("/datasets")
def datasets() -> list[dict[str, Any]]:
    return app.state.queries.datasets()


@app.get("/datasets/{dataset_id}/versions")
def dataset_versions(dataset_id: int) -> list[dict[str, Any]]:
    return app.state.queries.dataset_versions(dataset_id)


@app.get("/runs")
def runs(
    experiment_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    dataset_version_id: int | None = Query(default=None),
) -> list[dict[str, Any]]:
    return app.state.queries.runs(experiment_id, status, dataset_version_id)


@app.get("/runs/{run_id}")
def run_detail(run_id: int) -> dict[str, Any]:
    result = app.state.queries.run_detail(run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Training run not found")
    return result


@app.get("/models")
def models() -> list[dict[str, Any]]:
    return app.state.queries.models()


@app.get("/models/{model_id}/versions")
def model_versions(model_id: int) -> list[dict[str, Any]]:
    return app.state.queries.model_versions(model_id)


@app.get("/lineage/run/{run_id}")
def lineage_run(run_id: int) -> dict[str, Any]:
    result = app.state.queries.lineage_run(run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Training run not found")
    return result


@app.get("/lineage/model/{model_version_id}")
def lineage_model(model_version_id: int) -> dict[str, Any]:
    result = app.state.queries.lineage_model(model_version_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Model version not found")
    return result


@app.post("/datasets/register", status_code=201)
def register_dataset(payload: DatasetRegisterRequest) -> dict[str, Any]:
    engine = app.state.engine
    with engine.begin() as connection:
        existing = connection.execute(
            text("SELECT dataset_id FROM datasets WHERE name = :name"),
            {"name": payload.name},
        ).mappings().first()
        if existing:
            dataset_id = existing["dataset_id"]
        else:
            inserted = connection.execute(
                text("INSERT INTO datasets (name, description, data_type) VALUES (:name, :description, :data_type) RETURNING dataset_id"),
                payload.model_dump(exclude={"version_no", "hash", "statistics", "storage_path"}),
            )
            dataset_id = inserted.mappings().first()["dataset_id"]
        version = connection.execute(
            text("SELECT dataset_version_id FROM dataset_versions WHERE hash = :hash"),
            {"hash": payload.hash},
        ).mappings().first()
        if version:
            return dict(version)
        result = connection.execute(
            text("""INSERT INTO dataset_versions
                    (dataset_id, version_no, hash, statistics, storage_path)
                    VALUES (:dataset_id, :version_no, :hash, :statistics, :storage_path)
                    RETURNING dataset_version_id"""),
            {
                "dataset_id": dataset_id,
                "version_no": payload.version_no,
                "hash": payload.hash,
                "statistics": json.dumps(payload.statistics) if payload.statistics is not None else None,
                "storage_path": payload.storage_path,
            },
        )
        return dict(result.mappings().first())


@app.post("/runs", status_code=201)
def create_run(payload: RunCreateRequest) -> dict[str, Any]:
    engine = app.state.engine
    with engine.begin() as connection:
        if payload.run_number is None:
            current = connection.execute(
                text("SELECT COALESCE(MAX(run_number), 0) FROM training_runs WHERE experiment_id = :experiment_id"),
                {"experiment_id": payload.experiment_id},
            ).scalar()
            run_number = int(current or 0) + 1
        else:
            run_number = payload.run_number
        result = connection.execute(
            text("""INSERT INTO training_runs
                    (experiment_id, pipeline_version_id, dataset_version_id, environment_id, run_number, status, start_time)
                    VALUES (:experiment_id, :pipeline_version_id, :dataset_version_id, :environment_id, :run_number, :status, CURRENT_TIMESTAMP)
                    RETURNING training_run_id"""),
            {**payload.model_dump(exclude={"hyperparameters", "metrics"}), "run_number": run_number},
        )
        run_id = result.mappings().first()["training_run_id"]
        for name, value in payload.hyperparameters.items():
            connection.execute(
                text("""INSERT INTO hyperparameters (training_run_id, param_name, param_value)
                        VALUES (:run_id, :name, :value)"""),
                {"run_id": run_id, "name": str(name), "value": str(value)},
            )
        for name, value in payload.metrics.items():
            connection.execute(
                text("""INSERT INTO metrics (training_run_id, metric_name, metric_value)
                        VALUES (:run_id, :name, :value)"""),
                {"run_id": run_id, "name": str(name), "value": float(value)},
            )
        return {"training_run_id": run_id}


@app.post("/deployments", status_code=201)
def create_deployment(payload: DeploymentCreateRequest) -> dict[str, Any]:
    engine = app.state.engine
    with engine.begin() as connection:
        result = connection.execute(
            text("""INSERT INTO deployments (model_version_id, deployment_name, endpoint_uri, status)
                    VALUES (:model_version_id, :deployment_name, :endpoint_uri, :status)
                    RETURNING deployment_id"""),
            payload.model_dump(),
        )
        deployment_id = result.mappings().first()["deployment_id"]
        connection.execute(
            text("""INSERT INTO audit_logs (operation_type, entity_type, entity_id, description)
                    VALUES ('DEPLOYMENT_CREATED', 'deployment', :entity_id, :description)"""),
            {"entity_id": deployment_id, "description": f"Created deployment {payload.deployment_name}"},
        )
        return {"deployment_id": deployment_id}


@app.patch("/deployments/{deployment_id}/status")
def update_deployment_status(deployment_id: int, payload: DeploymentStatusRequest) -> dict[str, Any]:
    engine = app.state.engine
    with engine.begin() as connection:
        result = connection.execute(
            text("UPDATE deployments SET status = :status WHERE deployment_id = :deployment_id RETURNING deployment_id"),
            {"deployment_id": deployment_id, "status": payload.status},
        ).mappings().first()
        if not result:
            raise HTTPException(status_code=404, detail="Deployment not found")
        connection.execute(
            text("""INSERT INTO audit_logs (operation_type, entity_type, entity_id, description)
                    VALUES ('DEPLOYMENT_STATUS_CHANGED', 'deployment', :entity_id, :description)"""),
            {"entity_id": deployment_id, "description": f"Changed deployment status to {payload.status}"},
        )
        return dict(result)


@app.post("/reproducibility-checks", status_code=201)
def create_reproducibility_check(payload: ReproducibilityCheckRequest) -> dict[str, Any]:
    engine = app.state.engine
    with engine.begin() as connection:
        result = connection.execute(
            text("""INSERT INTO reproducibility_checks
                    (training_run_id, environment_id, is_reproducible, missing_components)
                    VALUES (:training_run_id, :environment_id, :is_reproducible, :missing_components)
                    RETURNING check_id"""),
            payload.model_dump(exclude={"reference_run_id"}),
        )
        check_id = result.mappings().first()["check_id"]
        connection.execute(
            text("""INSERT INTO audit_logs (operation_type, entity_type, entity_id, description)
                    VALUES ('REPRODUCIBILITY_CHECK_RECORDED', 'reproducibility_check', :entity_id, :description)"""),
            {"entity_id": check_id, "description": "Recorded reproducibility check"},
        )
        return {"check_id": check_id}


app.mount(
    "/ui",
    StaticFiles(directory=Path(__file__).resolve().parents[1] / "web", html=True),
    name="ui",
)
