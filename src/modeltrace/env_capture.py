from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any


def git_info(cwd: str | Path | None = None) -> dict[str, str | None]:
    location = str(cwd or Path.cwd())
    try:
        root = subprocess.run(
            ["git", "-C", location, "rev-parse", "--show-toplevel"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        commit = subprocess.run(
            ["git", "-C", root, "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return {"root": None, "commit": None}
    return {"root": root, "commit": commit}


def capture_environment() -> dict[str, Any]:
    packages = {
        distribution.metadata["Name"]: distribution.version
        for distribution in importlib.metadata.distributions()
        if distribution.metadata.get("Name")
    }
    git = git_info()
    manifest: dict[str, Any] = {
        "python_version": platform.python_version(),
        "os": platform.platform(),
        "hardware": platform.machine(),
        "libraries": dict(sorted(packages.items())),
    }
    manifest["manifest_hash"] = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    manifest["git_root"] = git["root"]
    manifest["git_commit"] = git["commit"]
    manifest["python_executable"] = sys.executable
    return manifest
