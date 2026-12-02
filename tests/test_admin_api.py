import json

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from modeltrace.api.main import app


def test_admin_table_api_lists_creates_and_edits_records(tmp_path, monkeypatch):
    database_path = tmp_path / "admin.db"
    url = f"sqlite:///{database_path}"
    monkeypatch.setenv("DATABASE_URL", url)
    engine = create_engine(url)

    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(255) NOT NULL,
                email VARCHAR(255) UNIQUE NOT NULL,
                role VARCHAR(100),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        connection.execute(text("""
            CREATE TABLE projects (
                project_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES users(user_id),
                name VARCHAR(255) NOT NULL
            )
        """))

    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get("/admin/tables").status_code == 200

        schema = client.get("/admin/tables/users/schema").json()
        assert schema["primary_key"] == "user_id"
        assert next(column for column in schema["columns"] if column["name"] == "user_id")["generated"]

        created = client.post(
            "/admin/tables/users",
            json={"name": "Demo User", "email": "demo@example.test", "role": "Researcher"},
        )
        assert created.status_code == 201
        user_id = created.json()["user_id"]
        assert created.json()["name"] == "Demo User"
        second = client.post(
            "/admin/tables/users",
            json={"name": "Another User", "email": "another@example.test", "role": "Researcher"},
        )
        assert second.status_code == 201

        updated = client.patch(
            f"/admin/tables/users/{user_id}",
            json={"role": "Admin"},
        )
        assert updated.status_code == 200
        assert updated.json()["role"] == "Admin"

        rows = client.get("/admin/tables/users?search=Demo").json()
        assert rows["total"] == 1
        assert rows["records"][0]["email"] == "demo@example.test"

        filtered = client.get(
            "/admin/tables/users",
            params={
                "filters": json.dumps([
                    {"column": "role", "operator": "eq", "value": "Admin"},
                    {"column": "name", "operator": "contains", "value": "Demo"},
                ]),
                "filter_logic": "and",
                "sort_by": "name",
                "sort_order": "desc",
            },
        )
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1
        assert filtered.json()["records"][0]["name"] == "Demo User"

        either = client.get(
            "/admin/tables/users",
            params={
                "filters": json.dumps([
                    {"column": "role", "operator": "eq", "value": "Admin"},
                    {"column": "name", "operator": "starts_with", "value": "Another"},
                ]),
                "filter_logic": "or",
                "sort_by": "name",
                "sort_order": "asc",
            },
        )
        assert either.status_code == 200
        assert either.json()["total"] == 2
        assert [row["name"] for row in either.json()["records"]] == ["Another User", "Demo User"]

        numeric_filter = client.get(
            "/admin/tables/users",
            params={"filters": json.dumps([{"column": "user_id", "operator": "gt", "value": user_id}])},
        )
        assert numeric_filter.status_code == 200
        assert numeric_filter.json()["total"] == 1
        assert numeric_filter.json()["records"][0]["name"] == "Another User"

        relationships = client.get("/admin/relationships")
        assert relationships.status_code == 200
        relationship_data = relationships.json()
        assert {table["name"] for table in relationship_data["tables"]} >= {"users", "projects"}
        assert {
            (edge["from_table"], edge["from_column"], edge["to_table"], edge["to_column"])
            for edge in relationship_data["relationships"]
        } == {("projects", "user_id", "users", "user_id")}
        ui = client.get("/ui/")
        assert ui.status_code == 200
        assert "Relationship web" in ui.text
        assert client.get("/ui/relationship.css").status_code == 200

        invalid_filter = client.get(
            "/admin/tables/users",
            params={"filters": json.dumps([{"column": "name", "operator": "drop_table"}])},
        )
        assert invalid_filter.status_code == 422
        invalid_sort = client.get("/admin/tables/users?sort_by=untrusted")
        assert invalid_sort.status_code == 422

        invalid = client.patch(
            f"/admin/tables/users/{user_id}",
            json={"user_id": 9},
        )
        assert invalid.status_code == 422
        unknown = client.post(
            "/admin/tables/users",
            json={"name": "Invalid", "email": "invalid@example.test", "unknown": "value"},
        )
        assert unknown.status_code == 422

    engine.dispose()


def test_admin_table_api_rejects_non_local_clients(tmp_path, monkeypatch):
    database_path = tmp_path / "admin.db"
    url = f"sqlite:///{database_path}"
    monkeypatch.setenv("DATABASE_URL", url)
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL)"))

    with TestClient(app, client=("203.0.113.8", 50000)) as client:
        response = client.get("/admin/tables")
        assert response.status_code == 403
        assert "localhost" in response.json()["detail"]

    engine.dispose()


def test_admin_record_relationships_return_only_rows_connected_to_selected_record(tmp_path, monkeypatch):
    database_path = tmp_path / "record-relationships.db"
    url = f"sqlite:///{database_path}"
    monkeypatch.setenv("DATABASE_URL", url)
    engine = create_engine(url)

    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE datasets (
                dataset_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL
            )
        """))
        connection.execute(text("""
            CREATE TABLE dataset_versions (
                dataset_version_id INTEGER PRIMARY KEY,
                dataset_id INTEGER REFERENCES datasets(dataset_id),
                version_no TEXT NOT NULL
            )
        """))
        connection.execute(text("""
            CREATE TABLE training_runs (
                training_run_id INTEGER PRIMARY KEY,
                dataset_version_id INTEGER REFERENCES dataset_versions(dataset_version_id)
            )
        """))
        connection.execute(text("""
            CREATE TABLE metrics (
                metric_id INTEGER PRIMARY KEY,
                training_run_id INTEGER REFERENCES training_runs(training_run_id)
            )
        """))
        connection.execute(text("INSERT INTO datasets VALUES (3, 'connected'), (4, 'unrelated')"))
        connection.execute(text("INSERT INTO dataset_versions VALUES (7, 3, '1'), (8, 4, '1')"))
        connection.execute(text("INSERT INTO training_runs VALUES (1, 7), (2, 8)"))
        connection.execute(text("INSERT INTO metrics VALUES (11, 1), (12, 2)"))

    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        response = client.get(
            "/admin/relationships/records",
            params={"table": "training_runs", "record_id": "1"},
        )
        assert response.status_code == 200
        graph = response.json()
        assert {(node["table"], node["value"], node["depth"]) for node in graph["nodes"]} == {
            ("training_runs", 1, 0),
            ("dataset_versions", 7, 1),
            ("metrics", 11, 1),
            ("datasets", 3, 2),
        }
        assert {
            (edge["from_id"], edge["from_column"], edge["to_id"], edge["to_column"])
            for edge in graph["relationships"]
        } == {
            ("training_runs:1", "dataset_version_id", "dataset_versions:7", "dataset_version_id"),
            ("metrics:11", "training_run_id", "training_runs:1", "training_run_id"),
            ("dataset_versions:7", "dataset_id", "datasets:3", "dataset_id"),
        }
        assert client.get(
            "/admin/relationships/records",
            params={"table": "training_runs", "record_id": "999"},
        ).status_code == 404

    engine.dispose()
