from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import pandas as pd


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_dataframe(data: pd.DataFrame) -> str:
    digest = hashlib.sha256()
    digest.update(json.dumps(
        {"columns": list(map(str, data.columns)), "dtypes": list(map(str, data.dtypes))},
        sort_keys=True,
    ).encode("utf-8"))
    digest.update(
        pd.util.hash_pandas_object(data, index=True)
        .to_numpy(dtype="uint64", copy=False)
        .tobytes()
    )
    return digest.hexdigest()


def _path_string(value: Any) -> str:
    path = os.fspath(value)
    if not isinstance(path, str):
        raise TypeError("Dataset paths must resolve to strings")
    return path


def hash_artifact(data: Any) -> str:
    """Return a stable SHA-256 digest for tabular data, files, directories, or URIs."""
    if isinstance(data, pd.DataFrame):
        return _hash_dataframe(data)
    if isinstance(data, os.PathLike):
        data = _path_string(data)
    if isinstance(data, str):
        parsed = urlparse(data)
        if parsed.scheme and parsed.scheme != "file":
            return hashlib.sha256(data.encode("utf-8")).hexdigest()
        path = Path(unquote(parsed.path) if parsed.scheme == "file" else data).expanduser()
        if path.is_file():
            return _hash_file(path)
        if path.is_dir():
            digest = hashlib.sha256()
            for child in sorted(p for p in path.rglob("*") if p.is_file()):
                digest.update(child.relative_to(path).as_posix().encode("utf-8"))
                digest.update(bytes.fromhex(_hash_file(child)))
            return digest.hexdigest()
        raise FileNotFoundError(f"Dataset or artifact path does not exist: {path}")
    if isinstance(data, (dict, list, tuple)):
        payload = json.dumps(data, sort_keys=True, default=str, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    raise TypeError(f"Unsupported data type for hashing: {type(data).__name__}")


def extract_statistics(data: Any) -> dict[str, Any]:
    """Extract lightweight, JSON-serializable summary statistics."""
    if isinstance(data, pd.DataFrame):
        return {
            "rows": int(len(data)),
            "columns": int(len(data.columns)),
            "column_names": [str(column) for column in data.columns],
            "dtypes": {str(column): str(dtype) for column, dtype in data.dtypes.items()},
            "missing_values": {
                str(column): int(count)
                for column, count in data.isna().sum().items()
            },
        }
    if isinstance(data, os.PathLike):
        data = _path_string(data)
    if isinstance(data, str):
        parsed = urlparse(data)
        if parsed.scheme and parsed.scheme != "file":
            return {"source_uri": data}
        path = Path(unquote(parsed.path) if parsed.scheme == "file" else data).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"Dataset path does not exist: {path}")
        if path.is_dir():
            return {"kind": "directory", "files": sum(1 for item in path.rglob("*") if item.is_file())}
        suffix = path.suffix.lower()
        if suffix == ".csv":
            frame = pd.read_csv(path)
            return {**extract_statistics(frame), "file_size_bytes": path.stat().st_size}
        if suffix in {".parquet", ".pq"}:
            try:
                frame = pd.read_parquet(path)
            except ImportError as exc:
                raise ImportError(
                    "Parquet statistics require an optional engine; install modeltrace[parquet]"
                ) from exc
            return {**extract_statistics(frame), "file_size_bytes": path.stat().st_size}
        if suffix in {".json", ".geojson"}:
            payload: Any = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                return {"kind": "json", "file_size_bytes": path.stat().st_size}
            if payload.get("type") == "FeatureCollection":
                features = payload.get("features", [])
                if not isinstance(features, list):
                    raise ValueError("GeoJSON FeatureCollection 'features' must be a list")
                return {
                    "kind": "geojson",
                    "features": len(features),
                    "properties": sorted({
                        str(key)
                        for feature in features
                        for key in (feature.get("properties") or {})
                    }),
                    "file_size_bytes": path.stat().st_size,
                }
            return {"kind": "json", "file_size_bytes": path.stat().st_size}
        return {"kind": suffix.lstrip(".") or "file", "file_size_bytes": path.stat().st_size}
    if isinstance(data, dict):
        if data.get("type") == "FeatureCollection":
            features = data.get("features", [])
            return {"kind": "geojson", "features": len(features)}
        return {"kind": "json", "keys": sorted(map(str, data))}
    if isinstance(data, (list, tuple)):
        return {"items": len(data)}
    return {"kind": type(data).__name__}
